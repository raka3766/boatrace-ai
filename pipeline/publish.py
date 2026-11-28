"""予想JSONの生成と、結果による自動採点・成績集計。"""
import os, json, glob, datetime as dt
import numpy as np
import lightgbm as lgb
import model as M
import strategy as S
from parse import STADIUMS

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
OUT = os.path.join(ROOT, "docs", "data")
MODELS = os.path.join(ROOT, "models")
CONF = [("S", 0.70), ("A", 0.55), ("B", 0.42), ("C", 0.0)]


def conf_rank(p):
    for r, th in CONF:
        if p >= th:
            return r


def load_model(name="model"):
    booster = lgb.Booster(model_file=os.path.join(MODELS, f"{name}.txt"))
    cfg = json.load(open(os.path.join(MODELS, "config.json")))
    return booster, cfg


def predict(D, feats, booster, cal):
    X = D[feats].values.astype(np.float32)
    s = booster.predict(X).reshape(-1, 6)
    return M.trifecta_probs(s, cal)


def day_json(D, T, P, strategies, model_tag, odds=None):
    """1日分の予想JSON。D:(6R行) T:(R行) P:(R,120)"""
    pr = S.all_probs(P)
    met = S.race_metrics(pr)
    masks = {st["id"]: S.tickets(pr, st, met, odds) for st in strategies}
    win = pr["win"]
    top2 = np.zeros_like(win)
    top3 = np.zeros_like(win)
    for j, (a, b, c) in enumerate(M.PERMS):
        top2[:, a] += P[:, j]; top2[:, b] += P[:, j]
        for x in (a, b, c):
            top3[:, x] += P[:, j]
    names = D["name"].values.reshape(-1, 6)
    cls = D["cls"].values.reshape(-1, 6)
    nat = D["nat_win"].values.reshape(-1, 6)
    mot = D["motor_2r"].values.reshape(-1, 6)
    stad = {}
    for i, t in enumerate(T.itertuples()):
        order = np.argsort(-P[i])[:10]
        race = dict(rno=int(t.rno), rname=t.rname, deadline=t.deadline, conf=conf_rank(win[i].max()),
                    fav=int(win[i].argmax()) + 1,
                    boats=[dict(lane=k + 1, name=str(names[i, k]), cls=str(cls[i, k]), win=round(float(win[i, k]), 4),
                                top2=round(float(top2[i, k]), 4), top3=round(float(top3[i, k]), 4),
                                nat=float(nat[i, k]), motor=float(mot[i, k])) for k in range(6)],
                    top=[dict(c=S.combo_str("tri", S.TRI[j]), p=round(float(P[i, j]), 4),
                             **({"o": round(float(odds["tri"][i, j]), 1)} if odds and "tri" in odds else {})) for j in order],
                    picks={})
        for st in strategies:
            kind = st["kind"]
            idx = np.flatnonzero(masks[st["id"]][i])
            idx = idx[np.argsort(-pr[kind][i, idx])]
            race["picks"][st["id"]] = [S.combo_str(kind, S.COMBOS[kind][j]) for j in idx]
        s = stad.setdefault(int(t.stadium), dict(code=int(t.stadium), name=STADIUMS[int(t.stadium)], title=t.title,
                                                 day=t.day, races=[]))
        s["races"].append(race)
    return dict(date=str(T["date"].iloc[0]), model=model_tag,
                generated_at=dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).strftime("%Y-%m-%d %H:%M"),
                stadiums=[stad[k] for k in sorted(stad)])


def grade(day, D, T, strategies):
    """確定した結果を予想JSONに書き込む（買い目は変更しない）。戻り値: 採点できたレース数"""
    by = {(int(t.stadium), int(t.rno)): (i, t) for i, t in enumerate(T.itertuples())}
    place = D["place"].fillna(0).values.reshape(-1, 6)
    kinds = {st["id"]: st["kind"] for st in strategies}
    n = 0
    for s in day["stadiums"]:
        for r in s["races"]:
            if "result" in r or (s["code"], r["rno"]) not in by:
                continue
            i, t = by[(s["code"], r["rno"])]
            if not t.valid:
                continue
            res = dict(tri=t.tri_combo.strip(), tri_pay=int(t.tri_pay), hits={}, cost={})
            for sid, picks in r["picks"].items():
                kind = kinds.get(sid)
                if not kind or not picks:
                    continue
                sep = "-" if kind in ("tri", "ex") else "="
                live = [c for c in picks if not any((1 << (int(x) - 1)) & int(t.refund_mask) for x in c.split(sep))]
                res["cost"][sid] = len(live)
                combo = str(getattr(t, kind + "_combo")).strip().replace("-", sep)
                pay = getattr(t, kind + "_pay")
                if combo in live and pay == pay:
                    res["hits"][sid] = dict(combo=combo, pay=int(pay))
            r["result"] = res
            for k, b in enumerate(r["boats"]):
                b["place"] = int(place[i, k])
            n += 1
    return n


def live_stats(strategies, since):
    """公開後（since 以降）の予想JSONから実績を集計"""
    rows = {st["id"]: dict(races=0, bets=0, cost=0.0, ret=0.0, hits=0) for st in strategies}
    days, n_races, dates = 0, 0, []
    for f in sorted(glob.glob(os.path.join(OUT, "pred", "*.json"))):
        d = os.path.basename(f)[:10]
        if d < since:
            continue
        day = json.load(open(f))
        got = 0
        for s in day["stadiums"]:
            for r in s["races"]:
                res = r.get("result")
                if not res:
                    continue
                got += 1
                for sid, c in res["cost"].items():
                    if sid not in rows or c == 0:
                        continue
                    q = rows[sid]
                    q["races"] += 1; q["bets"] += c; q["cost"] += c * 100
                    if sid in res["hits"]:
                        q["hits"] += 1; q["ret"] += res["hits"][sid]["pay"]
        if got:
            days += 1; n_races += got; dates.append(d)
    for q in rows.values():
        q["roi"] = q["ret"] / q["cost"] if q["cost"] else 0
        q["hit_rate"] = q["hits"] / q["races"] if q["races"] else 0
        q["avg_pay"] = q["ret"] / q["hits"] if q["hits"] else 0
    return dict(days=days, n_races=n_races, rows=rows, **({"from": dates[0], "to": dates[-1]} if dates else {}))


def write_index():
    ds = sorted((os.path.basename(f)[:10] for f in glob.glob(os.path.join(OUT, "pred", "*.json"))), reverse=True)
    json.dump(dict(dates=ds, latest=ds[0] if ds else None,
                   generated_at=dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).strftime("%m/%d %H:%M")),
              open(os.path.join(OUT, "index.json"), "w"), ensure_ascii=False)


def dump(obj, path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    json.dump(obj, open(path, "w"), ensure_ascii=False, separators=(",", ":"))
