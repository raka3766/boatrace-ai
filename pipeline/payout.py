"""配当推定モデル。

オッズを取得しなくても「この買い目が当たったらいくら付くか」を、過去の払戻金から学習して推定する。
的中した買い目の払戻金だけを教師にするが、求めたいのは E[払戻 | 的中] なのでこれで正しい。
期待値 = AIの的中確率 × 推定配当。世間の人気の偏り（売れすぎ・売れなさすぎ）を拾うのが狙い。
"""
import numpy as np
import lightgbm as lgb
import strategy as S

KINDS = ["tri", "trio", "ex", "qu", "win"]
RACE_COLS = ["stadium", "rno", "rtype", "hour", "fixed"]
BOAT_COLS = ["cls_n", "nat_win", "nat_win_rk", "loc_win", "motor_2r", "age"]


def race_arrays(D):
    A = {c: D[c].values.reshape(-1, 6)[:, 0].astype(np.float32) for c in RACE_COLS}
    B = {c: D[c].values.reshape(-1, 6).astype(np.float32) for c in BOAT_COLS}
    return A, B


def feature_names(kind):
    k = len(S.COMBOS[kind][0])
    names = ["p", "rank", "logp", "pmax", "p1", "ent"] + RACE_COLS
    for i in range(k):
        names += [f"lane{i}", f"win{i}"] + [f"{c}{i}" for c in BOAT_COLS]
    return names


def features(kind, pr, A, B, rows=None, cols=None):
    """(n, F)。rows/cols を与えるとその (レース, 組) だけ、無ければ全組 (R*n_combos)。"""
    P = pr[kind]
    R, C = P.shape
    combos = np.array(S.COMBOS[kind])
    rank = np.argsort(np.argsort(-P, axis=1), axis=1).astype(np.float32)
    win = pr["win"]
    ent = -(win * np.log(win + 1e-12)).sum(1)
    if rows is None:
        rows = np.repeat(np.arange(R), C)
        cols = np.tile(np.arange(C), R)
    p = P[rows, cols]
    out = [p, rank[rows, cols], np.log(p + 1e-9), win.max(1)[rows], win[rows, 0], ent[rows]]
    out += [A[c][rows] for c in RACE_COLS]
    for i in range(combos.shape[1]):
        ln = combos[cols, i]
        out += [ln.astype(np.float32), win[rows, ln]] + [B[c][rows, ln] for c in BOAT_COLS]
    return np.column_stack(out).astype(np.float32)


PARAMS = dict(objective="gamma", learning_rate=0.05, num_leaves=31, min_data_in_leaf=100, feature_fraction=0.8,
              bagging_fraction=0.8, bagging_freq=1, lambda_l2=5.0, verbose=-1, num_threads=4, seed=3)


def train(kind, pr, T, A, B, rounds=400, valid=None):
    hit, pay = S.hit_index(T, kind)
    ok = (hit >= 0) & (pay > 0)
    rows = np.flatnonzero(ok)
    X = features(kind, pr, A, B, rows, hit[rows])
    ds = lgb.Dataset(X, pay[rows] / 100.0, feature_name=feature_names(kind))
    kw = {}
    if valid is not None:
        prv, Tv, Av, Bv = valid
        hv, pv = S.hit_index(Tv, kind)
        rv = np.flatnonzero((hv >= 0) & (pv > 0))
        kw = dict(valid_sets=[lgb.Dataset(features(kind, prv, Av, Bv, rv, hv[rv]), pv[rv] / 100.0, reference=ds)],
                  callbacks=[lgb.early_stopping(50, verbose=False)])
    return lgb.train(PARAMS, ds, num_boost_round=rounds, **kw)


def predict(booster, kind, pr, A, B):
    """(R, n_combos) の推定オッズ（100円あたりの払戻倍率）"""
    R, C = pr[kind].shape
    out = np.empty((R, C), dtype=np.float32)
    step = 20000
    for s in range(0, R, step):
        sub = {k: v[s:s + step] for k, v in pr.items()}
        As = {k: v[s:s + step] for k, v in A.items()}
        Bs = {k: v[s:s + step] for k, v in B.items()}
        out[s:s + step] = booster.predict(features(kind, sub, As, Bs)).reshape(-1, C)
    return out
