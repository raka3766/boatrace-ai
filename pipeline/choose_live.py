"""直前モデルを各予想タイプで使うかどうかを決める（ボート）。
  直前モデルのウォークフォワード予測がある月のうち、最後の月を確認用、それ以前を選定用にする。
  選定用の期間で「朝モデルの現行設定」と「直前モデルの候補」を比べ、直前モデルが上回るタイプだけ切り替える。
"""
import os, json, pickle, itertools
import numpy as np
import strategy as S

SCRATCH = os.environ.get("BOAT_SCRATCH", "/tmp")
W = pickle.load(open(os.path.join(SCRATCH, "wf_morning.pkl"), "rb"))
LW = pickle.load(open(os.path.join(SCRATCH, "bwf_live.pkl"), "rb"))
cfg = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "models", "config.json")))
T, P0, EST = W["T"], W["P"].astype(np.float64), W["odds"]
PL, O, tested = LW["PL"].astype(np.float64), LW["O"].astype(np.float64), LW["tested"]
ym = np.array([x[:7] for x in T.date.values])
months = sorted(set(ym[tested]))
sel, chk = tested & (ym < months[-1]), tested & (ym == months[-1])
print("selection months", months[:-1], sel.sum(), "| check", months[-1], chk.sum())
A = ("pmax", 0, 1.01)


def G(base, **grid):
    return [dict(base, **dict(zip(grid, vals))) for vals in itertools.product(*grid.values())]


def pack(m, P, odds):
    return S.all_probs(P[m]), T[m].reset_index(drop=True), odds


SETS = {(src, nm): pack(m, PL if src == "live" else P0, {"tri": O[m]} if src == "live" else {k: x[m] for k, x in EST.items()})
        for src in ("live", "morning") for nm, m in (("sel", sel), ("chk", chk))}
mo = ym[sel]


def run(src, nm, st):
    pr, TT, od = SETS[(src, nm)]
    return S.evaluate(pr, TT, st, odds=od)


def score(r, cost, ret, goal):
    ys = [ret[mo == y].sum() / max(cost[mo == y].sum(), 1) for y in sorted(set(mo))]
    return (r["hit_rate"] if goal == "hit" else r["roi"] - 0.5 * float(np.std(ys))), ys


# 直前モデルの候補（すべて3連単・実オッズ）。最低点数は現行と同じ考え方。
CANDS = {
    "odds": (0.25, "roi", G(dict(kind="tri", by="ev", cond=A), n=[2, 3], ev=[.8, .82, .85, .88], pmin=[0, .01, .02], fill=[4, 5], fev=[.75, .8], fpmin=[0, .01])),
    "gensen": (0.04, "roi", G(dict(kind="tri", cond=A, n=1), pmin=[.05, .08, .1, .15], ev=[.84, .86, .88, .9])),
    "kaishu": (0.04, "roi", G(dict(kind="tri", cond=A, min_pts=2), n=[2, 3], pmin=[.02, .03, .05], ev=[.84, .86, .88])),
    "tekichu": (0.15, "hit", [dict(kind="tri", n=n, ev=e, min_pts=4, cond=("pmax", lo, 1.01)) for n in (8, 10) for e in (.7, .75, .78) for lo in (.5, .6, .7)]),
    "balance": (0.15, "roi", G(dict(kind="tri", cond=A, n=3), pmin=[.04, .06, .08], ev=[.8, .84, .86], fill=[3, 4], fev=[.75, .8], fpmin=[.02, .03])),
    "chuana": (0.08, "roi", G(dict(kind="tri", by="ev", omin=10, cond=A, pmin=0), omax=[30, 50], n=[2, 3], ev=[.82, .85, .88], fill=[5, 6], fev=[.75, .8])),
    "oana": (0.05, "roi", G(dict(kind="tri", by="ev", omin=100, cond=A, n=3), pmin=[.002, .004], ev=[.8, .85, .9], fill=[8, 10], fev=[.7, .8], fpmin=[.001, .002])),
}
out = {}
for st in cfg["strategies"]:
    sid = st["id"]
    if sid not in CANDS:
        continue
    share, goal, cands = CANDS[sid]
    cur = None
    am = st.get("am") if st.get("live") else st       # すでに直前モデルに切り替え済みのタイプは、残してある朝モデルの設定と比べる
    if am:
        base = {k: x for k, x in am.items() if k in ("n", "pmin", "ev", "by", "omin", "omax", "fill", "fev", "fpmin", "min_pts")}
        base["kind"] = st["kind"]
        base["cond"] = tuple(am["cond"])
        r, c, g = run("morning", "sel", base)
        cur = (score(r, c, g, goal)[0], r, run("morning", "chk", base)[0])
    best = None
    for c0 in cands:
        r, c, g = run("live", "sel", c0)
        if r["races"] / sel.sum() < share or (goal == "hit" and r["roi"] < 0.80):
            continue
        sc, ys = score(r, c, g, goal)
        if best is None or sc > best[0]:
            best = (sc, r, c0, ys)
    if best is None:
        print(f"{sid:8s} live: no candidate"); continue
    sc, r, c0, ys = best
    t = run("live", "chk", c0)[0]
    line = f"{sid:8s} LIVE sel R={r['races']:5d}({r['races'] / sel.sum():.2f}) pts={r['bets'] / r['races']:.1f} hit={r['hit_rate']:.3f} roi={r['roi']:.3f} [{' '.join(f'{y:.2f}' for y in ys)}] chk hit={t['hit_rate']:.3f} roi={t['roi']:.3f}"
    if cur:
        line += f" || MORNING sel hit={cur[1]['hit_rate']:.3f} roi={cur[1]['roi']:.3f} chk hit={cur[2]['hit_rate']:.3f} roi={cur[2]['roi']:.3f}"
    use = cur is None or sc > cur[0] + 0.01
    print(line + ("  => LIVE" if use else "  => keep morning") + "  # " + " ".join(f"{k}={x}" for k, x in c0.items() if k != "cond"), flush=True)
    if use:
        out[sid] = dict(c0, cond=list(c0["cond"]))
json.dump(out, open(os.path.join(SCRATCH, "live_choice.json"), "w"), ensure_ascii=False, indent=1)
