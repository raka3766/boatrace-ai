"""過去レースの確定3連単オッズを取得して data/odds/YYYY-MM-DD.npz に保存する（検証用）。
usage: python fetch_odds.py 2026-07-01 2026-11-27
"""
import sys, os, time
import numpy as np
import pandas as pd
from concurrent.futures import ThreadPoolExecutor
import live
from parse import load, PARSED

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "odds")


def save_day(date, keys, odds):
    np.savez_compressed(os.path.join(OUT, f"{date}.npz"), keys=np.array(keys, dtype=np.int32),
                        odds=np.array(odds, dtype=np.float32).reshape(-1, 120))


def load_day(date):
    p = os.path.join(OUT, f"{date}.npz")
    if not os.path.exists(p):
        return {}
    z = np.load(p)
    return {int(k): o for k, o in zip(z["keys"], z["odds"])}


def main(d0, d1):
    os.makedirs(OUT, exist_ok=True)
    Q = load("races")
    Q = Q[(Q.date >= d0) & (Q.date <= d1) & Q.tri_pay.notna()]
    for date in sorted(Q.date.unique(), reverse=True):
        if os.path.exists(os.path.join(OUT, f"{date}.npz")):
            continue
        q = Q[Q.date == date]
        jobs = [(date, int(s), int(r)) for s, r in zip(q.stadium, q.rno)]
        t = time.time()
        with ThreadPoolExecutor(44) as ex:
            res = list(ex.map(lambda j: live.fetch_odds3t(*j), jobs))
        keys = [j[1] * 100 + j[2] for j, r in zip(jobs, res) if r]
        odds = [r[0] for r in res if r]
        save_day(date, keys, odds)
        print(date, len(odds), "/", len(jobs), round(time.time() - t), "s", flush=True)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
