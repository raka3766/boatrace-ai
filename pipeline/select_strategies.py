"""検証期間(VA)の回収率だけで各予想タイプの設定を選ぶ。テスト期間(TE)は選定に使わない。"""
import itertools, json, os
import numpy as np
import strategy as S
from grid import sets, SCRATCH
A = ("pmax", 0, 1.01)
def G(base, **grid):
    keys = list(grid)
    return [dict(base, **dict(zip(keys, vals))) for vals in itertools.product(*grid.values())]
TYPES = [
    (dict(id="teppan", name="鉄板", icon="🛡️", label="単勝", desc="勝つ確率が高く、配当的にも妙味のある本命艇の単勝1点"), 0.15,
     G(dict(kind="win", n=1, cond=A), pmin=[.4, .5, .6], ev=[.9, .95, 1.0])),
    (dict(id="kenjitsu", name="堅実", icon="🎯", label="2連複", desc="的中率重視。上位2艇の組み合わせを少点数で押さえる"), 0.5,
     G(dict(kind="qu", cond=A), n=[2, 3], pmin=[.1, .15, .2], ev=[.8, .85, .9, .95])),
    (dict(id="honmei2", name="本命2連単", icon="⚡", label="2連単", desc="1・2着の着順まで当てる。期待値の低い買い目は切る"), 0.3,
     G(dict(kind="ex", cond=A), n=[3, 4], pmin=[.08, .1, .15], ev=[.85, .9, .95])),
    (dict(id="sanpuku", name="3連複", icon="🔺", label="3連複", desc="上位3艇を順不同で。荒れても拾いやすい"), 0.3,
     G(dict(kind="trio", cond=A), n=[3, 4], pmin=[.08, .1, .15], ev=[.85, .9, .95])),
    (dict(id="balance", name="バランス", icon="⚖️", label="3連単", desc="3連単を確率と期待値の両方で絞る標準型"), 0.5,
     G(dict(kind="tri", cond=A), n=[6, 10], pmin=[.02, .03, .05], ev=[.8, .85, .9])),
    (dict(id="chuana", name="中穴", icon="💎", label="3連単", desc="推定10〜30倍台で、人気の割に来る確率が高い買い目だけを狙う"), 0.08,
     G(dict(kind="tri", by="ev", omin=10, cond=A), omax=[30, 50], n=[3, 5], ev=[.9, .95, 1.0])),
    (dict(id="ana", name="穴狙い", icon="🔥", label="3連単", desc="推定30〜100倍の高配当ゾーンから期待値の高い順に"), 0.2,
     G(dict(kind="tri", by="ev", omin=30, omax=100, cond=A), n=[3, 5, 8], ev=[.9, 1.0, 1.1], pmin=[0, .005, .01])),
    (dict(id="oana", name="大穴", icon="💣", label="3連単", desc="推定100倍超の万舟券狙い。めったに当たらないが当たれば大きい"), 0.2,
     G(dict(kind="tri", by="ev", omin=100, cond=A), n=[3, 5], ev=[.9, 1.0, 1.1], pmin=[0, .003])),
]
chosen = []
for meta, min_share, cands in TYPES:
    pr, T, od = sets["va"]
    best = None
    for c in cands:
        r = S.evaluate(pr, T, c, odds=od)[0]
        if r["races"] / len(T) < min_share:
            continue
        if best is None or r["roi"] > best[1]["roi"]:
            best = (c, r)
    st = dict(meta, **{k: v for k, v in best[0].items()})
    te = S.evaluate(sets["te"][0], sets["te"][1], st, odds=sets["te"][2])[0]
    v = best[1]
    print(f"{meta['name']:6s} VA R={v['races']:5d} hit={v['hit_rate']:.3f} roi={v['roi']:.3f} | TE R={te['races']:5d}({te['races']/len(sets['te'][1]):.2f}) pts={te['bets']/te['races']:.1f} hit={te['hit_rate']:.3f} avg={te['avg_pay']:.0f} roi={te['roi']:.3f}  # "
          + " ".join(f"{k}={x}" for k, x in best[0].items() if k not in ("cond",)))
    chosen.append(st)
json.dump(chosen, open(os.path.join(SCRATCH, "strategies.json"), "w"), ensure_ascii=False, indent=1)
