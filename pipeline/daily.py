"""1時間ごとの自動処理。
  1. 番組表・確定成績を取得し、当日の予想を公開（公開済みの買い目は書き換えない）
  2. 発売中レースの実オッズを取得して「オッズ狙い」の買い目を更新（締切後は固定）
  3. 終了したレースの結果を取得して採点、成績を更新
usage: python daily.py [YYYY-MM-DD]   （省略時は日本時間の今日）
"""
import sys, os, json, datetime as dt
import numpy as np
import lightgbm as lgb
import download, parse, features, dataset, live, publish as PB, strategy as S, payout as PO

LOOKBACK = 6
ODDS_WINDOW_MIN = 65    # 締切までこの分数以内のレースのオッズを取得（まだ取得していないレースは早めに1回）
ODDS_FINAL_MIN = 16     # 締切までこの分数以内なら、取得済みでも締切直前のオッズで取り直す（15分ごとの実行の最後の回）
RESULT_DELAY_MIN = 12   # 締切からこの分数たったら結果を取りに行く


def payout_boosters():
    return {k: lgb.Booster(model_file=os.path.join(PB.MODELS, f"payout_{k}.txt")) for k in PO.KINDS
            if os.path.exists(os.path.join(PB.MODELS, f"payout_{k}.txt"))}


def day_probs(date, D, T, feats, booster, cal):
    msk = T.date.values == date
    Dd, Td = D[np.repeat(msk, 6)], T[msk].reset_index(drop=True)
    return Dd, Td, PB.predict(Dd, feats, booster, cal)


def est_odds(Dd, P_raw, pbs):
    """推定オッズ。配当推定モデルは補正前の確率で学習しているので、補正前を渡す。"""
    pr = S.all_probs(P_raw)
    A, B = PO.race_arrays(Dd)
    return {k: PO.predict(b, k, pr, A, B) for k, b in pbs.items()}


def make_day(date, D, T, feats, booster, cfg, pbs, tag):
    if not (T.date.values == date).any():
        return None
    Dd, Td, P = day_probs(date, D, T, feats, booster, cfg["cal"])
    return PB.day_json(Dd, Td, PB.calibrate(P, cfg.get("tail")), cfg["strategies"], tag, est_odds(Dd, P, pbs))


def minutes_to(deadline, now):
    h, m = map(int, deadline.split(":"))
    return (h * 60 + m) - (now.hour * 60 + now.minute)


def archive_odds(date, now, snaps):
    """取得したオッズを保存しておく（締切何分前のオッズかと、その時点の朝モデルの確率も記録）。将来の検証・調整用。"""
    if not snaps:
        return
    path = os.path.join(PB.ROOT, "data", "odds_live", f"{date}.npz")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    old = {}
    if os.path.exists(path):
        z = np.load(path)
        p0s = z["p0"] if "p0" in z.files else np.full(z["odds"].shape, np.nan, dtype=np.float32)
        old = {int(k): (o, int(m), p) for k, o, m, p in zip(z["keys"], z["odds"], z["mins"], p0s)}
    for (jcd, rno), (o, mins, p0) in snaps.items():
        o = np.asarray(o, dtype=np.float32)
        p0 = np.full(o.shape, np.nan, dtype=np.float32) if p0 is None else np.asarray(p0, dtype=np.float32)
        old[jcd * 100 + rno] = (o, mins, p0)   # レースごとに最新（締切に最も近い）を残す
    ks = sorted(old)
    np.savez_compressed(path, keys=np.array(ks, dtype=np.int32), odds=np.stack([old[k][0] for k in ks]),
                        mins=np.array([old[k][1] for k in ks], dtype=np.int16), p0=np.stack([old[k][2] for k in ks]))


def live_update(day, date, now, P_by, cfg, lv=None):
    """当日ぶんの実オッズ反映と結果採点。now: JST の現在時刻"""
    kinds = {st["id"]: st["kind"] for st in cfg["strategies"]}
    lives = [st for st in cfg["strategies"] if st.get("live")]
    want_odds, want_res, dl = [], [], {}
    for s in day["stadiums"]:
        for r in s["races"]:
            if "result" in r:
                continue
            left = minutes_to(r["deadline"], now)
            dl[(s["code"], r["rno"])] = r["deadline"]
            if 0 < left <= ODDS_WINDOW_MIN and lives and ("odds_at" not in r or left <= ODDS_FINAL_MIN):
                want_odds.append((date, s["code"], r["rno"]))
            elif left <= -RESULT_DELAY_MIN:
                want_res.append((date, s["code"], r["rno"]))
    odds = live.fetch_many(live.fetch_odds3t, want_odds) if want_odds else {}
    archive_odds(date, now, {k: (v[0], minutes_to(dl[k], now), P_by.get(k)) for k, v in odds.items() if v})
    res = live.fetch_many(live.fetch_result, want_res) if want_res else {}
    n_o = n_r = 0
    for s in day["stadiums"]:
        for r in s["races"]:
            key = (s["code"], r["rno"])
            if odds.get(key) and key in P_by:
                pl = PB.live_probs(lv, P_by[key], odds[key][0], s["code"], r["rno"]) if lv else P_by[key]
                for st in lives:
                    PB.set_live_picks(r, st, pl, odds[key][0], odds[key][1])
                if lv:
                    PB.set_live_info(r, pl, odds[key][0])
                n_o += 1
            if res.get(key):
                x = res[key]
                n_r += PB.apply_result(r, kinds, x["combos"], x["places"], x["refund_mask"])
    print(f"live: odds {n_o}/{len(want_odds)} results {n_r}/{len(want_res)}")


def main(today=None):
    now = PB.now_jst()
    is_now = today is None
    today = dt.date.fromisoformat(today) if today else now.date()
    days = [today - dt.timedelta(days=i) for i in range(LOOKBACK + 1)]
    yms = {f"{d:%Y-%m}" for d in days}
    have = {"B": parse.have_dates("entries", yms), "K": parse.have_dates("results", yms)}
    got = []
    for d in days:
        for kind in "BK":
            if str(d) in have[kind] or (kind == "K" and d >= now.date()):
                continue  # 取り込み済みの日は再取得しない。当日の確定成績は途中経過の恐れがあるので翌日に取る
            if download.fetch(kind, d, force=True) == "ok":
                print("new", kind, d)
                got.append(os.path.join(download.RAW, f"{kind}{d:%y%m%d}.TXT"))
    if got:
        parse.update(got)
    D, feats0 = features.build()
    T = dataset.race_table(D)
    booster, cfg = PB.load_model()
    feats = cfg["feats"]
    assert feats == feats0, "特徴量の定義がモデルと一致しません"
    pbs = payout_boosters()
    stats = json.load(open(os.path.join(PB.OUT, "stats.json")))
    sids = [st["id"] for st in cfg["strategies"]]
    changed = False
    for i in range(LOOKBACK, -1, -1):
        date = str(today - dt.timedelta(days=i))
        path = os.path.join(PB.OUT, "pred", f"{date}.json")
        msk = T.date.values == date
        if not msk.any():
            continue
        before = None
        if os.path.exists(path):
            day = json.load(open(path))
            before = json.dumps(day, sort_keys=True)
        elif i == 0 or not T.valid.values[msk].any():
            day = make_day(date, D, T, feats, booster, cfg, pbs, cfg["model_tag"])  # 結果が出る前の日だけ新規作成
            day["pv"] = cfg.get("pv")
        else:
            continue
        if i == 0 and is_now and before is not None and day.get("pv") != cfg.get("pv"):
            # 買い目の設定が変わったとき、まだ締切前のレースだけ新しい設定の買い目に差し替える（締切後は変えない）
            fresh = make_day(date, D, T, feats, booster, cfg, pbs, cfg["model_tag"])
            fr = {(s["code"], r["rno"]): r for s in fresh["stadiums"] for r in s["races"]}
            for s in day["stadiums"]:
                for r in s["races"]:
                    f = fr.get((s["code"], r["rno"]))
                    if f and "result" not in r and minutes_to(r["deadline"], now) > 0:
                        r["picks"], r["why"] = f["picks"], f["why"]
                        r.pop("odds_at", None); r.pop("live", None)
                        if "prov" in f:
                            r["prov"] = f["prov"]
                        else:
                            r.pop("prov", None)
            day["pv"] = cfg.get("pv")
        if i == 0 and is_now:
            Dd, Td, P = day_probs(date, D, T, feats, booster, cfg["cal"])
            P = PB.calibrate(P, cfg.get("tail"))
            P_by = {(int(t.stadium), int(t.rno)): P[k] for k, t in enumerate(Td.itertuples())}
            try:
                live_update(day, date, now, P_by, cfg, PB.load_live(cfg))
            except Exception as e:  # サイト側の不調で全体を止めない
                print("live update failed:", e)
        n = PB.grade(day, D[np.repeat(msk, 6)], T[msk].reset_index(drop=True), cfg["strategies"])
        if n:
            print(date, "graded", n)
        if json.dumps(day, sort_keys=True) != before:  # 変化があったときだけ書き出す（無駄なコミットを避ける）
            day["generated_at"] = PB.now_jst().strftime("%Y-%m-%d %H:%M")
            PB.dump(day, path)
            changed = True
        row = PB.day_row(day, sids)
        if row and date >= cfg["launch_date"]:
            PB.upsert_daily(stats, date, row)
    stats["launch_date"] = cfg["launch_date"]
    if changed:
        PB.dump(stats, os.path.join(PB.OUT, "stats.json"))
        PB.write_index()
    print("changed" if changed else "no change")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else None)
