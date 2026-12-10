# ボートAI予想

全国24場のボートレースを独自AIで毎朝予想し、結果が出たら自動で答え合わせをするアプリです。
スマホ（Android / iPhone）のブラウザで開き、「ホーム画面に追加」するとアプリのように使えます（PWA）。

## 仕組み

```
公式サイトの番組表(B)・競走成績(K)
        │  pipeline/download.py, parse.py
        ▼
data/parsed/*.csv.gz   … 2022-07 以降の全レース（約24万レース）
        │  pipeline/features.py   ← その日より前の結果だけで特徴量を作る（リーク防止）
        ▼
着順モデル (pipeline/model.py)
  ・LightGBM を Plackett-Luce 尤度（1〜3着の並び）のカスタム目的関数で学習
  ・「誰が1着か」で2・3着の出やすさが変わる展開を、枠番どうしの補正行列で学習
  ・3連単120通りの確率を出力
        │
配当推定モデル (pipeline/payout.py)
  ・過去の払戻金から「当たったらいくら付くか」を推定（オッズ取得なしで期待値を計算）
        │
直前モデル (pipeline/livemodel.py)
  ・締切前の3連単オッズ（120通り）と朝モデルの確率を合わせ、組み合わせ単位で確率を出し直す
  ・オッズ取得前は朝モデルの暫定の買い目、取得後に直前モデルで選び直す（締切後は固定）
        │
予想タイプ (pipeline/strategy.py)   … 確率と期待値から買い目を選ぶ
        ▼
docs/data/pred/YYYY-MM-DD.json → docs/（静的サイト / GitHub Pages）
```

## 予想タイプ

| タイプ | 券種 | 最低点数 | ねらい |
|---|---|---|---|
| オッズ狙い | 3連単 | 5 | 実オッズがAI確率に比べて高い買い目 |
| 厳選 | 3連単 | 1 | 期待値1.0以上の1点だけ |
| 回収率重視 | 3連単 | 2 | 期待値1.0以上が2点以上そろうレースだけ |
| 的中率重視 | 3連単 | 4（通常10） | 本命が堅いレースで確率順に広く |
| 3連複 | 3連複 | 2 | 当たりやすい券種を少点数で |
| バランス | 3連単 | 3 | 確率と期待値の両方で絞る |
| 中穴 | 3連単 | 5 | 推定10〜50倍ゾーン |
| 大穴 | 3連単 | 8 | 推定100倍超 |

設定は 2022-01〜2026-08 の約25万レース（ウォークフォワード予測）で選定し、2026-09〜11 をブラインドテストに使用。
最新の数字はアプリの「成績」ページ（`docs/data/stats.json`）を参照してください。

## 自動運用（GitHub Actions）

| ワークフロー | タイミング | 内容 |
|---|---|---|
| `daily.yml` | 8〜21時は15分ごと（ほかは1時間ごと） | 当日の予想公開、発売中レースの実オッズ反映（オッズ狙い）、終了レースの結果採点、成績更新 |
| `retrain.yml` | 毎週月曜 02:23 JST | 最新の結果まで含めて着順モデルを再学習 |

公開済みの買い目は後から書き換えません（採点時は結果を追記するだけ）。

## セットアップ

1. このリポジトリを GitHub に push
2. Settings → Pages → Source を「Deploy from a branch」、Branch を `main` / `/docs` に設定
3. Settings → Actions → General → Workflow permissions を「Read and write」に設定
4. `https://<ユーザー名>.github.io/<リポジトリ名>/` をスマホで開く

## 手元で動かす

```bash
pip install -r requirements.txt
python pipeline/daily.py            # 今日の予想と採点
python -m http.server -d docs 8000  # http://localhost:8000
```

モデルを一から作り直す場合:

```bash
python pipeline/download.py 2022-07-01 2026-11-28
python pipeline/parse.py
cd pipeline
BOAT_SCRATCH=/tmp python train.py 2026-06-01 2026-09-01   # ウォークフォワード学習
BOAT_SCRATCH=/tmp python tune.py                          # 配当推定モデル
BOAT_SCRATCH=/tmp python select_strategies.py             # 予想タイプの設定を検証期間で選定
BOAT_SCRATCH=/tmp python finalize.py                      # 成績集計・本番モデル保存・予想JSON生成
```

## 注意

- 予想は的中や利益を保証するものではありません。舟券の控除率は約25%です。
- 実オッズは「オッズ狙い」だけが使います（取得時点の値。締切までに変動）。展示タイム・天候は使っていません。
- データ出典: BOAT RACE オフィシャルウェブサイト。取得は1日数ファイルに抑えています。
