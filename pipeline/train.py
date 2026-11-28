"""時系列ウォークフォワードで学習し、検証・ブラインドテスト用の予測を作る。

  ブロックkの予測は「ブロックk開始日より前」のデータだけで学習したモデルが出す（未来の情報は使わない）。
  usage: python train.py VA0 TE0   例) python train.py 2026-06-01 2026-09-01
"""
import sys, os, pickle, time, json
import numpy as np
import features, dataset, model as M, strategy as S, payout as PO

SCRATCH = os.environ.get("BOAT_SCRATCH", "/tmp")
EDGES = ["2023-07-01", "2024-01-01", "2024-07-01", "2025-01-01", "2025-07-01", "2026-01-01"]


def main(VA0, TE0):
    D, feats = features.build()
    T = dataset.race_table(D)
    nf = len(feats)
    X = D[feats].values.astype(np.float32).reshape(-1, 6, nf)
    A, B = PO.race_arrays(D)
    v, d = T.valid.values, T.date.values
    t3 = T[["a", "b", "c"]].values
    edges = [e for e in EDGES if e < VA0] + [VA0, TE0, "9999"]
    print("races", v.sum(), d.min(), d.max(), flush=True)

    # 1) 検証ブロック用モデル（早期終了でラウンド数を決める）
    tr, va = v & (d < VA0), v & (d >= VA0) & (d < TE0)
    t = time.time()
    m = M.train(X[tr].reshape(-1, nf), t3[tr], X[va].reshape(-1, nf), t3[va], feats=feats)
    rounds = m.best_iteration
    print("rounds", rounds, m.best_score["valid_0"]["pl"], round(time.time() - t), "s", flush=True)

    scores = np.full((len(T), 6), np.nan)
    for k in range(len(edges) - 1):
        lo, hi = edges[k], edges[k + 1]
        blk = (d >= lo) & (d < hi)
        if lo == VA0:
            mk = m
        else:
            trk = v & (d < lo)
            t = time.time()
            mk = M.train(X[trk].reshape(-1, nf), t3[trk], feats=feats, rounds=rounds)
            print("block", lo, "train", trk.sum(), round(time.time() - t), "s", flush=True)
        scores[blk] = mk.predict(X[blk].reshape(-1, nf)).reshape(-1, 6)
        if lo == TE0:
            mk.save_model(os.path.join(SCRATCH, "model_blind.txt"))
    oof = v & (d >= edges[0]) & (d < VA0)
    cal = M.fit_calibration(scores[oof], t3[oof])
    print("cal", cal["t1"], cal["t2"], cal["t3"], cal["nll"], flush=True)
    has = ~np.isnan(scores[:, 0])
    P = np.zeros((len(T), 120), dtype=np.float32)
    P[has] = M.trifecta_probs(scores[has], cal)
    pickle.dump(dict(P=P, T=T, A=A, B=B, cal=cal, feats=feats, rounds=rounds, edges=edges, VA0=VA0, TE0=TE0,
                     scores=scores), open(os.path.join(SCRATCH, "wf.pkl"), "wb"))
    for nm, msk in (("oof", oof), ("valid", va), ("test", v & (d >= TE0))):
        idx = T.tri_idx.values[msk]; r = np.arange(len(idx)); Pm = P[msk]
        pr = S.all_probs(Pm)
        print(nm, len(idx), "nll %.4f" % -np.log(Pm[r, idx]).mean(), "tri1 %.4f" % (Pm.argmax(1) == idx).mean(),
              "win %.4f" % (pr["win"].argmax(1) == T.a.values[msk]).mean(), "lane1 %.4f" % (T.a.values[msk] == 0).mean())


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
