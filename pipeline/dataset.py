"""学習・評価用のレース単位配列を作る。"""
import numpy as np
import pandas as pd
from parse import load
from model import top3_index, PERMS

PERM_IDX = {tuple(p): i for i, p in enumerate(PERMS)}


def race_table(D: pd.DataFrame) -> pd.DataFrame:
    """レース単位の表（払戻・返還艇・正解index付き）。D は features.build の出力。"""
    Q = load("races")
    head = D.iloc[::6][["race_id", "date", "stadium", "rno", "rname", "deadline", "title", "day"]].reset_index(drop=True)
    T = head.merge(Q, on=["date", "stadium", "rno"], how="left")
    place = D["place"].fillna(-1).values.reshape(-1, 6)
    status = np.array(D["status"].astype(str).tolist(), dtype="U4").reshape(-1, 6)
    t3 = top3_index(place)
    T["a"], T["b"], T["c"] = t3[:, 0], t3[:, 1], t3[:, 2]
    absent = np.char.startswith(status, "K").any(1)
    # F・L は当該艇を含む舟券が返還される
    refund = np.isin(status, ["F", "L0", "L1"])
    T["refund_mask"] = (refund * (1 << np.arange(6))).sum(1)
    T["valid"] = (t3.min(1) >= 0) & ~absent & T["tri_pay"].notna().values & D["has_result"].values.reshape(-1, 6).all(1)
    T["tri_idx"] = [PERM_IDX.get((a, b, c), -1) for a, b, c in t3]
    return T
