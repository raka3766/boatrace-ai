"""配当推定モデルを学習し、予想タイプ候補の成績を検証期間・テスト期間で一覧する。"""
import os, pickle, sys
import numpy as np
import strategy as S, payout as PO
SCRATCH = os.environ.get("BOAT_SCRATCH", "/tmp")
W = pickle.load(open(os.path.join(SCRATCH, "wf.pkl"), "rb"))
T, P, A, B = W["T"], W["P"], W["A"], W["B"]
v, d = T.valid.values, T.date.values
def sub(msk):
    return S.all_probs(P[msk].astype(np.float64)), T[msk].reset_index(drop=True), {k: x[msk] for k, x in A.items()}, {k: x[msk] for k, x in B.items()}
oof = v & (d >= W["edges"][0]) & (d < W["VA0"]); va = v & (d >= W["VA0"]) & (d < W["TE0"]); te = v & (d >= W["TE0"])
SO, SV, ST = sub(oof), sub(va), sub(te)
odds = {"va": {}, "te": {}}
boosters = {}
for kind in PO.KINDS:
    b = PO.train(kind, *SO, rounds=2000, valid=SV)
    boosters[kind] = b
    odds["va"][kind] = PO.predict(b, kind, SV[0], SV[2], SV[3]); odds["te"][kind] = PO.predict(b, kind, ST[0], ST[2], ST[3])
    for nm, (pr, TT, _, _) in (("va", SV), ("te", ST)):
        hit, pay = S.hit_index(TT, kind); ok = hit >= 0; r = np.flatnonzero(ok)
        pred = odds[nm][kind][r, hit[r]] * 100
        print(kind, nm, "rounds", b.best_iteration, "mean pay %.0f pred %.0f  corr(log) %.3f" % (pay[r].mean(), pred.mean(), np.corrcoef(np.log(pay[r]), np.log(pred))[0, 1]))
    b.save_model(os.path.join(SCRATCH, f"payout_{kind}.txt"))
pickle.dump(dict(SV=SV, ST=ST, odds=odds), open(os.path.join(SCRATCH, "tune.pkl"), "wb"))
