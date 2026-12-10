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
META = {  # id: (名前, 予想師, ひとこと, 説明, 狙い（コメント用）)
    "odds": ("オッズ狙い", "オッズ職人", "実際のオッズを見て、売れていない割に来る買い目を拾う",
             "発売中の実オッズとAI確率を掛け合わせ、市場が過小評価している買い目だけを狙う",
             "実際のオッズがAIの確率に比べて高すぎる（＝売れていない）買い目を探し、期待値の高い順に買う"),
    "gensen": ("厳選", "見送り名人", "ほとんどのレースを見送り、期待値が合うときだけ1点で勝負する",
               "AI確率が高く、推定配当から見て期待値1.0以上の買い目だけを1点で",
               "当たる確率が高く、しかも配当が見合う買い目が1つだけあるレースを待ち、1点で勝負する"),
    "kaishu": ("回収率重視", "ソロバン師匠", "当てるより増やす。期待値1.0以上がそろったレースだけ買う",
               "期待値1.0以上の買い目が複数そろうレースだけに絞り、長期の回収率を最優先する",
               "的中率よりも回収率を優先し、期待値1.0以上の買い目が2点以上そろったレースだけを買う"),
    "tekichu": ("的中率重視", "アテル名人", "3連単を広めに押さえて、とにかく当てにいく",
                "本命が堅いレースで3連単を確率順に広く買い、3連単の的中率を最優先する",
                "3連単を確率の高い順に広く押さえて的中率を最優先する。極端に期待値の低い買い目だけ外す"),
    "sanpuku": ("3連複", "カタメ先生", "3連複は当たりやすいので点数を絞り、手堅く拾う",
                "上位3艇を順不同で。当たりやすい券種なので少点数に絞る",
                "3着以内に入る3艇を順不同で当てる。20通りしかなく当たりやすいので、少ない点数に絞る"),
    "balance": ("バランス", "バランス博士", "確率と配当の釣り合いを計算する理論派",
                "3連単を確率と期待値の両方で絞る標準型", "当たる確率が高めで、配当も見合う3連単を中心に組む標準型"),
    "chuana": ("中穴", "中穴ハンター", "10倍台〜の“ちょうどいい配当”を多めの点数で狙う",
               "推定10倍以上の中配当ゾーンで、人気の割に来る確率が高い買い目を多めに",
               "10倍以上の中配当ゾーンで、売れている割に来る確率が高い買い目を探す。1点あたりは当たりにくいので点数を多めにする"),
    "oana": ("大穴", "万舟ドリーマー", "めったに当たらないので点数を多く。当たれば万舟",
             "推定100倍超の万舟券を、多めの点数で狙う",
             "100倍超の万舟券だけを狙う。1点ずつはほとんど当たらないので、点数を多くして網を広げる"),
}
ORDER = ("gensen", "kaishu", "tekichu", "sanpuku", "balance", "chuana", "oana")
KLABEL = {"tri": "3連単", "trio": "3連複"}

W = pickle.load(open(os.path.join(SCRATCH, "wf_morning.pkl"), "rb"))
TU = pickle.load(open(os.path.join(SCRATCH, "tune2.pkl"), "rb"))
OT = json.load(open(os.path.join(SCRATCH, "odds_tune.json")))
USE_CAL = os.environ.get("BOAT_CAL", "1") == "1"
tail = TU["tail"] if USE_CAL else None
strategies = [dict(id="odds", kind="tri", live=True, by="ev", cond=A, **OT["params"])]
strategies += [dict(TU["chosen"][("cal" if USE_CAL else "raw", sid)], id=sid) for sid in ORDER]
# 直前モデルに切り替えるタイプ（choose_live.py の結果）。朝モデルの設定は am として残し、オッズが出るまでの暫定の買い目に使う
SELKEYS = ("n", "pmin", "ev", "by", "omin", "omax", "fill", "fev", "fpmin", "min_pts", "cond")
LC_PATH = os.path.join(SCRATCH, "live_choice.json")
LC = json.load(open(LC_PATH)) if os.path.exists(LC_PATH) else {}
LW = pickle.load(open(os.path.join(SCRATCH, "bwf_live.pkl"), "rb")) if LC else None
for s in strategies:
    c = LC.get(s["id"])
    if not c:
        continue
    am = None if s.get("live") else {k: s[k] for k in SELKEYS if k in s}
    for k in SELKEYS:
        s.pop(k, None)
    s.update(c, live=True)
    if am:
        s["am"] = am
for s in strategies:
    s["name"], s["who"], s["tagline"], s["desc"], s["aim"] = META[s["id"]]
    s["label"], s["icon"] = KLABEL[s["kind"]], ""
    s["min"] = int(s.get("fill") or s.get("min_pts") or 1)
    if s.get("live") and s["id"] != "odds":
        s["aim"] += "。締切の約1時間前と締切直前（15分前以内）に実際のオッズを取得し、直前モデル（朝の評価＋オッズ）で選び直す"
T, P_raw, feats, EST = W["T"], W["P"].astype(np.float64), W["feats"], W["odds"]
has = P_raw.sum(1) > 0
P = P_raw.copy()
P[has] = PB.calibrate(P_raw[has], tail)
v, d = T.valid.values, T.date.values
TE0 = W["TE0"]
te = v & (d >= TE0)
sel = v & (d >= W["edges"][1]) & (d < TE0)
O = MK.load_odds(T)
PL = LW["PL"].astype(np.float64) if LW else None
tested = LW["tested"] if LW else np.zeros(len(T), dtype=bool)
ym_all = np.array([x[:7] for x in d])
live_sel = tested & (ym_all < max(ym_all[tested])) if tested.any() else tested


def evaluate_set(msk):
    """戻り値: {sid: (集計, cost配列, ret配列)}。オッズ狙いは確定オッズのあるレースだけで評価。"""
    Tm = T[msk].reset_index(drop=True)
    pr = S.all_probs(P[msk])
    od = {k: x[msk] for k, x in EST.items()}
    out = {}
    for st in strategies:
        if st.get("live"):
            ok = (O[msk].max(1) > 0) & (tested[msk] if PL is not None else True)
            prl = S.all_probs(PL[msk]) if PL is not None else pr       # 直前モデルのウォークフォワード予測
            r, cost, ret = S.evaluate(prl, Tm, st, odds={"tri": O[msk]})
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
LIVE_IDS = {s["id"] for s in strategies if s.get("live")}
long_rows = {sid: r for sid, (r, _, _) in EL.items() if sid not in LIVE_IDS}
if PL is not None and live_sel.any():
    ELL, _, _ = evaluate_set(live_sel)
    long_rows.update({sid: r for sid, (r, _, _) in ELL.items() if sid in LIVE_IDS})
else:
    long_rows["odds"] = OT["sel_row"]
for sid, r in long_rows.items():
    print(f"LONG {sid:8s} R={r['races']:6d} hit {r['hit_rate']:.3f} roi {r['roi']:.3f}")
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
pub = [{k: s[k] for k in ("id", "name", "icon", "label", "desc", "kind", "who", "tagline", "aim", "min")} | {"live": bool(s.get("live"))}
       for s in strategies]
stats = dict(updated=str(d[v].max()), strategies=pub, model=model_stats, launch_date=launch,
             backtest={"from": dates[0], "to": dates[-1], "n_races": int(len(Tt)), "rows": rows,
                       "long": {"from": W["edges"][1], "to": TE0, "n_races": int(sel.sum()), "rows": long_rows,
                                "odds_from": (str(d[live_sel].min()) if live_sel.any() else OT["sel_from"]),
                                "odds_to": (str(d[live_sel].max()) if live_sel.any() else OT["sel_to"])}},
             daily=dict(dates=dates, rows=daily))

# ---- 本番モデル ----
D, feats2 = features.build()
T2 = dataset.race_table(D)
assert feats2 == feats
# D/T2 は現在のデータ（検証時より新しい日を含む）。検証時の表 T とは日付ごとに並びが同じなので、過去日は日付で対応させる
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
if LW:
    cfg.update(live_ab=list(LW["ab"]), live_rounds=int(LW["rounds"]))
json.dump(cfg, open(os.path.join(PB.MODELS, "config.json"), "w"), ensure_ascii=False)

# ---- 予想JSON: 公開日より前の直近30日は、ブラインドモデルの予想＋結果で作り直す。公開日以降は触らない ----
for f in glob.glob(os.path.join(PB.OUT, "pred", "*.json")):
    if os.path.basename(f)[:10] < launch:
        os.remove(f)
blind = lgb.Booster(model_file=os.path.join(SCRATCH, "model_blind_morning.txt"))
bcfg = dict(cal=W["cal"], tail=tail, strategies=strategies)
live_sts = [s for s in strategies if s.get("live")]
for date in [x for x in dates if x < launch][-BACKFILL_DAYS:]:
    day = make_day(date, D, T2, feats, blind, bcfg, blind_pb, "blind-" + TE0)
    msk = d == date
    Dd, Td, Pd = day_probs(date, D, T2, feats, blind, W["cal"])
    assert len(Td) == msk.sum() and (Td.stadium.values == T.stadium.values[msk]).all() and (Td.rno.values == T.rno.values[msk]).all()
    Pd = PB.calibrate(Pd, tail)
    Od = O[msk]
    by = {(int(t.stadium), int(t.rno)): k for k, t in enumerate(Td.itertuples())}
    for s in day["stadiums"]:
        for r in s["races"]:
            k = by[(s["code"], r["rno"])]
            if Od[k].max() > 0:   # 過去日は確定オッズと直前モデル（ウォークフォワード予測）で買い目を再現
                pl = PL[msk][k] if (PL is not None and tested[msk][k]) else Pd[k]
                for st in live_sts:
                    PB.set_live_picks(r, st, pl, Od[k], "確定")
                if PL is not None and tested[msk][k]:
                    PB.set_live_info(r, pl, Od[k])
    PB.grade(day, Dd, Td, strategies)
    PB.dump(day, os.path.join(PB.OUT, "pred", f"{date}.json"))
PB.dump(stats, os.path.join(PB.OUT, "stats.json"))
PB.write_index()
print("done", launch)
