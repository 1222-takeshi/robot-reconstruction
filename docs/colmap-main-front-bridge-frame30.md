# main-front frame 30 bridge-frame ablation（M3-02B）

Issue #39は、唯一未検証だった16.0--17.0 sの時系列隣接に位置する、visual reviewでrejectしたframe 30の幾何的効用を測定した。canonical `configs/selections/main-front-v1.json`は変更していない。experiment-local inputは120 keep画像に`frame_000030_t000016_500000.jpg`だけを加えた121画像であり、frame 28や他のreject画像は含まない。

COLMAP 4.0.1（commit `17cb850`、CUDA build）で、baseline DBの120 SIFT featureをコピーし、`matches`/`two_view_geometries`だけをresetした。frame 30だけをbaseline同一の`feature_extractor`設定（GPU SIFT、`SIMPLE_RADIAL`、shared existing camera 1）で追加し、baseline同一のGPU `exhaustive_matcher`とincremental `mapper`を各一度だけ実行した。camera model、SIFT、matcher、mapper parameter、focal injection、global mapper、dense reconstructionは変更／実行していない。

## Bridge diagnostics

| pair | raw matches | verified inliers | configuration |
| --- | ---: | ---: | ---: |
| 29 ↔ 30 | 139 | 106 | 3 |
| 30 ↔ 31 | 23 | なし | なし |
| baseline 29 ↔ 31 | 26 | なし | なし |

したがって`29 → 30 → 31`は有効なlocal temporal pathを作らない。frame 28はfeatureを追加せず、対象外として測定しなかった。

## 121-image sparse result

Outcome: **B**。frame 30自身は登録されたが、early modelとmiddle/later modelを直接bridgeしたわけではない。一方、出力はbaselineの3モデルから2モデルへ減り、baselineのmiddle/later model由来の56+31画像は74画像modelで同一reconstructionに登録された。単発ablationの観測であり、mapper初期化の挙動を含む因果をframe 30のlocal bridgeだけに断定しない。

- input: 121
- verified graph: 843 edges、1 component（121）
- unique registered: 104/121 (86.0%)
- models / sizes: 2 / 74, 30（largest 74）
- frame 30: registered（30画像model）
- runtime: frame 30 feature extraction 1.56 s（COLMAP timer）、matching 69.06 s（COLMAP timer）、mapper 41.85 s（`/usr/bin/time` wall clock）

| model | points | observations | mean track length | mean reprojection | final intrinsics |
| --- | ---: | ---: | ---: | ---: | --- |
| 0 | 11,577 | 40,955 | 3.537618 | 1.183132 px | `SIMPLE_RADIAL`, f=3310.466278, cx=1080, cy=1920, k=-0.015708165 |
| 1 | 4,801 | 17,506 | 3.646324 | 1.074978 px | `SIMPLE_RADIAL`, f=3351.385339, cx=1080, cy=1920, k=0.053973988 |

各modelのuntracked PLYは`results/colmap/main-front/bridge-frame30-v1/sparse/{0,1}/sparse.ply`にexportした。

## Baseline comparison

| metric | original exhaustive incremental | frame 30 ablation |
| --- | --- | --- |
| input | 120 | 121 |
| unique registered | 96 (80.0%) | 104 (86.0%) |
| models / sizes | 3 / 29, 56, 31 | 2 / 74, 30 |
| largest | 56 | 74 |

new model 0にはoriginal model 1の56画像とmodel 2の31画像が全て含まれる。new model 1にはoriginal model 0の29画像とframe 30が含まれ、original model 0はmiddle/later sequenceと同一modelにはならなかった。

## Canonical-selection impact

frame 30は29との有用なverified matchを持つが、30→31が不成立のため、唯一の欠落local adjacencyのbridgeではない。canonical selectionは変更しない。ただし全体のcoverage/model統合はB相当まで改善したため、visual blurと幾何的utilityの衝突を検討する**follow-up selection update Issue**を推奨する。このIssueではselection更新やframe 28試験をしない。

## Validation / 再現

- sparse-v1、global-v1、sequential-v1、canonical selectionのpre/post hashは一致した。
- stagingは121枚のみで、120 canonical keep＋frame 30、frame 28なしを検証した。
- prepared source hashesとsymlink targetを検証し、generated artifactsは`results/**`でGit ignoreであることを確認した。

```bash
.venv-m3-02/bin/python -m scripts.run_colmap_main_front_bridge_frame30 \
  --baseline-database results/colmap/main-front/sparse-v1/database.db \
  --global-result-dir results/colmap/main-front/global-v1 \
  --sequential-result-dir results/colmap/main-front/sequential-v1 \
  --session-dir datasets/prepared/main-front/photogrammetry-v1 \
  --selection configs/selections/main-front-v1.json \
  --result-dir results/colmap/main-front/bridge-frame30-v1 \
  --colmap "$HOME/.local/opt/colmap-4.0.1/install/bin/colmap"
```

既存output pathではrunnerが失敗するため、再現時は新規の空output pathを使う。実験時、matcher後の診断処理でbaseline DB image nameのsymlink解決済みpathをbasenameとして扱わない実装不備がありmapper前に停止した。matchingは一度だけ完了済みだったため、再matchingせず、同じDB／同じmapper commandで継続した。runnerはこの不備を修正済みで、新規outputでは連続実行できる。
