"""直前モデル（ボート）の月ごとウォークフォワード学習と本番モデルの保存。
  月mの予測は「m より前の月」の確定オッズ・結果だけで学習したモデルが出す。
  usage: BOAT_SCRATCH=... python train_live.py
"""
import os, json, pickle
import numpy as np
import market as MK, livemodel as L, publish as PB

SCRATCH = os.environ.get("BOAT_SCRATCH", "/tmp")
MIN_TRAIN_MONTHS = 2

W = pickle.load(open(os.path.join(SCRATCH, "wf_morning.pkl"), "rb"))
T, P0 = W["T"], W["P"].astype(np.float64)
O = MK.load_odds(T).astype(np.float64)
v, d = T.valid.values, T.date.values
has = v & (O.max(1) > 0) & (T.tri_idx.values >= 0) & (P0.sum(1) > 0)
idx, st_, rn = T.tri_idx.values, T.stadium.values, T.rno.values
ym = np.array([x[:7] for x in d])
months = sorted(set(ym[has]))
months = [m for m in months if (has & (ym == m)).sum() >= 1500]     # 端数の月は除く
print("months with odds:", months, "races", has.sum(), flush=True)
pk = lambda m: (P0[m], O[m], idx[m], st_[m], rn[m])
PL = np.zeros(P0.shape, dtype=np.float32)
tested = np.zeros(len(T), dtype=bool)
rounds_hist = []
for k in range(MIN_TRAIN_MONTHS, len(months)):
    m = months[k]
    tr_all = has & np.isin(ym, months[:k])
    tr, va = has & np.isin(ym, months[:k - 1]), has & (ym == months[k - 1])
    ab = MK.fit(P0[tr_all], O[tr_all], idx[tr_all])[:2]
    r = L.train(*pk(tr), ab, valid=pk(va), rounds=600).best_iteration          # ラウンド数は直前の月で決める
    bst = L.train(*pk(tr_all), ab, rounds=max(r, 20))
    te = has & (ym == m)
    PL[te] = L.predict(bst, P0[te], O[te], st_[te], rn[te], ab)
    tested |= te
    rounds_hist.append(r)
    rr = np.arange(te.sum()); i = idx[te]
    q = MK.implied(O[te]); bl = MK.blend(P0[te], O[te], *ab)
    print(f"{m} train {tr_all.sum():6d} rounds {r:3d} a={ab[0]:.2f} b={ab[1]:.2f} | nll morning {-np.log(P0[te][rr, i]).mean():.4f} market {-np.log(q[rr, i]).mean():.4f} "
          f"blend {-np.log(bl[rr, i]).mean():.4f} live {-np.log(np.maximum(PL[te][rr, i], 1e-12)).mean():.4f}", flush=True)
# 本番モデル: オッズのある全レースで学習
ab = MK.fit(P0[has], O[has], idx[has])[:2]
rounds = int(np.median(rounds_hist))
L.train(*pk(has), ab, rounds=rounds).save_model(os.path.join(PB.MODELS, "live.txt"))
pickle.dump(dict(PL=PL, tested=tested, has=has, O=O.astype(np.float32), ab=ab, rounds=rounds, months=months),
            open(os.path.join(SCRATCH, "bwf_live.pkl"), "wb"), protocol=4)
json.dump(dict(ab=list(ab), rounds=rounds, months=months), open(os.path.join(SCRATCH, "live_meta.json"), "w"))
print("saved live model: rounds", rounds, "ab", ab)
