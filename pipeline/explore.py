import numpy as np, pickle, sys, time, itertools
import features, dataset, model as M, strategy as S
from parse import build as parse_build
VA0, TE0 = sys.argv[1], sys.argv[2]
parse_build()
D, feats = features.build(); T = dataset.race_table(D)
nf = len(feats)
X = D[feats].values.astype(np.float32).reshape(-1, 6, nf)
v = T.valid.values; d = T.date.values
tr, va, te = v & (d < VA0), v & (d >= VA0) & (d < TE0), v & (d >= TE0)
print("races", tr.sum(), va.sum(), te.sum(), d.min(), d.max())
t3 = T[["a", "b", "c"]].values
t = time.time()
m = M.train(X[tr].reshape(-1, nf), t3[tr], X[va].reshape(-1, nf), t3[va], feats=feats)
print("best", m.best_iteration, m.best_score["valid_0"]["pl"], round(time.time() - t))
sv, ste = [m.predict(X[k].reshape(-1, nf)).reshape(-1, 6) for k in (va, te)]
cal = M.fit_calibration(sv, t3[va])
print("cal t", cal["t1"], cal["t2"], cal["t3"], cal["nll"])
Pv, Pt = M.trifecta_probs(sv, cal), M.trifecta_probs(ste, cal)
pickle.dump(dict(Pv=Pv, Pt=Pt, Tv=T[va].reset_index(drop=True), Tt=T[te].reset_index(drop=True), cal=cal, feats=feats,
                 best=m.best_iteration), open("/tmp/claude-0/-home-user/7df97bdf-1b37-520f-957c-9f5c768f2e53/scratchpad/exp.pkl", "wb"))
m.save_model("/tmp/claude-0/-home-user/7df97bdf-1b37-520f-957c-9f5c768f2e53/scratchpad/blind.txt")
for nm, P, TT in (("valid", Pv, T[va]), ("test", Pt, T[te])):
    idx = TT.tri_idx.values; r = np.arange(len(idx))
    pr = S.all_probs(P)
    print(nm, "nll", -np.log(P[r, idx]).mean(), "tri top1", (P.argmax(1) == idx).mean(),
          "win acc", (pr["win"].argmax(1) == TT.a.values).mean(), "lane1", (TT.a.values == 0).mean())
imp = sorted(zip(m.feature_importance("gain"), feats), reverse=True)[:25]
print([(f, int(g)) for g, f in imp])
