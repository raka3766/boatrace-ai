"""特徴量生成。

番組表（朝の時点で公開される情報）と、「その日より前」の競走成績だけから特徴量を作る。
当日の結果・展示タイム・オッズは一切使わない（リーク防止）。
"""
import numpy as np
import pandas as pd
from parse import load

# 枠番ごとの全国平均（事前分布として縮約に使用）
LANE_WIN = [0.555, 0.140, 0.120, 0.105, 0.060, 0.020]
LANE_TOP2 = [0.730, 0.400, 0.345, 0.290, 0.170, 0.075]
LANE_TOP3 = [0.820, 0.590, 0.540, 0.480, 0.360, 0.210]
LANE_PLACE = [1.9, 3.1, 3.3, 3.6, 4.2, 4.9]

G_SLOW, G_FAST, G_LANE, G_STAD, G_MOTOR, G_SL = 0.985, 0.90, 0.97, 0.95, 0.93, 0.999
CLS = {"A1": 4, "A2": 3, "B1": 2, "B2": 1}

HIST = ["r_w", "r_place", "r_win", "r_top2", "r_top3", "r_st", "r_st_sd", "r_f", "r_place_fast", "r_shift",
        "r_rest", "rl_w", "rl_place", "rl_win", "rl_top2", "rl_top3", "rl_st", "rs_w", "rs_place",
        "m_w", "m_place", "m_top2", "m_ex", "sl_win", "sl_top2", "sl_top3",
        "rl_in1", "r_makuri", "r_ex",
        # ここから下は「実際の進入コース」で引く直前情報用（朝の予想には使わない）
        "rc_w", "rc_place", "rc_win", "rc_top2", "rc_top3", "rc_st"]


def rtype(name: str) -> int:
    if "優勝戦" in name and "準" not in name:
        return 5
    if "準優" in name:
        return 4
    if any(k in name for k in ("ドリーム", "選抜", "特選", "特賞")):
        return 3
    if "予選" in name:
        return 2
    if "一般" in name:
        return 1
    return 0


def merged():
    E, R = load("entries"), load("results")
    R = R.drop(columns=["reg"])
    R["ex_rel"] = R["exhibit"] - R.groupby(["date", "stadium", "rno"])["exhibit"].transform("mean")
    D = E.merge(R, on=["date", "stadium", "rno", "lane"], how="left")
    Q = load("races")[["date", "stadium", "rno", "wind", "wave", "weather", "kimarite"]]
    D = D.merge(Q, on=["date", "stadium", "rno"], how="left")
    n = D.groupby(["date", "stadium", "rno"])["lane"].transform("size")
    D = D[n == 6].sort_values(["date", "stadium", "rno", "lane"]).reset_index(drop=True)
    D["has_result"] = D["place"].notna()
    D["status"] = D["status"].fillna("")
    D["race_id"] = np.arange(len(D)) // 6
    return D


def history_features(D: pd.DataFrame) -> np.ndarray:
    """時系列順に状態を更新しながら、各出走の「過去だけ」から作った特徴量を返す。"""
    n = len(D)
    out = np.full((n, len(HIST)), np.nan, dtype=np.float32)
    racer, rlane, rstad, motor, sl, rcourse = {}, {}, {}, {}, {}, {}
    in1won = np.repeat((D["place"].values.reshape(-1, 6)[:, 0] == 1).astype(float), 6)
    kim = D["kimarite"].fillna("").astype(str).values
    mak = np.array([k.startswith("まくり") for k in kim])
    dates = pd.to_datetime(D["date"]).values.astype("datetime64[D]").astype(np.int64)
    reg, lane, stad = D["reg"].values, D["lane"].values, D["stadium"].values
    mno, m2r = D["motor_no"].values, D["motor_2r"].values
    place, status = D["place"].values, D["status"].values
    st, course, exrel = D["st"].values, D["course"].values, D["ex_rel"].values
    has = D["has_result"].values
    bounds = np.flatnonzero(np.diff(dates)) + 1
    starts = np.concatenate([[0], bounds])
    ends = np.concatenate([bounds, [n]])
    for s, e in zip(starts, ends):
        d = dates[s]
        # ---- 特徴量（この日の結果を見る前に計算） ----
        for i in range(s, e):
            L = lane[i] - 1
            o = out[i]
            r = racer.get(reg[i])
            if r:
                w = r[0]
                o[0] = w
                o[1] = (r[1] + 3 * 3.5) / (w + 3)
                o[2] = (r[2] + 3 * 0.167) / (w + 3)
                o[3] = (r[3] + 3 * 0.333) / (w + 3)
                o[4] = (r[4] + 3 * 0.5) / (w + 3)
                if r[5] > 0.5:
                    mu = r[6] / r[5]
                    o[5] = mu
                    o[6] = max(r[7] / r[5] - mu * mu, 0) ** 0.5
                o[7] = r[8] / (w + 3)
                o[8] = (r[10] + 3.5) / (r[9] + 1)
                if r[11] > 0.5:
                    o[9] = r[12] / r[11]
                o[10] = min(d - r[13], 200)
            else:
                o[0] = 0
            q = rlane.get((reg[i], L))
            w, a = (q[0], q) if q else (0.0, [0.0] * 7)
            k = 4
            o[11] = w
            o[12] = (a[1] + k * LANE_PLACE[L]) / (w + k)
            o[13] = (a[2] + k * LANE_WIN[L]) / (w + k)
            o[14] = (a[3] + k * LANE_TOP2[L]) / (w + k)
            o[15] = (a[4] + k * LANE_TOP3[L]) / (w + k)
            if q and q[5] > 0.5:
                o[16] = q[6] / q[5]
            if L > 0:  # この選手が外にいるとき1号艇がどれだけ逃げるか（逃がし率）
                o[26] = ((q[8] if q else 0.0) + k * LANE_WIN[0]) / ((q[7] if q else 0.0) + k)
            if r:
                o[27] = r[14] / (r[0] + 3)
                if r[15] > 0.5:
                    o[28] = r[16] / r[15]
            c = course[i]
            if c == c:
                C = int(c) - 1
                q = rcourse.get((reg[i], C))
                w, a = (q[0], q) if q else (0.0, [0.0] * 7)
                o[29] = w
                o[30] = (a[1] + k * LANE_PLACE[C]) / (w + k)
                o[31] = (a[2] + k * LANE_WIN[C]) / (w + k)
                o[32] = (a[3] + k * LANE_TOP2[C]) / (w + k)
                o[33] = (a[4] + k * LANE_TOP3[C]) / (w + k)
                if q and q[5] > 0.5:
                    o[34] = q[6] / q[5]
            q = rstad.get((reg[i], stad[i]))
            if q:
                o[17] = q[0]
                o[18] = (q[1] + 2 * 3.5) / (q[0] + 2)
            else:
                o[17] = 0
            key = (stad[i], mno[i])
            q = motor.get(key)
            if q and (m2r[i] == 0 or d - q[5] > 75):  # モーター入替
                del motor[key]
                q = None
            if q:
                o[19] = q[0]
                o[20] = (q[1] + 2 * 3.5) / (q[0] + 2)
                o[21] = (q[2] + 2 * 0.333) / (q[0] + 2)
                if q[3] > 0.5:
                    o[22] = q[4] / q[3]
            else:
                o[19] = 0
            q = sl.get((stad[i], L))
            if q:
                k = 50
                o[23] = (q[1] + k * LANE_WIN[L]) / (q[0] + k)
                o[24] = (q[2] + k * LANE_TOP2[L]) / (q[0] + k)
                o[25] = (q[3] + k * LANE_TOP3[L]) / (q[0] + k)
            else:
                o[23], o[24], o[25] = LANE_WIN[L], LANE_TOP2[L], LANE_TOP3[L]
        # ---- 状態更新（この日の結果を反映） ----
        for i in range(s, e):
            if not has[i] or status[i].startswith("K"):
                continue
            L = lane[i] - 1
            p = place[i] if place[i] > 0 else 6.0
            w1, w2, w3 = float(p == 1), float(p <= 2), float(p <= 3)
            isF = float(status[i] in ("F", "L0", "L1"))
            sti = st[i]
            okst = sti == sti and sti >= 0
            r = racer.get(reg[i])
            if r is None:
                r = racer[reg[i]] = [0.0] * 17
            r[0] = r[0] * G_SLOW + 1
            r[1] = r[1] * G_SLOW + p
            r[2] = r[2] * G_SLOW + w1
            r[3] = r[3] * G_SLOW + w2
            r[4] = r[4] * G_SLOW + w3
            if okst:
                r[5] = r[5] * G_SLOW + 1
                r[6] = r[6] * G_SLOW + sti
                r[7] = r[7] * G_SLOW + sti * sti
            r[8] = r[8] * G_SLOW + isF
            r[9] = r[9] * G_FAST + 1
            r[10] = r[10] * G_FAST + p
            if course[i] == course[i]:
                r[11] = r[11] * G_SLOW + 1
                r[12] = r[12] * G_SLOW + (course[i] - lane[i])
            r[13] = d
            r[14] = r[14] * G_SLOW + (1.0 if (p == 1 and mak[i]) else 0.0)
            if exrel[i] == exrel[i]:
                r[15] = r[15] * G_SLOW + 1
                r[16] = r[16] * G_SLOW + exrel[i]
            if course[i] == course[i]:
                C = int(course[i]) - 1
                q = rcourse.get((reg[i], C))
                if q is None:
                    q = rcourse[(reg[i], C)] = [0.0] * 7
                q[0] = q[0] * G_LANE + 1
                q[1] = q[1] * G_LANE + p
                q[2] = q[2] * G_LANE + w1
                q[3] = q[3] * G_LANE + w2
                q[4] = q[4] * G_LANE + w3
                if okst:
                    q[5] = q[5] * G_LANE + 1
                    q[6] = q[6] * G_LANE + sti
            q = rlane.get((reg[i], L))
            if q is None:
                q = rlane[(reg[i], L)] = [0.0] * 9
            q[0] = q[0] * G_LANE + 1
            q[1] = q[1] * G_LANE + p
            q[2] = q[2] * G_LANE + w1
            q[3] = q[3] * G_LANE + w2
            q[4] = q[4] * G_LANE + w3
            if okst:
                q[5] = q[5] * G_LANE + 1
                q[6] = q[6] * G_LANE + sti
            if L > 0:
                q[7] = q[7] * G_LANE + 1
                q[8] = q[8] * G_LANE + in1won[i]
            q = rstad.get((reg[i], stad[i]))
            if q is None:
                q = rstad[(reg[i], stad[i])] = [0.0, 0.0]
            q[0] = q[0] * G_STAD + 1
            q[1] = q[1] * G_STAD + p
            q = motor.get((stad[i], mno[i]))
            if q is None:
                q = motor[(stad[i], mno[i])] = [0.0] * 6
            q[0] = q[0] * G_MOTOR + 1
            q[1] = q[1] * G_MOTOR + p
            q[2] = q[2] * G_MOTOR + w2
            if exrel[i] == exrel[i]:
                q[3] = q[3] * G_MOTOR + 1
                q[4] = q[4] * G_MOTOR + exrel[i]
            q[5] = d
            q = sl.get((stad[i], L))
            if q is None:
                q = sl[(stad[i], L)] = [0.0] * 4
            q[0] = q[0] * G_SL + 1
            q[1] = q[1] * G_SL + w1
            q[2] = q[2] * G_SL + w2
            q[3] = q[3] * G_SL + w3
    return out


REL = ["nat_win", "nat_2r", "loc_win", "motor_2r", "cls_n", "r_place", "r_place_fast", "r_st", "rl_top2",
       "rl_win", "m_place", "s_avg", "weight", "rl_st", "m_ex", "r_ex"]
N_LIVE_HIST = 6
EXTRA = {"race_nat", "n_a1", "rl_in1", "r_makuri", "r_ex", "rl_st_d", "rl_st_rk", "m_ex_d", "m_ex_rk", "r_ex_d", "r_ex_rk",
         "in_rl_st", "inn_rl_st", "out_rl_st"}
LIVE_REL = ["ex_time", "rc_top2", "rc_win", "rc_st"]


def build(D=None):
    """戻り値: (DataFrame, 特徴量名リスト)"""
    if D is None:
        D = merged()
    H = history_features(D)
    for j, c in enumerate(HIST):
        D[c] = H[:, j]
    D["cls_n"] = D["cls"].map(CLS).fillna(2).astype(np.float32)
    ser = D["series"].fillna("").astype(str)
    digs = ser.str.replace(r"[^1-6]", "", regex=True)
    D["s_n"] = digs.str.len().astype(np.float32)
    D["s_avg"] = digs.map(lambda x: sum(map(int, x)) / len(x) if x else np.nan).astype(np.float32)
    D["s_last"] = digs.map(lambda x: int(x[-1]) if x else np.nan).astype(np.float32)
    D["s_bad"] = (ser.str.len() - digs.str.len()).astype(np.float32)
    D["rtype"] = D["rname"].fillna("").map(rtype).astype(np.float32)
    dn = D["day"].fillna("").str.extract(r"(\d+)")[0].astype(float)
    D["day_n"] = dn.fillna(1).astype(np.float32)
    D["month"] = pd.to_datetime(D["date"]).dt.month.astype(np.float32)
    D["hour"] = D["deadline"].astype(str).str.extract(r"^(\d+)")[0].astype(float).astype(np.float32)
    D["loc_gap"] = (D["loc_win"] - D["nat_win"]).where(D["loc_win"] > 0)
    D["exp_course"] = D["lane"] + D["r_shift"].fillna(0)
    g = D.groupby("race_id", sort=False)
    D["race_nat"] = g["nat_win"].transform("mean")
    D["n_a1"] = (D["cls_n"] == 4).groupby(D["race_id"], sort=False).transform("sum").astype(np.float32)
    feats = ["lane", "stadium", "rno", "fixed", "rtype", "day_n", "month", "hour", "age", "weight", "cls_n",
             "nat_win", "nat_2r", "loc_win", "loc_2r", "loc_gap", "motor_2r", "boat_2r",
             "s_n", "s_avg", "s_last", "s_bad", "exp_course", "race_nat", "n_a1"] + HIST[:-N_LIVE_HIST]
    for c in REL:
        mu = g[c].transform("mean")
        D[c + "_d"] = D[c] - mu
        D[c + "_rk"] = g[c].rank(ascending=False, method="average")
        feats += [c + "_d", c + "_rk"]
    # 1号艇（イン）の強さ、内隣・外隣の艇との比較
    for c in ["nat_win", "cls_n", "rl_win", "r_st", "r_place", "rl_st"]:
        v = D[c].values.reshape(-1, 6)
        D["in_" + c] = np.repeat(v[:, 0], 6)
        inner = np.concatenate([np.full((len(v), 1), np.nan), v[:, :-1]], axis=1).reshape(-1)
        outer = np.concatenate([v[:, 1:], np.full((len(v), 1), np.nan)], axis=1).reshape(-1)
        D["inn_" + c] = D[c] - inner
        D["out_" + c] = D[c] - outer
        feats += ["in_" + c, "inn_" + c, "out_" + c]
    D["shift_min_out"] = np.repeat(np.nanmin(np.where(np.isnan(D["r_shift"].values.reshape(-1, 6)), 0,
                                                    D["r_shift"].values.reshape(-1, 6)), axis=1), 6)
    feats.append("shift_min_out")
    # 追加候補の特徴量は検証で改善が見られなかったため、モデルには入れない（列としては残す）
    feats = [f for f in feats if f not in EXTRA]
    D = D.copy()
    # ---- 直前情報（展示タイム・進入コース・風・波）。朝の予想では使わない ----
    D["ex_time"] = D["exhibit"]
    D["course_shift"] = D["course"] - D["lane"]
    D["weather_n"] = D["weather"].map({"晴": 0, "曇り": 1, "雨": 2, "雪": 3, "霧": 4}).astype(np.float32)
    live = ["course", "course_shift", "wind", "wave", "weather_n"] + HIST[-N_LIVE_HIST:]
    g = D.groupby("race_id", sort=False)
    for c in LIVE_REL:
        D[c + "_d"] = D[c] - g[c].transform("mean")
        D[c + "_rk"] = g[c].rank(ascending=(c in ("ex_time", "rc_st")), method="average")
        live += [c + "_d", c + "_rk"]
    D.attrs["live_feats"] = live
    return D, feats


if __name__ == "__main__":
    import time
    t = time.time()
    D, feats = build()
    print(D.shape, len(feats), round(time.time() - t), "s")
    print(D[feats].describe().T[["count", "mean", "min", "max"]].to_string())
