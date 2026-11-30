"""週次の再学習: 最新の結果まで含めた全データで着順モデルを学習し直す（ラウンド数・補正は据え置き）。"""
import os, json, datetime as dt
import numpy as np
import features, dataset, model as M, publish as PB

D, feats = features.build()
T = dataset.race_table(D)
cfg = json.load(open(os.path.join(PB.MODELS, "config.json")))
assert feats == cfg["feats"]
v = T.valid.values
X = D[feats].values.astype(np.float32).reshape(-1, 6, len(feats))
# 学習率とラウンド数は、検証で決めた値（config）をそのまま使う
m = M.train(X[v].reshape(-1, len(feats)), T[["a", "b", "c"]].values[v], feats=feats, rounds=cfg["rounds"],
            params=dict(learning_rate=cfg.get("lr", M.PARAMS["learning_rate"])))
m.save_model(os.path.join(PB.MODELS, "model.txt"))
cfg["model_tag"] = "v" + T.date.values[v].max().replace("-", "")
cfg["train_races"] = int(v.sum())
json.dump(cfg, open(os.path.join(PB.MODELS, "config.json"), "w"), ensure_ascii=False)
print("retrained", cfg["model_tag"], v.sum())
