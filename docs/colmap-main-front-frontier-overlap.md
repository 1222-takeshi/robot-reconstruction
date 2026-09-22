# main-front 重複排除済みフロンティアのモデル重複拡張（M3-02Y）

Issue #63 は、既存の一意な 10 fps 候補だけで、#61 の二つのフロンティア再構成に共通登録される画像を増やせるかを検証した。canonical selection、v3 の補助入力、seed `20260921`、GPU SIFT の exhaustive matching、incremental mapper、`SIMPLE_RADIAL`、shared intrinsics、COLMAP 4.0.1 は維持した。動画の再抽出、パラメータ変更、global/sequential mapper、model merger、後処理 BA、dense reconstruction は実行していない。

## #61 の参照状態

#61 は内容が一意な 123 枚の入力から、114 枚の一意登録画像と 34 / 81 の二つのモデルを再現した。両モデルに共通して登録される画像は canonical の frame39 だけである。frame38 は early 側のみ、frame40 は later 側のみである。v3 入力の SHA-256 は 123 個すべて一意である。

## 候補の再解析

ignored の局所診断は、#61 run-1 の DB とモデル keypoint を読み取り専用で使用し、canonical anchor frame36--41、v3 補助 anchor 19.9 / 21.9 s、ならびに `20.0 < t < 22.0 s` を満たす未使用の非 canonical 候補 15 枚を対象にした。検証済み edge は 194 本である。associated keypoint 数と一意 Point3D 数は分けて記録し、early/later の Point3D ID は比較・統合していない。

| candidate t | early associated / 一意 Point3D | later associated / 一意 Point3D |
| ---: | ---: | ---: |
| 20.1 | 233 / 127 | 1 / 1 |
| 20.2 | 176 / 86 | 3 / 3 |
| 20.3 | 97 / 60 | 1 / 1 |
| 20.4 | 125 / 67 | 4 / 4 |
| 20.6 | 207 / 96 | 36 / 29 |
| 20.7 | 236 / 101 | 36 / 29 |
| 20.8 | 203 / 90 | 31 / 28 |
| 20.9 | 187 / 87 | 58 / 39 |
| 21.1 | 155 / 75 | 98 / 65 |
| 21.2 | 158 / 74 | 176 / 84 |
| 21.3 | 92 / 54 | 175 / 90 |
| 21.4 | 49 / 39 | 244 / 124 |
| 21.6 | 25 / 21 | 402 / 177 |
| 21.7 | 27 / 25 | 618 / 247 |
| 21.8 | 15 / 15 | 512 / 217 |

## frame38 / frame40 の診断と最小拡張

frame38 は later-model support を持つ候補へ、frame40 は early-model support を持つ候補へ接続できる。registered-side image 上で直接 Point3D association を測定したため、#61 の later モデルに属さない frame38 と early モデルに属さない frame40 自体には、反対側モデルの Point3D ID は存在しない。

選択した小規模集合は 21.1 s と 21.3 s の二枚であり、hash は [`configs/main-front-frontier-chain-v4.json`](../configs/main-front-frontier-chain-v4.json) に記録した。いずれも v3 入力および相互に対して内容一意である。21.1 s 単独にも両側 support はあるが、単独入力はこの Issue では実行していないため、二枚が数学的に最小であるとは主張しない。

| candidate | 選択根拠 |
| --- | --- |
| 21.1 s | early 75 / later 65 一意 Point3D。frame38 ↔ candidate は raw 831 / verified 735 / config 3、candidate ↔ frame39 は 1,122 / 1,023 / config 3、candidate ↔ frame40 は 164 / 63 / config 3。 |
| 21.3 s | early 54 / later 90 一意 Point3D。frame38 ↔ candidate は raw 194 / verified 111 / config 3、candidate ↔ frame39 は 1,032 / 943 / config 3、candidate ↔ frame40 は 288 / 198 / config 3。 |

候補相互の edge は raw 557 / verified 450 / config 3 である。21.1 s はより均衡した early endpoint、21.3 s はより強い later endpoint を与える。この二枚を、追加 mapper variant を避けて一回だけ実行するための小規模拡張として選択した。

## Controlled ablation と再現性

固定入力は v3 の 123 枚に 21.1 / 21.3 s を加えた、内容一意な 125 枚である。両 run は SHA-256 一意性 125/125 を満たしたが、sparse structure は実質的に異なった。

| 指標 | run 1 | run 2 |
| --- | ---: | ---: |
| 一意登録画像 | 115/125 | 116/125 |
| canonical / supplementary の一意登録画像 | 110 / 5 | 111 / 5 |
| モデル登録数 | 155 (40 / 48 / 67) | 132 (16 / 116) |
| モデル数 | 3 | 2 |
| 最大モデル | 67 | 116 |

run 1 の model0/model1 の正確な共通集合は、`frame_000005_t000019_900000.jpg`、`frame_000017_t000021_100000.jpg`、`frame_000019_t000011_000000.jpg`、`frame_000019_t000021_300000.jpg`、canonical frame20--27、`frame_000025_t000021_900000.jpg`、canonical frame36--42 である（計 20 枚）。この中には frame38 / frame39 / frame40 と補助画像 4 枚（19.9 / 21.1 / 21.3 / 21.9 s）が含まれる。また model1/model2 には canonical frame47--66 の別の 20 枚重複がある。run 2 の model0/model1 の正確な共通集合は canonical frame1--16 の 16 枚だけで、フロンティアとは無関係である。run 2 では frame38 / frame39 / frame40 はすべて model1 のみである。全モデルの正確な membership は各 ignored `run-summary.json` に記録した。

したがって run 1 のフロンティア重複増加は再現しなかった。局所の pairwise evidence 自体は実測されたが、固定 seed を設定しても、この tested environment で incremental mapping の structure は決定的ではない。secondary metric は因果判定基準にしない。

| run / model | points | observations | mean track length | reprojection error (px) | focal / radial k |
| --- | ---: | ---: | ---: | ---: | --- |
| run 1 / 0 | 5,898 | 21,170 | 3.589352 | 1.055983 | 3354.882329 / 0.051750355 |
| run 1 / 1 | 7,927 | 26,407 | 3.331273 | 1.080165 | 3364.388077 / -0.054375905 |
| run 1 / 2 | 12,310 | 43,108 | 3.501868 | 1.136160 | 3286.047249 / 0.042800092 |
| run 2 / 0 | 3,167 | 11,750 | 3.710136 | 1.019259 | 3295.519712 / 0.075121043 |
| run 2 / 1 | 18,358 | 65,200 | 3.551585 | 1.117685 | 3297.224749 / 0.041754250 |

全 camera は `SIMPLE_RADIAL`、2160×3840、principal point `(1080, 1920)` を維持した。run 1 の feature/matching/mapper runtime は 1.872545 / 66.163042 / 32.858664 s、run 2 は 1.860913 / 65.349356 / 43.480156 s である。

## 結果と次段階の適格性

**Outcome C**: run 1 / run 2 の structure は不一致であり、この controlled input は再現可能な複数画像フロンティア重複を確立しなかった。

この Issue の根拠だけでは、後続の controlled model-merger 実験は**適格ではない**。run 1 の 20 枚重複は再現性の前提を満たさず、model merger は実行していない。

## 検証

raw video、prepared data、canonical selection、#41、#53、#55、#57、#59、#61 の出力は変更していない。失敗した局所解析の staging 出力は保存し、成功した local/ablation 出力は `results/colmap/main-front/frontier-overlap-v1/` 以下で ignored のままである。両 run の 125 入力内容 hash はすべて一意である。duplicate、backside image、frame28、frame30 は追加していない。
