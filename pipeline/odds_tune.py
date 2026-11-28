"""「オッズ狙い」の設定を、確定オッズを使って選ぶ。
選定期間（TE0 より前でオッズがある日）の回収率だけで選び、テスト期間は確認のみ。
注意: 検証は確定オッズ。実運用は締切前のオッズで買うため、実際の回収率はこれより下がりうる。"""
import os, pickle, json, itertools
import numpy as np
import strategy as S, market as MK, publish as PB

SCRATCH = os.environ.get("BOAT_SCRATCH", "/tmp")
W = pickle.load(open(os.path.join(SCRATCH, "wf_morning.pkl"), "rb"))
TU = pickle.load(open(os.path.join(SCRATCH, "tune2.pkl"), "rb"))
USE_CAL = os.environ.get("BOAT_CAL", "1") == "1"
T, P = W["T"], W["P"].astype(np.float64)
O = MK.load_odds(T)
v, d = T.valid.values, T.date.values
has = v & (O.max(1) > 0) & (T.tri_idx.values >= 0)
P[has] = PB.calibrate(P[has], TU["tail"] if USE_CAL else None)
sel, te = has & (d < W["TE0"]), has & (d >= W["TE0"])
print("races with odds: sel", sel.sum(), d[sel].min(), d[sel].max(), "| test", te.sum())
a, b, info = MK.fit(P[sel], O[sel], T.tri_idx.values[sel])
print("blend fit a=%.3f b=%.3f" % (a, b), {k: round(x, 4) for k, x in info.items()})
A = ("pmax", 0, 1.01)
sets = {k: (S.all_probs(P[m]), T[m].reset_index(drop=True), {"tri": O[m]}) for k, m in (("sel", sel), ("te", te))}
best = None
KEYS = ("ev", "pmin", "n", "fill", "fev", "fpmin")
for ev, pmin, n, fill, fev, fpmin in itertools.product([1.1, 1.2, 1.3], [.03, .05], [2, 3], [4, 5], [0, .9, 1.0], [.01, .02, .03]):
    st = dict(kind="tri", by="ev", cond=A, ev=ev, pmin=pmin, n=n, fill=fill, fev=fev, fpmin=fpmin)
    r = {k: S.evaluate(pr, TT, st, odds=od)[0] for k, (pr, TT, od) in sets.items()}
    x, y = r["sel"], r["te"]
    print(f"ev>={ev} pmin={pmin} n={n} fill={fill} fev={fev} fpmin={fpmin}: SEL R={x['races']:5d} bets={x['bets']:6d} hit={x['hit_rate']:.3f} roi={x['roi']:.3f} | TEST R={y['races']:5d} bets={y['bets']:6d} hit={y['hit_rate']:.3f} roi={y['roi']:.3f}")
    if x["races"] >= 0.25 * sel.sum() and (best is None or x["roi"] > best[1]["roi"]):
        best = (st, x, y)
st, x, y = best
print("CHOSEN", {k: st[k] for k in KEYS}, "SEL roi %.3f TEST roi %.3f" % (x["roi"], y["roi"]))
json.dump(dict(params={k: st[k] for k in KEYS}, sel_row=x, test_row=y, sel_from=str(d[sel].min()), sel_to=str(d[sel].max())),
          open(os.path.join(SCRATCH, "odds_tune.json"), "w"))
