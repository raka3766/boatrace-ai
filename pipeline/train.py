"""時系列ウォークフォワードで学習し、検証・ブラインドテスト用の予測を作る。

  ブロックkの予測は「ブロックk開始日より前」のデータだけで学習したモデルが出す（未来の情報は使わない）。
  配当推定モデルも同様に、ブロックkより前のブロックの払戻金だけで学習する。
  usage: python train.py morning|live TE0 [キャッシュ済み特徴量.pkl]
     morning: 朝の時点の情報だけ / live: 直前情報（展示タイム・進入・風波）も使う
"""
import sys, os, pickle, time
import numpy as np
import features, dataset, model as M, strategy as S, payout as PO

SCRATCH = os.environ.get("BOAT_SCRATCH", "/tmp")
EDGES = ["2021-01-01", "2022-01-01", "2023-01-01", "2024-01-01", "2025-01-01", "2026-01-01"]
LR = 0.05
PAY_KINDS = ["tri", "trio"]
PAY_ROUNDS = {"tri": 450, "trio": 400}


def main(variant, TE0, cache=None):
    if cache and os.path.exists(cache):
        D = pickle.load(open(cache, "rb"))
        feats = D.attrs["feats"]
    else:
        D, feats = features.build()
    if variant == "live":
        feats = feats + D.attrs["live_feats"]
    T = dataset.race_table(D)
    nf = len(feats)
    X = D[feats].values.astype(np.float32).reshape(-1, 6, nf)
    A, B = PO.race_arrays(D)
    del D
    v, d = T.valid.values, T.date.values
    t3 = T[["a", "b", "c"]].values
    edges = EDGES + [TE0, "9999"]
    par = dict(learning_rate=LR, num_threads=int(os.environ.get("BOAT_THREADS", 2)))
    print(variant, "races", v.sum(), d.min(), d.max(), "feats", nf, flush=True)

    # ラウンド数は最後の検証ブロックの早期終了で決め、全ブロックで共通に使う
    lo, hi = edges[-3], edges[-2]
    tr, va = v & (d < lo), v & (d >= lo) & (d < hi)
    t = time.time()
    m_last = M.train(X[tr].reshape(-1, nf), t3[tr], X[va].reshape(-1, nf), t3[va], feats=feats, params=par)
    rounds = m_last.best_iteration
    print("rounds", rounds, "pl %.5f" % m_last.best_score["valid_0"]["pl"], round(time.time() - t), "s", flush=True)

    scores = np.full((len(T), 6), np.nan)
    for k in range(len(edges) - 1):
        lo, hi = edges[k], edges[k + 1]
        blk = (d >= lo) & (d < hi)
        if lo == edges[-3]:
            mk = m_last
        else:
            trk = v & (d < lo)
            t = time.time()
            mk = M.train(X[trk].reshape(-1, nf), t3[trk], feats=feats, rounds=rounds, params=par)
            print("block", lo, "train", trk.sum(), round(time.time() - t), "s", flush=True)
        scores[blk] = mk.predict(X[blk].reshape(-1, nf)).reshape(-1, 6)
        if lo == TE0:
            mk.save_model(os.path.join(SCRATCH, f"model_blind_{variant}.txt"))
    del X
    oof = v & (d >= edges[0]) & (d < TE0)
    cal = M.fit_calibration(scores[oof], t3[oof])
    print("cal", round(cal["t1"], 3), round(cal["t2"], 3), round(cal["t3"], 3), flush=True)
    has = ~np.isnan(scores[:, 0])
    P = np.zeros((len(T), 120), dtype=np.float32)
    P[has] = M.trifecta_probs(scores[has], cal)

    # ---- 配当推定のウォークフォワード ----
    odds = {k: np.zeros((len(T), len(S.COMBOS[k])), dtype=np.float32) for k in PAY_KINDS}
    for k in range(1, len(edges) - 1):
        lo, hi = edges[k], edges[k + 1]
        trn, blk = v & (d >= edges[0]) & (d < lo), (d >= lo) & (d < hi)
        sub = lambda msk: (S.all_probs(P[msk].astype(np.float64)), T[msk].reset_index(drop=True),
                           {c: x[msk] for c, x in A.items()}, {c: x[msk] for c, x in B.items()})
        tr_ = sub(trn)
        bl_ = sub(blk)
        for kind in PAY_KINDS:
            b = PO.train(kind, *tr_, rounds=PAY_ROUNDS[kind])
            odds[kind][blk] = PO.predict(b, kind, bl_[0], bl_[2], bl_[3])
            if lo == TE0:
                b.save_model(os.path.join(SCRATCH, f"payout_blind_{variant}_{kind}.txt"))
        print("payout block", lo, flush=True)
    pickle.dump(dict(P=P, T=T, A=A, B=B, cal=cal, feats=feats, rounds=rounds, edges=edges, TE0=TE0, scores=scores,
                     odds=odds, lr=LR), open(os.path.join(SCRATCH, f"wf_{variant}.pkl"), "wb"), protocol=4)
    for nm, msk in (("oof", oof), ("test", v & (d >= TE0))):
        idx = T.tri_idx.values[msk]; r = np.arange(len(idx)); Pm = P[msk].astype(np.float64)
        pr = S.all_probs(Pm)
        print(nm, len(idx), "nll %.4f" % -np.log(Pm[r, idx]).mean(), "tri1 %.4f" % (Pm.argmax(1) == idx).mean(),
              "tri6 %.4f" % (np.argsort(-Pm, 1)[:, :6] == idx[:, None]).any(1).mean(),
              "win %.4f" % (pr["win"].argmax(1) == T.a.values[msk]).mean(), "lane1 %.4f" % (T.a.values[msk] == 0).mean(), flush=True)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else None)
