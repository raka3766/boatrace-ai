"""独自予想モデル。

1. LightGBM を Plackett-Luce（上位3着の並び）尤度のカスタム目的関数で学習し、各艇の「強さスコア」を出す。
2. 2着・3着は「1着艇（と2着艇）の枠番」に依存する補正行列を加えた条件付きソフトマックスで求める
   （例: 4号艇がまくって勝つと5号艇が付いてくる、1号艇が逃げると2号艇が残る、等の展開を学習）。
3. 以上から3連単120通りすべての確率を計算する。
"""
import itertools, json
import numpy as np
import lightgbm as lgb
from scipy.optimize import minimize

PERMS = np.array(list(itertools.permutations(range(6), 3)))  # (120,3) 0始まりの枠
STAGE_W = (1.0, 0.7, 0.5)


def top3_index(place6: np.ndarray) -> np.ndarray:
    """(R,6) の着順 → (R,3) 1〜3着の枠index。欠けていれば -1。"""
    out = np.full((len(place6), 3), -1, dtype=np.int64)
    for k in range(3):
        hit = place6 == k + 1
        ok = hit.sum(1) == 1
        out[ok, k] = hit[ok].argmax(1)
    return out


def make_objective(top3: np.ndarray):
    R = len(top3)
    rows = np.arange(R)

    def obj(preds, _data):
        s = preds.reshape(R, 6)
        grad = np.zeros_like(s)
        hess = np.zeros_like(s)
        rem = np.ones_like(s, dtype=bool)
        for k in range(3):
            z = np.where(rem, s, -np.inf)
            z = z - z.max(1, keepdims=True)
            p = np.exp(z)
            p /= p.sum(1, keepdims=True)
            grad += STAGE_W[k] * p
            grad[rows, top3[:, k]] -= STAGE_W[k]
            hess += STAGE_W[k] * p * (1 - p)
            rem[rows, top3[:, k]] = False
        return grad.reshape(-1), np.maximum(hess, 1e-6).reshape(-1)

    return obj


def pl_loss(s, top3):
    R = len(top3)
    rows = np.arange(R)
    rem = np.ones_like(s, dtype=bool)
    tot = 0.0
    for k in range(3):
        z = np.where(rem, s, -np.inf)
        z = z - z.max(1, keepdims=True)
        lp = z - np.log(np.exp(z).sum(1, keepdims=True))
        tot += -lp[rows, top3[:, k]].mean()
        rem[rows, top3[:, k]] = False
    return tot


def make_eval(top3):
    def ev(preds, _data):
        return "pl", pl_loss(preds.reshape(len(top3), 6), top3), False
    return ev


PARAMS = dict(learning_rate=0.03, num_leaves=31, min_data_in_leaf=200, feature_fraction=0.6,
              bagging_fraction=0.8, bagging_freq=1, lambda_l2=10.0, verbose=-1, num_threads=4, seed=7)


def train(Xtr, top3_tr, Xva=None, top3_va=None, rounds=3000, cat=("stadium",), feats=None, params=None):
    p = dict(PARAMS, **(params or {}))
    p["objective"] = make_objective(top3_tr)
    dtr = lgb.Dataset(Xtr, feature_name=feats, categorical_feature=list(cat), free_raw_data=False)
    kw = {}
    if Xva is not None:
        dva = lgb.Dataset(Xva, reference=dtr)
        kw = dict(valid_sets=[dva], feval=make_eval(top3_va),
                  callbacks=[lgb.early_stopping(150, verbose=False), lgb.log_evaluation(200)])
    return lgb.train(p, dtr, num_boost_round=rounds, **kw)


# ---------------- 条件付き確率の補正（キャリブレーション） ----------------

def _softmax(z):
    z = z - z.max(1, keepdims=True)
    p = np.exp(z)
    return p / p.sum(1, keepdims=True)


def fit_calibration(s, top3):
    """s:(R,6) スコア, top3:(R,3)。戻り値 dict(t1,b1,t2,C,t3,D,E)"""
    R = len(s)
    rows = np.arange(R)
    a, b, c = top3[:, 0], top3[:, 1], top3[:, 2]
    oh = lambda idx: np.eye(6)[idx]
    NEG = -1e9

    def f1(x):
        p = _softmax(x[0] * s + x[1:7])
        g = p - oh(a)
        return -np.log(p[rows, a]).mean(), np.concatenate([[(g * s).sum() / R], g.sum(0) / R])

    def f2(x):
        C = x[1:].reshape(6, 6)
        z = x[0] * s + C[a]
        z[rows, a] = NEG
        p = _softmax(z)
        g = p - oh(b)
        gC = np.zeros((6, 6))
        np.add.at(gC, a, g)
        return (-np.log(p[rows, b]).mean() + 1e-4 * (C ** 2).sum(),
                np.concatenate([[(g * s).sum() / R], (gC / R + 2e-4 * C).ravel()]))

    def f3(x):
        Dm, E = x[1:37].reshape(6, 6), x[37:].reshape(6, 6)
        z = x[0] * s + Dm[a] + E[b]
        z[rows, a] = NEG
        z[rows, b] = NEG
        p = _softmax(z)
        g = p - oh(c)
        g[rows, a] = 0
        g[rows, b] = 0
        gD, gE = np.zeros((6, 6)), np.zeros((6, 6))
        np.add.at(gD, a, g)
        np.add.at(gE, b, g)
        return (-np.log(p[rows, c]).mean() + 1e-4 * ((Dm ** 2).sum() + (E ** 2).sum()),
                np.concatenate([[(g * s).sum() / R], (gD / R + 2e-4 * Dm).ravel(), (gE / R + 2e-4 * E).ravel()]))

    r1 = minimize(f1, np.concatenate([[1.0], np.zeros(6)]), jac=True, method="L-BFGS-B")
    r2 = minimize(f2, np.concatenate([[1.0], np.zeros(36)]), jac=True, method="L-BFGS-B")
    r3 = minimize(f3, np.concatenate([[1.0], np.zeros(72)]), jac=True, method="L-BFGS-B")
    return dict(t1=r1.x[0], b1=r1.x[1:].tolist(), t2=r2.x[0], C=r2.x[1:].reshape(6, 6).tolist(),
                t3=r3.x[0], D=r3.x[1:37].reshape(6, 6).tolist(), E=r3.x[37:].reshape(6, 6).tolist(),
                nll=[float(r1.fun), float(r2.fun), float(r3.fun)])


IDENT = dict(t1=1.0, b1=[0] * 6, t2=1.0, C=np.zeros((6, 6)).tolist(), t3=1.0, D=np.zeros((6, 6)).tolist(),
             E=np.zeros((6, 6)).tolist())


def trifecta_probs(s, cal=IDENT):
    """s:(R,6) → (R,120) 3連単確率（PERMS の順）"""
    R = len(s)
    C, Dm, E = np.array(cal["C"]), np.array(cal["D"]), np.array(cal["E"])
    p1 = _softmax(cal["t1"] * s + np.array(cal["b1"]))
    # p2[r,a,b]
    z2 = cal["t2"] * s[:, None, :] + C[None]
    z2[:, np.arange(6), np.arange(6)] = -1e9
    z2 -= z2.max(2, keepdims=True)
    p2 = np.exp(z2)
    p2 /= p2.sum(2, keepdims=True)
    out = np.empty((R, 120))
    for j, (a, b, c) in enumerate(PERMS):
        z3 = cal["t3"] * s + Dm[a] + E[b]
        z3[:, [a, b]] = -1e9
        out[:, j] = p1[:, a] * p2[:, a, b] * _softmax(z3)[:, c]
    return out


def save_cal(cal, path):
    json.dump(cal, open(path, "w"))


def load_cal(path):
    return json.load(open(path))
