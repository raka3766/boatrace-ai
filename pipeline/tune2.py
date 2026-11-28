"""ウォークフォワード予測（約4.7年ぶん）で、①確率の裾の補正 ②予想タイプの設定選び を行う。
テスト期間（TE0以降）は選定に使わず、最後に成績を確認するだけ。"""
import os, pickle, json, itertools, sys
import numpy as np
import strategy as S

SCRATCH = os.environ.get("BOAT_SCRATCH", "/tmp")
W = pickle.load(open(os.path.join(SCRATCH, "wf_morning.pkl"), "rb"))
T, P, OD = W["T"], W["P"].astype(np.float64), W["odds"]
v, d = T.valid.values, T.date.values
SEL0 = W["edges"][1]
oof = v & (d >= W["edges"][0]) & (d < W["TE0"])
sel = v & (d >= SEL0) & (d < W["TE0"])
te = v & (d >= W["TE0"])
idx = T.tri_idx.values

# ---- ① 確率の補正: 予測確率の帯ごとに実際の的中頻度と比べ、単調な写像で直す ----
def fit_tail(Pm, im, nb=60):
    p = Pm.ravel(); hit = np.zeros(Pm.shape, dtype=bool); hit[np.arange(len(im)), im] = True; hit = hit.ravel()
    edges = np.quantile(p, np.linspace(0, 1, nb + 1)); edges[-1] += 1e-9
    b = np.clip(np.searchsorted(edges, p, side="right") - 1, 0, nb - 1)
    n = np.bincount(b, minlength=nb); mp = np.bincount(b, p, nb) / np.maximum(n, 1); fr = np.bincount(b, hit, nb) / np.maximum(n, 1)
    ok = n > 0; mp, fr = mp[ok], fr[ok]
    fr = np.maximum.accumulate(np.maximum(fr, 1e-6))  # 単調化
    return mp.tolist(), fr.tolist()
def apply_tail(Pm, tail):
    x, y = np.log(np.array(tail[0])), np.log(np.array(tail[1]))
    q = np.exp(np.interp(np.log(np.maximum(Pm, 1e-12)), x, y))
    return q / q.sum(1, keepdims=True)
tail = fit_tail(P[oof], idx[oof])
print("tail map (pred -> actual):", [(round(a, 5), round(b, 5)) for a, b in list(zip(*tail))[::6]])
Pc = P.copy(); has = P.sum(1) > 0; Pc[has] = apply_tail(P[has], tail)
for nm, m in (("sel", sel), ("test", te)):
    r = np.arange(m.sum())
    print(nm, "nll raw %.4f cal %.4f" % (-np.log(P[m][r, idx[m]]).mean(), -np.log(Pc[m][r, idx[m]]).mean()))

# ---- ② 予想タイプの設定選び ----
def pack(m, PP):
    return S.all_probs(PP[m]), T[m].reset_index(drop=True), {k: x[m] for k, x in OD.items()}
SETS = {"raw": {"sel": pack(sel, P), "te": pack(te, P)}, "cal": {"sel": pack(sel, Pc), "te": pack(te, Pc)}}
years = SETS["cal"]["sel"][1].date.str[:4].values
A = ("pmax", 0, 1.01)
def G(base, **grid):
    return [dict(base, **dict(zip(grid, vals))) for vals in itertools.product(*grid.values())]
F = dict(fill=[4, 5], fev=[0, .8, .9])   # 厳選以外は1レース4点以上
TYPES = [
    ("gensen", 0.04, G(dict(kind="tri", cond=A), n=[1, 2, 3], pmin=[.05, .06, .08, .1], ev=[1.0, 1.05])),
    ("sanpuku", 0.12, G(dict(kind="trio", cond=A), n=[2, 3], pmin=[.12, .15, .2], ev=[.9, .95, 1.0], fpmin=[0, .05], **F)),
    ("balance", 0.15, G(dict(kind="tri", cond=A), n=[3, 4], pmin=[.03, .04, .06, .08], ev=[.9, .95, 1.0], fpmin=[.01, .02, .03], **F)),
    ("chuana", 0.08, G(dict(kind="tri", by="ev", omin=10, cond=A), omax=[30, 50], n=[2, 3], ev=[.95, 1.0, 1.05], pmin=[0, .02], **F)),
    ("ana", 0.10, G(dict(kind="tri", by="ev", omin=30, omax=100, cond=A), n=[2, 3], ev=[1.0, 1.1, 1.2], pmin=[.005, .01, .015], fpmin=[0, .005, .01], **F)),
    ("oana", 0.05, G(dict(kind="tri", by="ev", omin=100, cond=A), n=[2, 3], ev=[1.0, 1.1, 1.2], pmin=[.002, .004], fpmin=[0, .002], **F)),
]
def ev(which, key, st):
    pr, TT, od = SETS[which][key]
    return S.evaluate(pr, TT, st, odds=od)
out = {}
for which in ("raw",):
    print("=====", which)
    for sid, share, cands in TYPES:
        best = None
        for c in cands:
            r, cost, ret = ev(which, "sel", c)
            if r["races"] / sel.sum() < share:
                continue
            # 年ごとのばらつきが大きい設定は割り引く（たまたま当たった年に引っ張られないように）
            ys = [ret[years == y].sum() / max(cost[years == y].sum(), 1) for y in sorted(set(years))]
            r["score"] = r["roi"] - 0.5 * float(np.std(ys))
            if best is None or r["score"] > best[1]["score"]:
                best = (c, r, cost, ret)
        c, r, cost, ret = best
        t = ev(which, "te", c)[0]
        yr = " ".join(f"{y}:{ret[years == y].sum() / max(cost[years == y].sum(), 1):.2f}" for y in sorted(set(years)))
        print(f"{sid:8s} SEL R={r['races']:6d}({r['races'] / sel.sum():.2f}) hit={r['hit_rate']:.3f} roi={r['roi']:.3f} [{yr}] | TEST R={t['races']:5d} pts={t['bets'] / max(t['races'], 1):.1f} hit={t['hit_rate']:.3f} avg={t['avg_pay']:.0f} roi={t['roi']:.3f}  # "
              + " ".join(f"{k}={x}" for k, x in c.items() if k != "cond"))
        out[(which, sid)] = c
pickle.dump(dict(tail=tail, chosen=out), open(os.path.join(SCRATCH, "tune2.pkl"), "wb"))
