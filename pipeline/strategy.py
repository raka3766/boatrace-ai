"""予想タイプ（買い目の作り方）と、その的中率・回収率の検証。"""
import itertools
import numpy as np
from model import PERMS

# ---- 券種ごとの組み合わせ定義 ----
TRI = [tuple(p) for p in PERMS]
EX = list(itertools.permutations(range(6), 2))
TRIO = list(itertools.combinations(range(6), 3))
QU = list(itertools.combinations(range(6), 2))
WIN = [(i,) for i in range(6)]
COMBOS = {"tri": TRI, "ex": EX, "trio": TRIO, "qu": QU, "win": WIN}
LABEL = {"tri": "3連単", "ex": "2連単", "trio": "3連複", "qu": "2連複", "win": "単勝"}
BITS = {k: np.array([sum(1 << x for x in c) for c in v]) for k, v in COMBOS.items()}
HEAD = {k: np.array([c[0] for c in v]) for k, v in COMBOS.items()}


def _agg(P, keyfn, combos):
    idx = {c: i for i, c in enumerate(combos)}
    M = np.zeros((120, len(combos)))
    for j, p in enumerate(TRI):
        M[j, idx[keyfn(p)]] = 1
    return P @ M


def all_probs(P):
    """3連単確率 (R,120) → 各券種の確率"""
    return {"tri": P,
            "ex": _agg(P, lambda p: (p[0], p[1]), EX),
            "trio": _agg(P, lambda p: tuple(sorted(p)), TRIO),
            "qu": _agg(P, lambda p: tuple(sorted(p[:2])), QU),
            "win": _agg(P, lambda p: (p[0],), WIN)}


def combo_str(kind, c):
    sep = "-" if kind in ("tri", "ex") else "="
    return sep.join(str(x + 1) for x in c)


def hit_index(T, kind):
    """結果表 → 的中組み合わせの index（不明は -1）と払戻"""
    combos = COMBOS[kind]
    idx = {"-".join(str(x + 1) for x in c): i for i, c in enumerate(combos)}
    col = T[kind + "_combo"].astype(str).str.strip()
    return col.map(idx).fillna(-1).astype(int).values, T[kind + "_pay"].fillna(0).values


# ---- 予想タイプ定義 ----
# kind: 券種 / n: 最大点数 / cover: 累積確率がこの値に達するまで買う / skip: 上位何点を外すか
# cond: レース選別 (指標, 下限, 上限)。指標 p1=1号艇の勝率, pmax=本命艇の勝率, top=対象券種の最上位確率
STRATEGIES = [
    dict(id="teppan", name="鉄板", icon="🛡️", desc="本命艇の信頼度が特に高いレースだけを少点数で狙う", kind="tri", n=4, cond=("pmax", 0.70, 1.01)),
    dict(id="kenjitsu", name="堅実", icon="🎯", desc="的中率重視。3連複で上位を手広く押さえる", kind="trio", n=3, cond=("pmax", 0.50, 1.01)),
    dict(id="honmei2", name="本命2連単", icon="⚡", desc="1・2着を当てる2連単。点数を絞って確実に", kind="ex", n=3, cond=("pmax", 0.55, 1.01)),
    dict(id="balance", name="バランス", icon="⚖️", desc="3連単を確率上位から8点。的中率と配当のバランス型", kind="tri", n=8, cond=("pmax", 0.0, 1.01)),
    dict(id="chuana", name="中穴", icon="💎", desc="人気が集中する上位3点をあえて外し、中配当を狙う", kind="tri", n=8, skip=3, cond=("pmax", 0.0, 0.60)),
    dict(id="ana", name="穴狙い", icon="🔥", desc="1号艇が信頼できないレースで、1号艇以外の頭から高配当を狙う", kind="tri", n=10, nohead1=True, cond=("p1", 0.0, 0.40)),
    dict(id="oana", name="大穴", icon="💣", desc="波乱含みのレース限定。万舟券を狙う", kind="tri", n=12, skip=6, nohead1=True, cond=("p1", 0.0, 0.30)),
]


def race_metrics(pr):
    win = pr["win"]
    return {"p1": win[:, 0], "pmax": win.max(1), "top": pr["tri"].max(1)}


def tickets(pr, st, metrics=None, odds=None):
    """戦略 st の買い目マスク (R, n_combos) を返す。
    odds: {券種: (R, n_combos) 推定オッズ}。st に ev / omin / omax / by="ev" があるとき使用。"""
    kind = st["kind"]
    P = pr[kind]
    metrics = metrics or race_metrics(pr)
    elig = P > 0
    if st.get("nohead1"):
        elig = elig & (HEAD[kind] != 0)[None, :]
    if st.get("pmin"):
        elig &= P >= st["pmin"]
    key = P
    if odds is not None and kind in odds:
        O = odds[kind]
        if "ev" in st:
            elig &= P * O >= st["ev"]
        if "omin" in st:
            elig &= O >= st["omin"]
        if "omax" in st:
            elig &= O < st["omax"]
        if st.get("by") == "ev":
            key = P * O
    elif any(k in st for k in ("ev", "omin", "omax")):
        raise ValueError("odds required")
    key = np.where(elig, key, -1.0)
    order = np.argsort(-key, axis=1)
    skip, n = st.get("skip", 0), st["n"]
    sel = order[:, skip:skip + n]
    mask = np.zeros(P.shape, dtype=bool)
    np.put_along_axis(mask, sel, True, axis=1)
    mask &= elig
    if st.get("cover"):
        ps = np.take_along_axis(np.where(elig, P, 0), sel, axis=1)
        before = np.cumsum(ps, 1) - ps
        keep = np.zeros(P.shape, dtype=bool)
        np.put_along_axis(keep, sel, before < st["cover"], axis=1)
        mask &= keep
    if st.get("fill"):
        # 本線（上の基準を満たす買い目）が1点以上あるレースで、同じ狙いの範囲から上位を足して fill 点にそろえる。
        # 補完の対象: オッズ帯は本線と同じ、期待値 fev 以上、確率 fpmin 以上。fill 点に届かないレースは見送る。
        loose = P > 0
        if st.get("nohead1"):
            loose = loose & (HEAD[kind] != 0)[None, :]
        if st.get("fpmin"):
            loose &= P >= st["fpmin"]
        base = P
        if odds is not None and kind in odds:
            O = odds[kind]
            if "omin" in st:
                loose &= O >= st["omin"]
            if "omax" in st:
                loose &= O < st["omax"]
            if st.get("fev"):
                loose &= P * O >= st["fev"]
            if st.get("by") == "ev":
                base = P * O
        k2 = np.where(loose | mask, base, -1.0) + 1e6 * mask   # 本線を優先
        sel2 = np.argsort(-k2, axis=1)[:, :st["fill"]]
        m2 = np.zeros(P.shape, dtype=bool)
        np.put_along_axis(m2, sel2, True, axis=1)
        m2 &= (loose | mask)
        mask = m2 & (mask.any(1) & (m2.sum(1) >= st["fill"]))[:, None]
    m, lo, hi = st["cond"]
    ok = (metrics[m] >= lo) & (metrics[m] < hi)
    mask &= ok[:, None]
    if st.get("min_pts"):
        mask &= (mask.sum(1) >= st["min_pts"])[:, None]
    return mask


def evaluate(pr, T, st, metrics=None, odds=None):
    """戻り値 dict(races, bets, cost, ret, hits, roi, hit_rate) と レース別 (cost, ret) 配列"""
    kind = st["kind"]
    mask = tickets(pr, st, metrics, odds)
    refund = (BITS[kind][None, :] & T["refund_mask"].values[:, None]) != 0
    live = mask & ~refund
    hit, pay = hit_index(T, kind)
    r = np.arange(len(T))
    won = np.where(hit >= 0, live[r, np.maximum(hit, 0)], False)
    cost = live.sum(1) * 100.0
    ret = np.where(won, pay, 0.0)
    played = cost > 0
    out = dict(races=int(played.sum()), bets=int(live.sum()), cost=float(cost.sum()), ret=float(ret.sum()),
               hits=int(won.sum()),
               roi=float(ret.sum() / max(cost.sum(), 1)), hit_rate=float(won.sum() / max(played.sum(), 1)),
               avg_pay=float(ret.sum() / max(won.sum(), 1)))
    return out, cost, ret
