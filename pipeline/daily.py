"""毎日の自動処理: データ取得 → 当日の予想を公開 → 前日までの結果で採点 → 成績更新。
usage: python daily.py [YYYY-MM-DD]   （省略時は日本時間の今日）
"""
import sys, os, json, datetime as dt
import numpy as np
import lightgbm as lgb
import download, parse, features, dataset, publish as PB, strategy as S, payout as PO

JST = dt.timezone(dt.timedelta(hours=9))
LOOKBACK = 6


def payout_boosters():
    out = {}
    for k in PO.KINDS:
        p = os.path.join(PB.MODELS, f"payout_{k}.txt")
        if os.path.exists(p):
            out[k] = lgb.Booster(model_file=p)
    return out


def make_day(date, D, T, feats, booster, cfg, pbs, tag):
    msk = (T.date.values == date)
    if not msk.any():
        return None
    Dd = D[np.repeat(msk, 6)]
    Td = T[msk].reset_index(drop=True)
    P = PB.predict(Dd, feats, booster, cfg["cal"])
    pr = S.all_probs(P)
    A, B = PO.race_arrays(Dd)
    odds = {k: PO.predict(b, k, pr, A, B) for k, b in pbs.items()}
    return PB.day_json(Dd, Td, P, cfg["strategies"], tag, odds=odds)


def main(today=None):
    today = dt.date.fromisoformat(today) if today else dt.datetime.now(JST).date()
    months = set()
    for i in range(LOOKBACK + 1):
        d = today - dt.timedelta(days=i)
        for kind in "BK":
            r = download.fetch(kind, d)
            print(kind, d, r)
            if r == "ok":
                months.add(f"{d:%Y-%m}")
    if months:
        parse.build(months)
    D, feats0 = features.build()
    T = dataset.race_table(D)
    booster, cfg = PB.load_model()
    feats = cfg["feats"]
    assert feats == feats0, "特徴量の定義がモデルと一致しません"
    pbs = payout_boosters()
    for i in range(LOOKBACK, -1, -1):
        date = str(today - dt.timedelta(days=i))
        path = os.path.join(PB.OUT, "pred", f"{date}.json")
        msk = T.date.values == date
        if not msk.any():
            continue
        if os.path.exists(path):
            day = json.load(open(path))
        elif i == 0 or not T.valid.values[msk].any():
            day = make_day(date, D, T, feats, booster, cfg, pbs, cfg["model_tag"])  # 結果が出る前の日だけ新規作成
        else:
            continue
        n = PB.grade(day, D[np.repeat(msk, 6)], T[msk].reset_index(drop=True), cfg["strategies"])
        print(date, "graded", n)
        PB.dump(day, path)
    stats = json.load(open(os.path.join(PB.OUT, "stats.json")))
    stats["live"] = PB.live_stats(cfg["strategies"], cfg["launch_date"])
    PB.dump(stats, os.path.join(PB.OUT, "stats.json"))
    PB.write_index()


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else None)
