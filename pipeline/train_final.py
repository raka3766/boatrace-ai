"""本番用の着順モデルを、結果の出ている全レースで学習して models/model.txt に保存する。"""
import os, pickle, numpy as np
import features, dataset, model as M, publish as PB
SCRATCH = os.environ.get("BOAT_SCRATCH", "/tmp")
W = pickle.load(open(os.path.join(SCRATCH, "wf_morning.pkl"), "rb"))
D, feats = features.build()
T = dataset.race_table(D)
assert feats == W["feats"]
v = T.valid.values
X = D[feats].values.astype(np.float32).reshape(-1, 6, len(feats))[v].reshape(-1, len(feats))
del D
m = M.train(X, T[["a", "b", "c"]].values[v], feats=feats, rounds=W["rounds"], params=dict(learning_rate=W["lr"], num_threads=3))
m.save_model(os.path.join(PB.MODELS, "model.txt"))
print("saved", v.sum(), W["rounds"])
