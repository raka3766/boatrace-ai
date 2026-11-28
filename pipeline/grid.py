import os, pickle, sys, itertools
import numpy as np
import strategy as S
SCRATCH = os.environ.get("BOAT_SCRATCH", "/tmp")
Z = pickle.load(open(os.path.join(SCRATCH, "tune.pkl"), "rb"))
sets = {"va": (Z["SV"][0], Z["SV"][1], Z["odds"]["va"]), "te": (Z["ST"][0], Z["ST"][1], Z["odds"]["te"])}
def ev(st):
    return {k: S.evaluate(pr, T, st, odds=od)[0] | {"n": len(T)} for k, (pr, T, od) in sets.items()}
def show(st, tag=""):
    r = ev(st)
    desc = " ".join(f"{k}={v}" for k, v in st.items() if k not in ("id", "name", "icon", "desc"))
    print(tag + " | ".join(f"{k}: R={x['races']:5d}({x['races']/x['n']:.2f}) pts={x['bets']/max(x['races'],1):4.1f} hit={x['hit_rate']:.3f} avg={x['avg_pay']:6.0f} roi={x['roi']:.3f}" for k, x in r.items()) + "  # " + desc)
    return r
if __name__ == "__main__":
    A = ("pmax", 0, 1.01)
    print("== EV threshold by kind (all eligible combos, max n)")
    for kind, n in (("tri", 20), ("trio", 6), ("ex", 8), ("qu", 5), ("win", 2)):
        for e in (0.8, 0.9, 1.0, 1.1, 1.2):
            show(dict(kind=kind, n=n, ev=e, cond=A))
    print("== EV + pmin")
    for kind, n, pm in (("tri", 10, 0.03), ("tri", 6, 0.06), ("trio", 4, 0.1), ("ex", 4, 0.1), ("win", 1, 0.3), ("win", 1, 0.5), ("qu", 3, 0.15)):
        for e in (0.85, 0.95, 1.05):
            show(dict(kind=kind, n=n, ev=e, pmin=pm, cond=A))
    print("== odds bands tri top by ev")
    for lo, hi in ((0, 10), (10, 30), (30, 100), (100, 300), (300, 9999)):
        for e in (0.0, 0.9, 1.0):
            show(dict(kind="tri", n=10, ev=e, omin=lo, omax=hi, by="ev", cond=A))
