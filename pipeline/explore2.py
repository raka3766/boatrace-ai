import numpy as np, pickle
import strategy as S
E = pickle.load(open("/tmp/claude-0/-home-user/7df97bdf-1b37-520f-957c-9f5c768f2e53/scratchpad/exp.pkl", "rb"))
sets = {"va": (S.all_probs(E["Pv"]), E["Tv"]), "te": (S.all_probs(E["Pt"]), E["Tt"])}
def show(st):
    out = []
    for k, (pr, T) in sets.items():
        r, _, _ = S.evaluate(pr, T, st)
        out.append(f"{k}: R={r['races']:5d} share={r['races']/len(T):.2f} pts={r['bets']/max(r['races'],1):4.1f} hit={r['hit_rate']:.3f} roi={r['roi']:.3f}")
    print(f"{st['kind']:4s} n={st['n']:2d} skip={st.get('skip',0)} nh1={int(st.get('nohead1',0))} cov={st.get('cover',0)} cond={st['cond']} | " + " | ".join(out))
print("--- baseline all races top-n")
for kind, ns in (("tri", (1, 2, 4, 6, 8, 12, 20)), ("trio", (1, 2, 3, 4)), ("ex", (1, 2, 3, 5)), ("qu", (1, 2)), ("win", (1,))):
    for n in ns: show(dict(kind=kind, n=n, cond=("pmax", 0, 1.01)))
print("--- by pmax band, tri top4 / trio top2 / ex top2 / win")
for lo, hi in ((0, .4), (.4, .5), (.5, .6), (.6, .7), (.7, .8), (.8, 1.01)):
    for kind, n in (("tri", 4), ("trio", 2), ("ex", 2), ("win", 1)): show(dict(kind=kind, n=n, cond=("pmax", lo, hi)))
print("--- rank bands tri (skip)")
for skip, n in ((0, 3), (3, 3), (6, 6), (12, 8), (20, 10), (30, 20), (50, 30)):
    show(dict(kind="tri", n=n, skip=skip, cond=("pmax", 0, 1.01)))
print("--- ana: p1 low, no head 1")
for hi in (.25, .3, .35, .4, .5):
    for n, skip in ((6, 0), (10, 0), (16, 0), (10, 4)): show(dict(kind="tri", n=n, skip=skip, nohead1=True, cond=("p1", 0, hi)))
print("--- p1 high but nohead1?")
for lo in (.5, .6): show(dict(kind="tri", n=8, nohead1=True, cond=("p1", lo, 1.01)))
