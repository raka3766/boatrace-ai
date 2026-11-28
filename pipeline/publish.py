"""予想JSONの生成（買い目・理由コメント）、結果による採点、成績集計。"""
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
JST = dt.timezone(dt.timedelta(hours=9))
SEP = {"tri": "-", "ex": "-", "trio": "=", "qu": "=", "win": "-"}


def now_jst():
    return dt.datetime.now(JST)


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


def calibrate(P, tail):
    """確率の裾の補正（予測確率→実際の的中頻度の単調写像）。tail が無ければそのまま。"""
    if not tail:
        return P
    q = np.exp(np.interp(np.log(np.maximum(P, 1e-12)), np.log(tail[0]), np.log(tail[1])))
    return q / q.sum(1, keepdims=True)


# ---------------- 理由コメント ----------------

def race_comment(stadium, boats, win, sl_win1):
    """レース全体の見立て。boats: 6艇の dict（name, cls, nat, motor, lw, st, ser）"""
    order = np.argsort(-win)
    f, r = int(order[0]), int(order[1])
    b = boats[f]
    pm = float(win[f])
    why = []
    if b["lw"] >= (0.6 if f == 0 else 0.2 if f < 3 else 0.12):
        why.append(f"{f + 1}コース1着率{b['lw'] * 100:.0f}%")
    if b["nat"] >= max(x["nat"] for x in boats) - 1e-9 and b["nat"] > 0:
        why.append(f"全国勝率{b['nat']:.2f}はメンバー最上位")
    sts = [x["st"] for x in boats if x["st"]]
    if b["st"] and sts and b["st"] <= min(sts) + 1e-9:
        why.append(f"平均ST{b['st']:.2f}はメンバー最速")
    if b["motor"] >= 40:
        why.append(f"モーター2連率{b['motor']:.0f}%と好機")
    if b["ser"] and b["ser"] <= 2.5:
        why.append(f"今節平均{b['ser']:.1f}着と好調")
    if f == 0 and sl_win1 >= 0.58:
        why.append(f"{stadium}は1コース1着率{sl_win1 * 100:.0f}%のイン有利水面")
    s = f"{f + 1}号艇{b['name']}（{b['cls']}）が本命で1着確率{pm * 100:.0f}%。"
    if why:
        s += "・".join(why[:3]) + "が根拠。"
    s += f"相手筆頭は{r + 1}号艇{boats[r]['name']}（{float(win[r]) * 100:.0f}%）。"
    if f != 0:
        s += f"1号艇{boats[0]['name']}は{float(win[0]) * 100:.0f}%どまりでインに不安。"
    if pm >= 0.70:
        s += "堅い決着が濃厚。"
    elif pm >= 0.55:
        s += "本命サイド優勢。"
    elif pm >= 0.42:
        s += "本命やや優勢も紛れあり。"
    else:
        s += "混戦で波乱含み。"
    return s


def zone_text(st):
    """買い目の選び方を設定値から文章にする"""
    kind = "実オッズ" if st.get("live") else "推定"
    parts = []
    if "omin" in st and st.get("omax", 1e9) < 1e8:
        parts.append(f"{kind}{st['omin']:g}〜{st['omax']:g}倍")
    elif "omin" in st:
        parts.append(f"{kind}{st['omin']:g}倍以上")
    if st.get("pmin"):
        parts.append(f"AI確率{st['pmin'] * 100:g}%以上")
    if "ev" in st:
        parts.append(f"期待値{st['ev']:g}以上")
    return "・".join(parts)


def pick_comment(st, picks, odds_at=None):
    zone = zone_text(st)
    if not picks:
        return f"{zone}の本線がない、または{st['fill']}点そろわないため見送り。" if st.get("fill") else f"{zone}の買い目がなく見送り。"
    core = [x for x in picks if x.get("m", 1)] or picks
    t = core[0]
    kind = "実オッズ" if st.get("live") else "推定"
    s = f"本線は{zone}。{t['c']}はAI確率{t['p'] * 100:.1f}%・{kind}{t['o']:.1f}倍で期待値{t['p'] * t['o']:.2f}"
    if len(picks) > len(core):
        s += f"。押さえ{len(picks) - len(core)}点は同じ狙いの範囲から" + ("期待値" if st.get("by") == "ev" else "確率") + "の高い順"
    if st.get("live") and odds_at:
        s += "（確定オッズでの検証）" if odds_at == "確定" else f"（{odds_at}時点のオッズ。締切までに変動します）"
    return s + "。"


# ---------------- 予想JSON ----------------

FILL_KEYS = ("fill", "fev", "fpmin")


def core_of(st):
    """補完なしの設定（本線だけを判定するため）"""
    return {k: v for k, v in st.items() if k not in FILL_KEYS}


def _picks(pr, odds, st, mask_row, i, core_row=None):
    """買い目リスト。本線（基準を満たす買い目）を先に、押さえ（補完）を後に並べる。m=1 が本線。"""
    kind = st["kind"]
    idx = np.flatnonzero(mask_row)
    P, O = pr[kind][i], odds[kind][i]
    core = np.ones(len(idx), dtype=bool) if core_row is None else core_row[idx]
    key = (P[idx] * O[idx] if st.get("by") == "ev" else P[idx]) + 1e6 * core
    od = np.argsort(-key)
    return [dict(c=S.combo_str(kind, S.COMBOS[kind][j]), p=round(float(P[j]), 4), o=round(float(O[j]), 1), m=int(c))
            for j, c in zip(idx[od], core[od])]


def day_json(D, T, P, strategies, model_tag, odds):
    """1日分の予想JSON。D:(6R行) T:(R行) P:(R,120) odds:{券種:(R,n)} 推定オッズ"""
    pr = S.all_probs(P)
    met = S.race_metrics(pr)
    static = [st for st in strategies if not st.get("live")]
    masks = {st["id"]: S.tickets(pr, st, met, odds) for st in static}
    cores = {st["id"]: S.tickets(pr, core_of(st), met, odds) for st in static}
    win = pr["win"]
    top2 = np.zeros_like(win)
    top3 = np.zeros_like(win)
    for j, (a, b, c) in enumerate(M.PERMS):
        top2[:, a] += P[:, j]; top2[:, b] += P[:, j]
        for x in (a, b, c):
            top3[:, x] += P[:, j]
    g = lambda c: D[c].values.reshape(-1, 6)
    names, cls, nat, mot, lw, stt, ser, slw = g("name"), g("cls"), g("nat_win"), g("motor_2r"), g("rl_win"), g("r_st"), g("s_avg"), g("sl_win")
    f = lambda x, n=2: (round(float(x), n) if x == x else 0)
    stad = {}
    for i, t in enumerate(T.itertuples()):
        order = np.argsort(-P[i])[:10]
        boats = [dict(lane=k + 1, name=str(names[i, k]), cls=str(cls[i, k]), win=round(float(win[i, k]), 4),
                      top2=round(float(top2[i, k]), 4), top3=round(float(top3[i, k]), 4),
                      nat=f(nat[i, k]), motor=f(mot[i, k], 1), lw=f(lw[i, k], 3), st=f(stt[i, k]), ser=f(ser[i, k], 1))
                 for k in range(6)]
        race = dict(rno=int(t.rno), rname=t.rname, deadline=t.deadline, conf=conf_rank(win[i].max()),
                    fav=int(win[i].argmax()) + 1, boats=boats,
                    comment=race_comment(STADIUMS[int(t.stadium)], boats, win[i], float(slw[i, 0])),
                    top=[dict(c=S.combo_str("tri", S.TRI[j]), p=round(float(P[i, j]), 4), o=round(float(odds["tri"][i, j]), 1))
                         for j in order],
                    picks={}, why={})
        for st in strategies:
            sid = st["id"]
            race["picks"][sid] = [] if st.get("live") else _picks(pr, odds, st, masks[sid][i], i, cores[sid][i])
            race["why"][sid] = "発売開始後、実際のオッズを取得してから買い目を出します。" if st.get("live") else pick_comment(st, race["picks"][sid])
        s = stad.setdefault(int(t.stadium), dict(code=int(t.stadium), name=STADIUMS[int(t.stadium)], title=t.title,
                                                 day=t.day, races=[]))
        s["races"].append(race)
    return dict(date=str(T["date"].iloc[0]), model=model_tag, generated_at=now_jst().strftime("%Y-%m-%d %H:%M"),
                stadiums=[stad[k] for k in sorted(stad)])


def set_live_picks(race, st, p120, odds120, odds_at, blend=None):
    """実オッズで「オッズ狙い」の買い目を更新する。
    blend=(a,b) があれば、AI確率と市場オッズを統合した確率で期待値を計算する。"""
    P = np.asarray(p120, dtype=float)[None, :]
    O = np.asarray(odds120, dtype=float)[None, :]
    if blend:
        import market
        P = market.blend(P, O, blend[0], blend[1])
    pr = {"tri": P, "win": np.zeros((1, 6))}
    for j, c in enumerate(S.TRI):
        pr["win"][0, c[0]] += P[0, j]
    od = {"tri": O}
    met = S.race_metrics(pr)
    mask = S.tickets(pr, st, met, od)
    race["picks"][st["id"]] = _picks(pr, od, st, mask[0], 0, S.tickets(pr, core_of(st), met, od)[0])
    race["odds_at"] = odds_at
    race["why"][st["id"]] = pick_comment(st, race["picks"][st["id"]], odds_at)


# ---------------- 採点 ----------------

def apply_result(race, kinds, combos, places, refund_mask):
    """combos: {券種: ("1-2-3", 払戻)}。買い目は変更せず結果だけ書き込む。"""
    if "tri" not in combos:
        return False
    res = dict(tri=combos["tri"][0], tri_pay=int(combos["tri"][1]), hits={}, cost={})
    for sid, picks in race["picks"].items():
        kind = kinds.get(sid)
        if not kind or not picks:
            continue
        sep = SEP[kind]
        live = [p["c"] for p in picks if not any((1 << (int(x) - 1)) & int(refund_mask) for x in p["c"].split(sep))]
        res["cost"][sid] = len(live)
        if kind in combos:
            combo = combos[kind][0].replace("-", sep)
            if combo in live:
                res["hits"][sid] = dict(combo=combo, pay=int(combos[kind][1]))
    race["result"] = res
    for k, b in enumerate(race["boats"]):
        b["place"] = int(places[k])
    return True


def grade(day, D, T, strategies):
    """K ファイル（確定成績）で採点。戻り値: 採点できたレース数"""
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
            combos = {k: (str(getattr(t, k + "_combo")).strip(), getattr(t, k + "_pay")) for k in ("tri", "trio", "ex", "qu", "win")
                      if getattr(t, k + "_pay") == getattr(t, k + "_pay")}
            n += apply_result(r, kinds, combos, place[i], t.refund_mask)
    return n


def day_row(day, sids):
    """1日分の予想タイプ別集計 {sid: [races, bets, hits, ret]}。結果確定レースが無ければ None"""
    rows = {sid: [0, 0, 0, 0] for sid in sids}
    got = 0
    for s in day["stadiums"]:
        for r in s["races"]:
            res = r.get("result")
            if not res:
                continue
            got += 1
            for sid, c in res["cost"].items():
                if sid in rows and c:
                    q = rows[sid]
                    q[0] += 1; q[1] += c
                    if sid in res["hits"]:
                        q[2] += 1; q[3] += res["hits"][sid]["pay"]
    return rows if got else None


def upsert_daily(stats, date, row):
    """stats['daily'] の date 行を置き換え（無ければ追加）。"""
    dl = stats["daily"]
    if date in dl["dates"]:
        i = dl["dates"].index(date)
    else:
        dl["dates"].append(date)
        i = len(dl["dates"]) - 1
        for sid in dl["rows"]:
            for k in ("races", "bets", "hits", "ret"):
                dl["rows"][sid][k].append(0)
    for sid, (a, b, c, d) in row.items():
        q = dl["rows"].setdefault(sid, {k: [0] * len(dl["dates"]) for k in ("races", "bets", "hits", "ret")})
        q["races"][i], q["bets"][i], q["hits"][i], q["ret"][i] = a, b, c, d


def write_index():
    ds = sorted((os.path.basename(f)[:10] for f in glob.glob(os.path.join(OUT, "pred", "*.json"))), reverse=True)
    json.dump(dict(dates=ds, latest=ds[0] if ds else None, generated_at=now_jst().strftime("%m/%d %H:%M")),
              open(os.path.join(OUT, "index.json"), "w"), ensure_ascii=False)


def dump(obj, path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    json.dump(obj, open(path, "w"), ensure_ascii=False, separators=(",", ":"))
