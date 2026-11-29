"""直前モデル（ボート）: 3連単120通りの確率を、朝モデルの確率と発売中のオッズ（市場の評価）から直接つくる。

  1. 土台: log P = a·log(朝モデルの確率) + b·log(オッズから逆算した市場の確率)   （a,b は最尤推定）
  2. 補正: 土台からのずれを勾配ブースティングで学習（120通りの中でのソフトマックス尤度）。
           人気の偏り（売れすぎ・売れなさすぎ）や枠の並びごとの癖を拾う。
  学習に使う朝モデルの確率はウォークフォワード予測（その時点より前のデータだけで学習したもの）。
"""
import numpy as np
import lightgbm as lgb
import model as M
import market as MK

A_, B_, C_ = M.PERMS[:, 0], M.PERMS[:, 1], M.PERMS[:, 2]
FEATS = ["lq", "lp0", "gap", "q_rk", "p0_rk", "lodds", "a", "b", "c", "mw_a", "mt2_b", "mt3_c", "w0_a", "t20_b", "t30_c",
         "gap_a", "m_ent", "m_fav", "w0_fav", "stadium", "rno"]
PARAMS = dict(learning_rate=0.03, num_leaves=15, min_data_in_leaf=2000, feature_fraction=0.8, bagging_fraction=0.7, bagging_freq=1,
              lambda_l2=50.0, verbose=-1, num_threads=4, seed=11)


def boat_probs(P):
    """3連単確率 (R,120) → 各艇の 1着・2連対・3連対確率 (R,6)"""
    w, t2, t3 = np.zeros((len(P), 6)), np.zeros((len(P), 6)), np.zeros((len(P), 6))
    for j, (a, b, c) in enumerate(M.PERMS):
        w[:, a] += P[:, j]
        t2[:, a] += P[:, j]; t2[:, b] += P[:, j]
        for x in (a, b, c):
            t3[:, x] += P[:, j]
    return w, t2, t3


def features(P0, O, stadium, rno):
    """P0:(R,120) 朝モデルの確率, O:(R,120) オッズ → (R*120, F)"""
    R = len(P0)
    q = MK.implied(O)
    lq, lp0 = np.log(np.maximum(q, 1e-7)), np.log(np.maximum(P0, 1e-7))
    w0, t20, t30 = boat_probs(P0)
    mw, mt2, mt3 = boat_probs(q)
    rk = lambda x: np.argsort(np.argsort(-x, 1), 1).astype(np.float32)
    rep = lambda x: np.repeat(np.asarray(x, dtype=np.float32).reshape(R, 1), 120, 1)
    ent = -(mw * np.log(mw + 1e-9)).sum(1)
    cols = [lq, lp0, lp0 - lq, rk(q), rk(P0), np.log(np.maximum(O, 1.0)), np.tile(A_, (R, 1)), np.tile(B_, (R, 1)), np.tile(C_, (R, 1)),
            mw[:, A_], mt2[:, B_], mt3[:, C_], w0[:, A_], t20[:, B_], t30[:, C_], np.log(w0[:, A_] + 1e-4) - np.log(mw[:, A_] + 1e-4),
            rep(ent), rep(mw.max(1)), rep(w0.max(1)), rep(stadium), rep(rno)]
    return np.stack(cols, axis=2).reshape(R * 120, len(cols)).astype(np.float32)


def base_margin(P0, O, a, b):
    z = a * np.log(np.maximum(P0, 1e-9)) + b * np.log(np.maximum(MK.implied(O), 1e-9))
    return np.where(O > 0, z, -30.0)


def _softmax(z):
    z = z - z.max(1, keepdims=True)
    e = np.exp(z)
    return e / e.sum(1, keepdims=True)


def make_objective(idx):
    R = len(idx)
    rows = np.arange(R)

    def obj(preds, _d):
        p = _softmax(preds.reshape(R, 120))
        g = p.copy()
        g[rows, idx] -= 1.0
        return g.reshape(-1), np.maximum(p * (1 - p), 1e-6).reshape(-1)

    return obj


def make_eval(idx):
    rows = np.arange(len(idx))

    def ev(preds, _d):
        p = _softmax(preds.reshape(len(idx), 120))
        return "nll", float(-np.log(np.maximum(p[rows, idx], 1e-12)).mean()), False

    return ev


def train(P0, O, idx, stadium, rno, ab, valid=None, rounds=300):
    """戻り値: booster。ab=(a,b) は土台の係数。valid=(P0,O,idx,stadium,rno) を渡すと早期終了。"""
    p = dict(PARAMS, objective=make_objective(idx))
    ds = lgb.Dataset(features(P0, O, stadium, rno), init_score=base_margin(P0, O, *ab).reshape(-1), feature_name=FEATS, free_raw_data=False)
    kw = {}
    if valid is not None:
        Pv, Ov, iv, sv, rv = valid
        dv = lgb.Dataset(features(Pv, Ov, sv, rv), init_score=base_margin(Pv, Ov, *ab).reshape(-1), reference=ds)
        kw = dict(valid_sets=[dv], feval=make_eval(iv), callbacks=[lgb.early_stopping(40, verbose=False)])
    return lgb.train(p, ds, num_boost_round=rounds, **kw)


def predict(booster, P0, O, stadium, rno, ab):
    """直前モデルの3連単確率 (R,120)。オッズのない組は確率0。"""
    z = base_margin(P0, O, *ab) + booster.predict(features(P0, O, stadium, rno)).reshape(len(P0), 120)
    return _softmax(np.where(O > 0, z, -1e9))
