"""ブラインド検証の成績を stats.json に書き出し、本番モデル一式を models/ に保存し、直近の予想JSONを作る。"""
import os, json, pickle, shutil, datetime as dt
import numpy as np
import lightgbm as lgb
import features, dataset, model as M, strategy as S, payout as PO, publish as PB
from daily import make_day

SCRATCH = os.environ.get("BOAT_SCRATCH", "/tmp")
W = pickle.load(open(os.path.join(SCRATCH, "wf.pkl"), "rb"))
strategies = json.load(open(os.path.join(SCRATCH, "strategies.json")))
T, P, A, B, feats = W["T"], W["P"], W["A"], W["B"], W["feats"]
v, d = T.valid.values, T.date.values
te = v & (d >= W["TE0"])
Tt = T[te].reset_index(drop=True)
pr = S.all_probs(P[te].astype(np.float64))
At, Bt = {k: x[te] for k, x in A.items()}, {k: x[te] for k, x in B.items()}
blind_pb = {k: lgb.Booster(model_file=os.path.join(SCRATCH, f"payout_{k}.txt")) for k in PO.KINDS}
odds = {k: PO.predict(b, k, pr, At, Bt) for k, b in blind_pb.items()}

# ---- ブラインド検証の成績 ----
rows, series = {}, []
dates = sorted(set(Tt.date))
di = np.searchsorted(dates, Tt.date.values)
for st in strategies:
    r, cost, ret = S.evaluate(pr, Tt, st, odds=odds)
    rows[st["id"]] = r
    c = np.cumsum(np.bincount(di, cost, len(dates))); g = np.cumsum(np.bincount(di, ret, len(dates)))
    series.append(dict(name=st["name"], v=[round(float(x), 3) if y > 0 else None for x, y in zip(g / np.maximum(c, 1), c)]))
    print(st["name"], r)
win = pr["win"]; fav = win.argmax(1); r_ = np.arange(len(Tt)); idx = Tt.tri_idx.values
t3 = Tt[["a", "b", "c"]].values
order = np.argsort(-pr["tri"], 1)
pm = win.max(1)
conf = []
ths = [1.01] + [th for _, th in PB.CONF]
for (rank, lo), hi in zip(PB.CONF, ths):
    m = (pm >= lo) & (pm < hi)
    conf.append(dict(rank=rank, share=float(m.mean()), pred=float(pm[m].mean()), actual=float((fav[m] == t3[m, 0]).mean())))
tr_all = v
model_stats = dict(win_acc=float((fav == t3[:, 0]).mean()), lane1_rate=float((t3[:, 0] == 0).mean()),
                   tri_top1=float((order[:, 0] == idx).mean()), tri_top6=float((order[:, :6] == idx[:, None]).any(1).mean()),
                   fav_top3=float((t3 == fav[:, None]).any(1).mean()), conf=conf,
                   train_from=str(d[v].min()), train_to=str(d[v].max()), train_races=int(v.sum()))
print(model_stats)
pub = [{k: s[k] for k in ("id", "name", "icon", "label", "desc", "kind")} for s in strategies]
stats = dict(updated=str(d[v].max()), strategies=pub, model=model_stats,
             backtest={"from": dates[0], "to": dates[-1], "n_races": int(len(Tt)), "rows": rows,
                       "curve": dict(dates=dates, series=series)}, live=dict(days=0))

# ---- 本番モデル ----
os.makedirs(PB.MODELS, exist_ok=True)
D, feats2 = features.build()
T2 = dataset.race_table(D)
assert feats2 == feats and len(T2) == len(T)
X = D[feats].values.astype(np.float32).reshape(-1, 6, len(feats))
allt3 = T[["a", "b", "c"]].values
final = M.train(X[v].reshape(-1, len(feats)), allt3[v], feats=feats, rounds=W["rounds"])
final.save_model(os.path.join(PB.MODELS, "model.txt"))
oof = v & (d >= W["edges"][0])
cal = M.fit_calibration(W["scores"][oof], allt3[oof])
pro = S.all_probs(M.trifecta_probs(W["scores"][oof], cal))
To = T[oof].reset_index(drop=True)
Ao, Bo = {k: x[oof] for k, x in A.items()}, {k: x[oof] for k, x in B.items()}
for k in PO.KINDS:
    PO.train(k, pro, To, Ao, Bo, rounds=blind_pb[k].num_trees()).save_model(os.path.join(PB.MODELS, f"payout_{k}.txt"))
last = str(d[v].max())
today = str(d.max())
cfg = dict(feats=feats, cal=cal, strategies=strategies, rounds=int(W["rounds"]), launch_date=today,
           model_tag="v" + last.replace("-", ""), train_races=int(v.sum()))
json.dump(cfg, open(os.path.join(PB.MODELS, "config.json"), "w"), ensure_ascii=False)

# ---- 予想JSON: 直近14日はブラインドモデルの予想＋結果、当日は本番モデル ----
shutil.rmtree(os.path.join(PB.OUT, "pred"), ignore_errors=True)
blind = lgb.Booster(model_file=os.path.join(SCRATCH, "model_blind.txt"))
bcfg = dict(cal=W["cal"], strategies=strategies)
for date in sorted(set(d[te]))[-14:]:
    day = make_day(date, D, T, feats, blind, bcfg, blind_pb, "blind-" + W["TE0"])
    msk = d == date
    PB.grade(day, D[np.repeat(msk, 6)], T[msk].reset_index(drop=True), strategies)
    PB.dump(day, os.path.join(PB.OUT, "pred", f"{date}.json"))
if not v[d == today].any():
    pbs = {k: lgb.Booster(model_file=os.path.join(PB.MODELS, f"payout_{k}.txt")) for k in PO.KINDS}
    PB.dump(make_day(today, D, T, feats, final, cfg, pbs, cfg["model_tag"]), os.path.join(PB.OUT, "pred", f"{today}.json"))
PB.dump(stats, os.path.join(PB.OUT, "stats.json"))
PB.write_index()
print("done", today)
