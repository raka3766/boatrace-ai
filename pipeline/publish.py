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

def _boat_note(k, b, boats):
    """1艇ぶんの短評（強み・弱みを数字つきで）"""
    good, bad = [], []
    lw_ref = [0.55, 0.14, 0.12, 0.105, 0.06, 0.02][k]
    if b["lw"] >= lw_ref * 1.25 and b["lw"] >= 0.05:
        good.append(f"{k + 1}コース1着率{b['lw'] * 100:.0f}%（全国平均{lw_ref * 100:.0f}%）")
    elif b["lw"] and b["lw"] <= lw_ref * 0.7:
        bad.append(f"{k + 1}コース1着率{b['lw'] * 100:.0f}%と平均（{lw_ref * 100:.0f}%）以下")
    nats = sorted((x["nat"] for x in boats), reverse=True)
    if b["nat"] > 0 and b["nat"] >= nats[0] - 1e-9:
        good.append(f"全国勝率{b['nat']:.2f}はメンバー1位")
    elif b["nat"] > 0 and b["nat"] <= nats[-1] + 1e-9:
        bad.append(f"全国勝率{b['nat']:.2f}はメンバー最下位")
    sts = sorted(x["st"] for x in boats if x["st"])
    if b["st"] and sts:
        if b["st"] <= sts[0] + 1e-9:
            good.append(f"平均ST{b['st']:.2f}は最速")
        elif b["st"] >= sts[-1] - 1e-9 and len(sts) >= 4:
            bad.append(f"平均ST{b['st']:.2f}は最も遅い")
    if b["motor"] >= 40:
        good.append(f"モーター2連率{b['motor']:.0f}%と上位級")
    elif 0 < b["motor"] <= 26:
        bad.append(f"モーター2連率{b['motor']:.0f}%と低調")
    if b["ser"]:
        if b["ser"] <= 2.5:
            good.append(f"今節は平均{b['ser']:.1f}着と好調")
        elif b["ser"] >= 4.5:
            bad.append(f"今節は平均{b['ser']:.1f}着と不振")
    return good, bad


def race_comment(stadium, boats, win, sl_win1, top=None):
    """レースの見立て。戻り値: (一行要約, [(見出し, 本文), ...])"""
    order = [int(x) for x in np.argsort(-win)]
    f, r2, r3 = order[0], order[1], order[2]
    b = boats[f]
    pm = float(win[f])
    name = lambda k: f"{k + 1}号艇{boats[k]['name']}（{boats[k]['cls']}）"
    good, bad = _boat_note(f, b, boats)
    s1 = f"{name(f)}。1着確率{pm * 100:.0f}%、3着以内{b['top3'] * 100:.0f}%。"
    s1 += ("根拠は" + "、".join(good[:4]) + "。") if good else "突出した材料はないが、枠と総合力で最上位の評価。"
    if bad:
        s1 += "不安材料は" + "、".join(bad[:2]) + "。"
    parts = [("本命", s1)]
    s2 = ""
    for k in (r2, r3):
        g, w = _boat_note(k, boats[k], boats)
        s2 += f"{name(k)}は1着{float(win[k]) * 100:.0f}%・3着以内{boats[k]['top3'] * 100:.0f}%"
        s2 += ("。" + "、".join(g[:2]) if g else "") + ("。ただし" + "、".join(w[:1]) if w else "") + "。"
    parts.append(("相手", s2))
    if top:
        t3 = sum(t["p"] for t in top[:3])
        s3 = f"最も出やすい並びは{top[0]['c']}（{top[0]['p'] * 100:.1f}%）、次いで{top[1]['c']}（{top[1]['p'] * 100:.1f}%）、{top[2]['c']}（{top[2]['p'] * 100:.1f}%）。この3通りで計{t3 * 100:.0f}%。"
        heads = {}
        for t in top[:10]:
            heads[t["c"][0]] = heads.get(t["c"][0], 0) + 1
        if len(heads) == 1:
            s3 += f"上位10通りがすべて{top[0]['c'][0]}号艇の頭で、1着は固定して相手を選ぶレース。"
        else:
            s3 += "上位10通りの頭は" + "・".join(f"{h}号艇{n}通り" for h, n in sorted(heads.items(), key=lambda x: -x[1])) + "に分かれる。"
        parts.append(("展開", s3))
    warn = []
    if f != 0:
        g0, w0 = _boat_note(0, boats[0], boats)
        warn.append(f"1号艇{boats[0]['name']}の1着確率は{float(win[0]) * 100:.0f}%どまり" + ("（" + "、".join(w0[:2]) + "）" if w0 else "") + "で、インが信頼できない")
    for k in range(3, 6):
        if k != f and float(win[k]) >= 0.12:
            warn.append(f"外の{name(k)}に1着確率{float(win[k]) * 100:.0f}%があり、まくり・まくり差しに注意")
    if sl_win1 >= 0.6:
        warn.append(f"{stadium}は1コース1着率{sl_win1 * 100:.0f}%とインが強い水面")
    elif sl_win1 <= 0.48:
        warn.append(f"{stadium}は1コース1着率{sl_win1 * 100:.0f}%とインが弱く、外が届きやすい水面")
    if warn:
        parts.append(("注意点", "。".join(warn) + "。"))
    if pm >= 0.70:
        v, short = "堅い決着が濃厚。点数を絞って本命から。", "堅い"
    elif pm >= 0.55:
        v, short = "本命サイド優勢。相手を2〜3艇に広げたい。", "本命優勢"
    elif pm >= 0.42:
        v, short = "本命やや優勢だが紛れあり。高配当も視野に。", "やや混戦"
    else:
        v, short = "混戦で波乱含み。見送りか、手広く構えるレース。", "混戦"
    parts.append(("結論", v))
    summary = f"本命{f + 1}号艇{b['name']} {pm * 100:.0f}%・相手{r2 + 1}号艇・{short}"
    return summary, parts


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
        parts.append(f"期待値{st['ev']:.2f}以上")
    if st["cond"][1] > 0:
        parts.append(f"本命艇の1着確率{st['cond'][1] * 100:g}%以上のレース")
    return "・".join(parts)


def pick_comment(st, picks, odds_at=None, near=None):
    """買い目の理由。戻り値 dict(s=一行, d=詳しい説明)。near: 見送り時に最も基準に近かった買い目 (組, 確率, オッズ)"""
    zone = zone_text(st)
    kind = "実オッズ" if st.get("live") else "推定オッズ"
    aim = st.get("aim", "")
    need = st.get("fill") or st.get("min_pts") or 1
    if not picks:
        no_core = near is None or ("ev" in st and near[1] * near[2] < st["ev"])
        if st.get("fill") and not no_core:
            why = f"本線はあるが、押さえを含めて{need}点そろわない"
        elif need > 1 and not st.get("fill") and not no_core:
            why = f"基準を満たす買い目が{need}点そろわない"
        else:
            why = "基準を満たす買い目がない"
        s = f"見送り：{why}（基準：{zone}）"
        d = (aim + "。" if aim else "") + f"このタイプの基準は「{zone}」" + (f"で、1レース{need}点以上そろえて買う" if need > 1 else "") + "。"
        if near:
            d += f"このレースで最も基準に近い買い目は{near[0]}（AI確率{near[1] * 100:.1f}%・{kind}{near[2]:.1f}倍・期待値{near[1] * near[2]:.2f}）。{why}ため見送り。"
        else:
            d += "条件に合う買い目がなく見送り。"
        d += "無理に買うと長期の回収率が下がるため、買わないのもこのタイプの予想のうち。"
        return dict(s=s + "。", d=d)
    core = [x for x in picks if x.get("m", 1)] or picks
    sub = [x for x in picks if not x.get("m", 1)]
    one = lambda x: f"{x['c']}（確率{x['p'] * 100:.1f}%・{x['o']:.1f}倍・期待値{x['p'] * x['o']:.2f}）"
    tot = sum(x["p"] for x in picks)
    exp = sum(x["p"] * x["o"] for x in picks) / len(picks)
    lo, hi = min(x["o"] for x in picks), max(x["o"] for x in picks)
    t = core[0]
    s = f"本線{t['c']}は確率{t['p'] * 100:.1f}%・{t['o']:.1f}倍（期待値{t['p'] * t['o']:.2f}）。計{len(picks)}点で的中見込み{tot * 100:.0f}%。"
    d = (aim + "。" if aim else "") + f"本線の基準は「{zone}」。"
    d += "本線は" + "、".join(one(x) for x in core[:5]) + (f"、ほか{len(core) - 5}点" if len(core) > 5 else "") + "。"
    if sub:
        d += f"押さえは同じ狙いの範囲から" + ("期待値" if st.get("by") == "ev" else "確率") + "の高い順に" + "、".join(one(x) for x in sub) + "。"
    d += f"合計{len(picks)}点で、どれかが当たる確率は約{tot * 100:.0f}%。当たれば100円あたり{lo * 100:,.0f}〜{hi * 100:,.0f}円の払戻（{kind}）。"
    if st.get("live"):
        d += "確率は直前モデル（朝モデルの評価と実オッズを合わせたもの）の値。期待値が1.0未満でも、全体の中では回収率の高い側の買い目です（検証での回収率は8〜9割）。"
        if odds_at:
            d += "確定オッズで再現した買い目。" if odds_at == "確定" else f"オッズは{odds_at}時点のもので、締切までに下がることが多い点に注意。"
    else:
        d += f"均等に買った場合の期待回収率は約{exp * 100:.0f}%。オッズは過去の払戻から推定した値なので、購入前に実際のオッズを確認してください。"
    return dict(s=s, d=d)


def near_miss(pr, odds, st):
    """各レースで「基準に最も近い買い目」の index と期待値（見送り理由の説明用）"""
    kind = st["kind"]
    P, O = pr[kind], odds[kind]
    ok = (P >= st.get("pmin", 0)) & (P > 0)
    if "omin" in st:
        ok &= O >= st["omin"]
    if "omax" in st:
        ok &= O < st["omax"]
    ev = np.where(ok, P * O, -1.0)
    return ev.argmax(1), ev.max(1)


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
    # 直前モデルのタイプ（live）は、オッズが出るまで「朝モデルの設定(am)」で暫定の買い目を出す
    AM = {st["id"]: (st if not st.get("live") else (dict(st["am"], id=st["id"], kind=st["kind"], aim=st.get("aim", "")) if st.get("am") else None))
          for st in strategies}
    static = [x for x in AM.values() if x is not None]
    masks = {st["id"]: S.tickets(pr, st, met, odds) for st in static}
    cores = {st["id"]: S.tickets(pr, core_of(st), met, odds) for st in static}
    nears = {st["id"]: near_miss(pr, odds, st) for st in static}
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
        top = [dict(c=S.combo_str("tri", S.TRI[j]), p=round(float(P[i, j]), 4), o=round(float(odds["tri"][i, j]), 1)) for j in order]
        summary, comment = race_comment(STADIUMS[int(t.stadium)], boats, win[i], float(slw[i, 0]), top)
        race = dict(rno=int(t.rno), rname=t.rname, deadline=t.deadline, conf=conf_rank(win[i].max()),
                    fav=int(win[i].argmax()) + 1, boats=boats, summary=summary, comment=comment, top=top, picks={}, why={})
        for st in strategies:
            sid = st["id"]
            am = AM[sid]
            if am is None:
                race["picks"][sid] = []
                race["why"][sid] = dict(s="オッズ取得待ち。", d=(st.get("aim", "") + "。" if st.get("aim") else "") + "締切の約1時間前から実際のオッズを取得し（締切直前にも取り直します）、直前モデルで基準（" + zone_text(st) + "）に合う買い目を出します。")
                continue
            race["picks"][sid] = _picks(pr, odds, am, masks[sid][i], i, cores[sid][i])
            j = int(nears[sid][0][i])
            near = (S.combo_str(am["kind"], S.COMBOS[am["kind"]][j]), float(pr[am["kind"]][i, j]), float(odds[am["kind"]][i, j])) if nears[sid][1][i] > 0 else None
            race["why"][sid] = pick_comment(am, race["picks"][sid], near=near)
            if st.get("live"):
                race.setdefault("prov", []).append(sid)
                race["why"][sid]["s"] = "【暫定】" + race["why"][sid]["s"]
                race["why"][sid]["d"] += "これは朝モデルによる暫定の買い目です。締切の約1時間前と締切直前に実際のオッズを取得し、直前モデルで選び直します。"
        s = stad.setdefault(int(t.stadium), dict(code=int(t.stadium), name=STADIUMS[int(t.stadium)], title=t.title,
                                                 day=t.day, races=[]))
        s["races"].append(race)
    return dict(date=str(T["date"].iloc[0]), model=model_tag, generated_at=now_jst().strftime("%Y-%m-%d %H:%M"),
                stadiums=[stad[k] for k in sorted(stad)])


def set_live_picks(race, st, p120, odds120, odds_at, blend=None):
    """実オッズと直前モデルの確率 p120 で、直前タイプの買い目を更新する（暫定の買い目を置き換える）。"""
    P = np.asarray(p120, dtype=float)[None, :]
    O = np.asarray(odds120, dtype=float)[None, :]
    pr = {"tri": P, "win": np.zeros((1, 6))}
    for j, c in enumerate(S.TRI):
        pr["win"][0, c[0]] += P[0, j]
    od = {"tri": O}
    met = S.race_metrics(pr)
    mask = S.tickets(pr, st, met, od)
    race["picks"][st["id"]] = _picks(pr, od, st, mask[0], 0, S.tickets(pr, core_of(st), met, od)[0])
    race["odds_at"] = odds_at
    if st["id"] in race.get("prov", []):
        race["prov"].remove(st["id"])
    j, e = near_miss(pr, od, st)
    near = (S.combo_str("tri", S.TRI[int(j[0])]), float(P[0, int(j[0])]), float(O[0, int(j[0])])) if e[0] > 0 else None
    race["why"][st["id"]] = pick_comment(st, race["picks"][st["id"]], odds_at, near)


def set_live_info(race, p120, odds120):
    """直前モデルの各艇の確率と、オッズから逆算した市場の1着確率を出走表に書き込む"""
    import livemodel, market
    P = np.asarray(p120, dtype=float)[None, :]
    w, _, t3 = livemodel.boat_probs(P)
    mw = livemodel.boat_probs(market.implied(np.asarray(odds120, dtype=float)[None, :]))[0]
    for k, b in enumerate(race["boats"]):
        b["win_l"], b["top3_l"], b["mkt"] = round(float(w[0, k]), 4), round(float(t3[0, k]), 4), round(float(mw[0, k]), 4)
    order = np.argsort(-P[0])[:10]
    race["top_l"] = [dict(c=S.combo_str("tri", S.TRI[j]), p=round(float(P[0, j]), 4), o=round(float(odds120[j]), 1)) for j in order]
    race["live"] = True


def load_live(cfg):
    """直前モデル（組み合わせ単位の補正モデル）。無ければ None"""
    path = os.path.join(MODELS, "live.txt")
    if not os.path.exists(path) or "live_ab" not in cfg:
        return None
    return lgb.Booster(model_file=path), tuple(cfg["live_ab"])


def live_probs(lv, p0_120, odds120, stadium, rno):
    import livemodel
    return livemodel.predict(lv[0], np.asarray(p0_120, dtype=float)[None, :], np.asarray(odds120, dtype=float)[None, :], [stadium], [rno], lv[1])[0]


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
