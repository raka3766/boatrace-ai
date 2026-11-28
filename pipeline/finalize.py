"""検証結果を stats.json に書き出し、本番モデル一式を models/ に保存し、直近の予想JSONを作る。
usage: BOAT_SCRATCH=... python finalize.py [--no-train]   （--no-train: 既存の models/ の着順モデルを再利用）

  前提: train.py（ウォークフォワード）→ tune2.py（確率補正・設定選び）→ odds_tune.py（オッズ狙いの設定）
"""
import os, sys, json, pickle, glob
import numpy as np
import lightgbm as lgb
import features, dataset, model as M, strategy as S, payout as PO, publish as PB, market as MK
from daily import make_day, day_probs

SCRATCH = os.environ.get("BOAT_SCRATCH", "/tmp")
NO_TRAIN = "--no-train" in sys.argv
BACKFILL_DAYS = 30
A = ("pmax", 0, 1.01)
META = {  # id: (名前, 券種ラベル, 予想師, ひとこと, 説明)
    "odds": ("オッズ狙い", "3連単", "オッズ職人", "実際のオッズを見て、売れていない割に来る買い目を拾う",
             "発売中の実オッズとAI確率を掛け合わせ、市場が過小評価している買い目だけを狙う"),
    "gensen": ("厳選", "3連単", "見送り名人", "ほとんどのレースを見送り、期待値が合うときだけ1点で勝負する",
               "AI確率が高く、推定配当から見て期待値1.0以上の買い目だけ。長期検証で回収率が最も高い"),
    "sanpuku": ("3連複", "3連複", "カタメ先生", "当てることを最優先。3連複で手堅く拾う守りの人", "上位3艇を順不同で。期待値の低い組は切る"),
    "balance": ("バランス", "3連単", "バランス博士", "確率と配当の釣り合いを計算する理論派", "3連単を確率と期待値の両方で絞る標準型"),
    "chuana": ("中穴", "3連単", "中穴ハンター", "10倍台〜の“ちょうどいい配当”だけを待って撃つ", "推定10倍以上の中配当で、人気の割に来る確率が高い買い目だけ"),
    "ana": ("穴狙い", "3連単", "穴党キャプテン", "30〜100倍の高配当ゾーンを攻める勝負師", "推定30〜100倍の高配当ゾーンから期待値の高い順に"),
    "oana": ("大穴", "3連単", "万舟ドリーマー", "めったに当たらないが当たれば万舟。夢を買う人", "推定100倍超の万舟券狙い"),
}

W = pickle.load(open(os.path.join(SCRATCH, "wf_morning.pkl"), "rb"))
TU = pickle.load(open(os.path.join(SCRATCH, "tune2.pkl"), "rb"))
OT = json.load(open(os.path.join(SCRATCH, "odds_tune.json")))
USE_CAL = os.environ.get("BOAT_CAL", "1") == "1"
tail = TU["tail"] if USE_CAL else None
strategies = [dict(id="odds", kind="tri", live=True, by="ev", cond=A, **OT["params"])]
strategies += [dict(TU["chosen"][("cal" if USE_CAL else "raw", sid)], id=sid) for sid in ("gensen", "sanpuku", "balance", "chuana", "ana", "oana")]
for s in strategies:
    s["name"], s["label"], s["who"], s["tagline"], s["desc"] = META[s["id"]]
    s["icon"] = ""
T, P_raw, feats, EST = W["T"], W["P"].astype(np.float64), W["feats"], W["odds"]
has = P_raw.sum(1) > 0
P = P_raw.copy()
P[has] = PB.calibrate(P_raw[has], tail)
v, d = T.valid.values, T.date.values
TE0 = W["TE0"]
te = v & (d >= TE0)
sel = v & (d >= W["edges"][1]) & (d < TE0)
O = MK.load_odds(T)


def evaluate_set(msk):
    """戻り値: {sid: (集計, cost配列, ret配列)}。オッズ狙いは確定オッズのあるレースだけで評価。"""
    Tm = T[msk].reset_index(drop=True)
    pr = S.all_probs(P[msk])
    od = {k: x[msk] for k, x in EST.items()}
    out = {}
    for st in strategies:
        if st.get("live"):
            ok = O[msk].max(1) > 0
            r, cost, ret = S.evaluate(pr, Tm, st, odds={"tri": O[msk]})
            cost, ret = cost * ok, ret * ok
            r = dict(races=int((cost > 0).sum()), bets=int(cost.sum() / 100), cost=float(cost.sum()), ret=float(ret.sum()),
                     hits=int((ret > 0).sum()))
            r.update(roi=r["ret"] / max(r["cost"], 1), hit_rate=r["hits"] / max(r["races"], 1), avg_pay=r["ret"] / max(r["hits"], 1))
        else:
            r, cost, ret = S.evaluate(pr, Tm, st, odds=od)
        out[st["id"]] = (r, cost, ret)
    return out, Tm, pr


# ---- ブラインドテストの成績（日別）と、設定を選んだ長期検証期間の成績 ----
E, Tt, pr = evaluate_set(te)
dates = sorted(set(Tt.date))
di = np.searchsorted(dates, Tt.date.values)
bc = lambda x: np.bincount(di, x, len(dates)).astype(int).tolist()
rows = {sid: r for sid, (r, _, _) in E.items()}
daily = {sid: dict(races=bc(c > 0), bets=bc(c / 100), hits=bc(g > 0), ret=bc(g)) for sid, (_, c, g) in E.items()}
for sid, r in rows.items():
    print(f"TEST {sid:8s} R={r['races']:5d} hit {r['hit_rate']:.3f} roi {r['roi']:.3f}")
EL, _, _ = evaluate_set(sel)
long_rows = {sid: r for sid, (r, _, _) in EL.items() if sid != "odds"}
long_rows["odds"] = OT["sel_row"]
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
print(model_stats)
old_cfg = json.load(open(os.path.join(PB.MODELS, "config.json"))) if os.path.exists(os.path.join(PB.MODELS, "config.json")) else {}
launch = old_cfg.get("launch_date", str(d.max()))
pub = [{k: s[k] for k in ("id", "name", "icon", "label", "desc", "kind", "who", "tagline")} | {"live": bool(s.get("live"))}
       for s in strategies]
stats = dict(updated=str(d[v].max()), strategies=pub, model=model_stats, launch_date=launch,
             backtest={"from": dates[0], "to": dates[-1], "n_races": int(len(Tt)), "rows": rows,
                       "long": {"from": W["edges"][1], "to": TE0, "n_races": int(sel.sum()), "rows": long_rows,
                                "odds_from": OT["sel_from"], "odds_to": OT["sel_to"]}},
             daily=dict(dates=dates, rows=daily))

# ---- 本番モデル ----
D, feats2 = features.build()
T2 = dataset.race_table(D)
assert feats2 == feats and len(T2) == len(T)
allt3 = T[["a", "b", "c"]].values
os.makedirs(PB.MODELS, exist_ok=True)
if NO_TRAIN:
    final = lgb.Booster(model_file=os.path.join(PB.MODELS, "model.txt"))
else:
    X = D[feats].values.astype(np.float32).reshape(-1, 6, len(feats))
    final = M.train(X[v].reshape(-1, len(feats)), allt3[v], feats=feats, rounds=W["rounds"],
                    params=dict(learning_rate=W["lr"], num_threads=4))
    final.save_model(os.path.join(PB.MODELS, "model.txt"))
    del X
oof = v & (d >= W["edges"][0])
cal = M.fit_calibration(W["scores"][oof], allt3[oof])
pro = S.all_probs(M.trifecta_probs(W["scores"][oof], cal))
To = T[oof].reset_index(drop=True)
Ao, Bo = {k: x[oof] for k, x in W["A"].items()}, {k: x[oof] for k, x in W["B"].items()}
for f in glob.glob(os.path.join(PB.MODELS, "payout_*.txt")):
    os.remove(f)
blind_pb = {}
for k in EST:
    b = PO.train(k, pro, To, Ao, Bo, rounds=450 if k == "tri" else 400)
    b.save_model(os.path.join(PB.MODELS, f"payout_{k}.txt"))
    blind_pb[k] = lgb.Booster(model_file=os.path.join(SCRATCH, f"payout_blind_morning_{k}.txt"))
cfg = dict(feats=feats, cal=cal, tail=tail, strategies=strategies, pv=int(old_cfg.get("pv", 1)) + 1, rounds=int(W["rounds"]), lr=W["lr"], launch_date=launch,
           model_tag="v" + str(d[v].max()).replace("-", ""), train_races=int(v.sum()))
json.dump(cfg, open(os.path.join(PB.MODELS, "config.json"), "w"), ensure_ascii=False)

# ---- 予想JSON: 公開日より前の直近30日は、ブラインドモデルの予想＋結果で作り直す。公開日以降は触らない ----
for f in glob.glob(os.path.join(PB.OUT, "pred", "*.json")):
    if os.path.basename(f)[:10] < launch:
        os.remove(f)
blind = lgb.Booster(model_file=os.path.join(SCRATCH, "model_blind_morning.txt"))
bcfg = dict(cal=W["cal"], tail=tail, strategies=strategies)
live_st = strategies[0]
for date in [x for x in dates if x < launch][-BACKFILL_DAYS:]:
    day = make_day(date, D, T, feats, blind, bcfg, blind_pb, "blind-" + TE0)
    msk = d == date
    Dd, Td, Pd = day_probs(date, D, T, feats, blind, W["cal"])
    Pd = PB.calibrate(Pd, tail)
    Od = O[msk]
    by = {(int(t.stadium), int(t.rno)): k for k, t in enumerate(Td.itertuples())}
    for s in day["stadiums"]:
        for r in s["races"]:
            k = by[(s["code"], r["rno"])]
            if Od[k].max() > 0:   # 過去日は確定オッズで「オッズ狙い」を再現
                PB.set_live_picks(r, live_st, Pd[k], Od[k], "確定")
    PB.grade(day, Dd, Td, strategies)
    PB.dump(day, os.path.join(PB.OUT, "pred", f"{date}.json"))
PB.dump(stats, os.path.join(PB.OUT, "stats.json"))
PB.write_index()
print("done", launch)
