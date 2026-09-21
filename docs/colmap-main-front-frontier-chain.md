# main-front actual frontier の最小 bridge chain（M3-02V）

Issue #57 は #55 が特定した実際の 19.5--24.0 s frontier だけを検証した。canonical selection、camera model、SIFT、matcher、mapper parameter は変更せず、#41 の seed `20260921`、GPU SIFT exhaustive matching、incremental mapper、`SIMPLE_RADIAL`、shared intrinsics を維持した。dense/global/sequential SfM は実行していない。

## 抽出と局所 graph

元動画 `IMG_2077.MOV`（SHA-256 `bcc5ba903eef7774923844faea4ae8a700cec24eb935f3922be3a2e659fa8a4c`）から、19.5 s <= t < 24.0 s を 10 fps で45枚抽出した。既存 pipeline の `0:v:0`、ffmpeg autorotate、HLG HDR-to-8-bit tonemap、metadata stripping、JPEG `yuvj420p` を用いた。canonical timestamp と同じ9枚を supplementary candidate から除外し、局所診断の候補は36枚である。全画像は ignored `results/colmap/main-front/frontier-chain-v1/` にのみ存在する。

local DB は controlled run-1 DB を SQLite backup API でコピー後、early frame36、canonical unregistered frame37--44、later frame45--47 の12 canonical anchor featureだけを残し、matches/two_view_geometries を0行へ reset した。36候補だけを既存 camera ID 1・同一GPU SIFTで追加し、48画像だけに exhaustive matching を行った。verified edge は536本である。

early endpoint の strongest candidate は `frame_000003_t000019_700000.jpg`（19.7 s）で、frame36との raw/verified/config は 5,901 / 5,901 / 6、既存 early Point3D association は83である。frame37への verified edge は25 inliers（config 3）で、canonical frontier chain に入る。

later endpoint の strongest candidate は `frame_000045_t000023_900000.jpg`（23.9 s）で、frame45との raw/verified/config は124 / 88 / 3、既存 later Point3D association は26である。canonical frame44（23.5 s）との raw/verified/config は157 / 112 / 3である。Point3D ID/座標系は両modelで独立であり、early/later support を合算・同一視していない。

36候補の集約では、early Point3D support を持つのは19.6--20.2 s側、later support を持つのは22.2--23.9 s側であり、両側 support を同時に持つ候補は0枚だった。従って1枚 chain は測定上不可能である。19.7 sはframe36との単一edgeでearly support最大83（次点19.9 sは49）、23.9 sはframe45との単一edgeでlater support最大26（次点23.8 sは22）であり、両端の候補を1枚ずつ選ぶ最小の2枚 chain とした。中間連結は canonical unregistered frame37--44 の verified chain に委ね、補助候補を全投入していない。19.7 s↔frame36のconfig `6` は COLMAP の PLANAR_OR_PANORAMIC であり、translation確定のgeometryとは解釈していない。

## experiment-local chain manifest

[`configs/main-front-frontier-chain-v1.json`](../configs/main-front-frontier-chain-v1.json) は source video identity、抽出条件、canonical selection reference、選択した filename/timestamp を追跡する。選択候補は次の通り。

| candidate | 時刻 | 選択理由 |
| --- | ---: | --- |
| `frame_000003_t000019_700000.jpg` | 19.7 s | early frame36へ83 Point3D support、frame37へverified接続 |
| `frame_000045_t000023_900000.jpg` | 23.9 s | frame44からlater frame45へ181/88 verified接続、later Point3D support 26 |

## controlled ablation

canonical 120 + 上記2候補、計122画像だけで primary run を一度実行した。structural improvement があったため、同じ manifest・同じseedで run 2 を一度だけ実行した。

| metric | controlled reference | run 1 | run 2 |
| --- | ---: | ---: | ---: |
| input | 120 | 122 | 122 |
| unique registered | 102 | 108 | 108 |
| model count / sizes | 2 / 29, 73 | 2 / 30, 78 | 2 / 30, 78 |
| largest model | 73 | 78 | 78 |
| supplementary registration | n/a | 2/2 | 2/2 |

run 1 / 2 の membership は同一である。30-image model は controlled early 29-image membership + 19.7 s candidate。78-image model は controlled later 73-image membership + canonical frame41--44 + 23.9 s candidateである。従って previously unregistered canonical frame41--44の4枚はlater modelに登録されたが、early/later controlled regions は別modelのままで、1つのcoherent modelには合流していない。

run 1 secondary metricsは、30-image model: 4,789 points / 17,522 observations / track 3.658801 / reprojection 1.063117 px、78-image model: 11,596 / 41,159 / 3.549414 / 1.171922 px。これら数値は主評価ではない。run 1 runtime は feature 2.41 s、matching 47.42 s、mapper 73.84 s、run 2 は 1.80 s、67.91 s、84.80 s だった。

全cameraは `SIMPLE_RADIAL`、2160×3840、principal point `(1080, 1920)` である。run 1 の focal / radial k は30-image: `3349.970303 / 0.059407297`、78-image: `3307.720177 / -0.008188841`、run 2 は30-imageで同一、78-imageで `3306.066521 / -0.008616383` だった。これは #41 が示した数値的な非決定性と整合する secondary metric である。

## Outcome

**B**: 最小 chain は registration/coherence を再現可能に改善したが、early/later controlled regions は依然として分断された。pairwise geometryだけではなく、両端の既存 Point3D supportを持つ2候補を加えることで、later modelは5画像増えた。しかし、single-model化を成功と主張する根拠はない。

## Validation

raw video、canonical selection、prepared data、controlled baseline、#53、#55 outputを変更していない。候補、local DB、ablation DB/sparse outputsはGit ignoredである。canonical 120 imageにframe28/frame30が含まれないことを確認し、supplementaryはmanifestの2枚だけである。
