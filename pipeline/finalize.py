"""ブラインド検証の成績を stats.json に書き出し、本番モデル一式を models/ に保存し、直近の予想JSONを作る。
usage: BOAT_SCRATCH=... python finalize.py [--no-train]   （--no-train: 既存の models/ を再利用）
"""
import os, sys, json, pickle, shutil
import numpy as np
import lightgbm as lgb
import features, dataset, model as M, strategy as S, payout as PO, publish as PB
from daily import make_day

SCRATCH = os.environ.get("BOAT_SCRATCH", "/tmp")
NO_TRAIN = "--no-train" in sys.argv
BACKFILL_DAYS = 30
A = ("pmax", 0, 1.01)
# 予想師（キャラクター）と、実オッズを使う「オッズ狙い」
WHO = {"sanpuku": ("カタメ先生", "当てることを最優先。3連複で手堅く拾う守りの人"),
       "balance": ("バランス博士", "確率と配当の釣り合いを計算する理論派"),
       "chuana": ("中穴ハンター", "10〜30倍の“ちょうどいい配当”だけを待って撃つ"),
       "ana": ("穴党キャプテン", "30〜100倍の高配当ゾーンを攻める勝負師"),
       "oana": ("万舟ドリーマー", "めったに当たらないが当たれば万舟。夢を買う人"),
       "odds": ("オッズ職人", "実際のオッズを見て、売れていない割に来る買い目を拾う")}
ODDS = dict(id="odds", name="オッズ狙い", icon="📈", label="3連単", kind="tri", live=True, by="ev", n=3, pmin=0.04, ev=1.25,
            cond=A, desc="発売中の実オッズとAI確率を掛け合わせ、期待値1.25以上の買い目だけを狙う")
DROP = {"teppan", "kenjitsu", "honmei2"}

W = pickle.load(open(os.path.join(SCRATCH, "wf.pkl"), "rb"))
strategies = [s for s in json.load(open(os.path.join(SCRATCH, "strategies.json"))) if s["id"] not in DROP]
strategies.insert(0, ODDS)
for s in strategies:
    s["who"], s["tagline"] = WHO[s["id"]]
T, P, A_, B_, feats = W["T"], W["P"], W["A"], W["B"], W["feats"]
v, d = T.valid.values, T.date.values
te = v & (d >= W["TE0"])
Tt = T[te].reset_index(drop=True)
pr = S.all_probs(P[te].astype(np.float64))
At, Bt = {k: x[te] for k, x in A_.items()}, {k: x[te] for k, x in B_.items()}
blind_pb = {k: lgb.Booster(model_file=os.path.join(SCRATCH, f"payout_{k}.txt")) for k in PO.KINDS}
odds = {k: PO.predict(b, k, pr, At, Bt) for k, b in blind_pb.items()}

# ---- ブラインド検証の成績（日別） ----
dates = sorted(set(Tt.date))
di = np.searchsorted(dates, Tt.date.values)
rows, daily = {}, {}
for st in strategies:
    if st.get("live"):
        daily[st["id"]] = {k: [0] * len(dates) for k in ("races", "bets", "hits", "ret")}
        continue
    r, cost, ret = S.evaluate(pr, Tt, st, odds=odds)
    rows[st["id"]] = r
    bc = lambda x: np.bincount(di, x, len(dates)).astype(int).tolist()
    daily[st["id"]] = dict(races=bc(cost > 0), bets=bc(cost / 100), hits=bc(ret > 0), ret=bc(ret))
    print(st["name"], "hit %.3f roi %.3f" % (r["hit_rate"], r["roi"]))
win = pr["win"]; fav = win.argmax(1); idx = Tt.tri_idx.values
t3 = Tt[["a", "b", "c"]].values
order = np.argsort(-pr["tri"], 1)
pm = win.max(1)
conf = []
for (rank, lo), hi in zip(PB.CONF, [1.01] + [th for _, th in PB.CONF]):
    m = (pm >= lo) & (pm < hi)
    conf.append(dict(rank=rank, share=float(m.mean()), pred=float(pm[m].mean()), actual=float((fav[m] == t3[m, 0]).mean())))
model_stats = dict(win_acc=float((fav == t3[:, 0]).mean()), lane1_rate=float((t3[:, 0] == 0).mean()),
                   tri_top1=float((order[:, 0] == idx).mean()), tri_top6=float((order[:, :6] == idx[:, None]).any(1).mean()),
                   fav_top3=float((t3 == fav[:, None]).any(1).mean()), conf=conf,
                   train_from=str(d[v].min()), train_to=str(d[v].max()), train_races=int(v.sum()))
pub = [{k: s[k] for k in ("id", "name", "icon", "label", "desc", "kind", "who", "tagline")} | {"live": bool(s.get("live"))}
       for s in strategies]
today = str(d.max())
stats = dict(updated=str(d[v].max()), strategies=pub, model=model_stats, launch_date=today,
             backtest={"from": dates[0], "to": dates[-1], "n_races": int(len(Tt)), "rows": rows},
             daily=dict(dates=dates, rows=daily))

# ---- 本番モデル ----
D, feats2 = features.build()
T2 = dataset.race_table(D)
assert feats2 == feats and len(T2) == len(T)
if NO_TRAIN:
    final, cfg = PB.load_model()
    cfg.update(strategies=strategies, launch_date=today)
else:
    os.makedirs(PB.MODELS, exist_ok=True)
    X = D[feats].values.astype(np.float32).reshape(-1, 6, len(feats))
    allt3 = T[["a", "b", "c"]].values
    final = M.train(X[v].reshape(-1, len(feats)), allt3[v], feats=feats, rounds=W["rounds"])
    final.save_model(os.path.join(PB.MODELS, "model.txt"))
    oof = v & (d >= W["edges"][0])
    cal = M.fit_calibration(W["scores"][oof], allt3[oof])
    pro = S.all_probs(M.trifecta_probs(W["scores"][oof], cal))
    To = T[oof].reset_index(drop=True)
    Ao, Bo = {k: x[oof] for k, x in A_.items()}, {k: x[oof] for k, x in B_.items()}
    for k in PO.KINDS:
        PO.train(k, pro, To, Ao, Bo, rounds=blind_pb[k].num_trees()).save_model(os.path.join(PB.MODELS, f"payout_{k}.txt"))
    cfg = dict(feats=feats, cal=cal, strategies=strategies, rounds=int(W["rounds"]), launch_date=today,
               model_tag="v" + str(d[v].max()).replace("-", ""), train_races=int(v.sum()))
json.dump(cfg, open(os.path.join(PB.MODELS, "config.json"), "w"), ensure_ascii=False)

# ---- 予想JSON: 直近はブラインドモデルの予想＋結果、当日は本番モデル ----
shutil.rmtree(os.path.join(PB.OUT, "pred"), ignore_errors=True)
blind = lgb.Booster(model_file=os.path.join(SCRATCH, "model_blind.txt"))
bcfg = dict(cal=W["cal"], strategies=strategies)
for date in sorted(set(d[te]))[-BACKFILL_DAYS:]:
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
