"""市場オッズとAI確率の統合（Benter型の対数線形プーリング）。

  log P_blend(c) ∝ a·log P_AI(c) + b·log q(c)     q = オッズから逆算した市場の確率
  a,b は過去レースの最尤推定で決める。AIが市場にない情報を持っていれば a>0 になり、
  P_blend×オッズ（期待値）が高い買い目だけを選ぶことで回収率を上げる。
"""
import os, glob
import numpy as np
from scipy.optimize import minimize

ODDS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "odds")


def load_odds(T):
    """レース表 T の各行に確定オッズ (R,120) を対応させる。無い行は 0。"""
    O = np.zeros((len(T), 120), dtype=np.float32)
    key = (T.stadium.values * 100 + T.rno.values).astype(int)
    dates = T.date.values
    for f in sorted(glob.glob(os.path.join(ODDS_DIR, "*.npz"))):
        day = os.path.basename(f)[:10]
        rows = np.flatnonzero(dates == day)
        if not len(rows):
            continue
        z = np.load(f)
        pos = {int(k): i for i, k in enumerate(z["keys"])}
        for r in rows:
            i = pos.get(int(key[r]))
            if i is not None:
                O[r] = z["odds"][i]
    return O


def implied(O):
    """オッズ → 市場の確率（控除率を除いて正規化）。オッズ0（発売なし）は確率0。"""
    inv = np.where(O > 0, 1.0 / np.maximum(O, 1e-9), 0.0)
    return inv / np.maximum(inv.sum(1, keepdims=True), 1e-12)


def blend(P, O, a, b):
    q = implied(O)
    z = a * np.log(np.maximum(P, 1e-9)) + b * np.log(np.maximum(q, 1e-9))
    z = np.where(O > 0, z, -1e9)
    z -= z.max(1, keepdims=True)
    e = np.exp(z)
    return e / e.sum(1, keepdims=True)


def fit(P, O, idx):
    """最尤推定で (a, b) を求める。idx: 的中組の index"""
    lp, lq = np.log(np.maximum(P, 1e-9)), np.log(np.maximum(implied(O), 1e-9))
    ok = O > 0
    r = np.arange(len(idx))

    def nll(x):
        z = np.where(ok, x[0] * lp + x[1] * lq, -1e9)
        z = z - z.max(1, keepdims=True)
        return -(z[r, idx] - np.log(np.exp(z).sum(1))).mean()

    res = minimize(nll, [0.5, 0.5], method="Nelder-Mead", options=dict(xatol=1e-4, fatol=1e-7))
    return float(res.x[0]), float(res.x[1]), dict(nll=float(res.fun), nll_ai=float(nll([1, 0])), nll_market=float(nll([0, 1])))
