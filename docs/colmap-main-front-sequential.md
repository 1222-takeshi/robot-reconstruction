# main-front 時系列match連続性 / sequential SfM 診断（M3-02S）

Issue #37 は、main-front のfragmentationが時系列特徴接続の弱さによるものか、exhaustive matching / incremental SfM構成によるものかを切り分けるために実施した。COLMAP 4.0.1（commit `17cb850`、CUDA build）の実CLI helpを確認後、`SequentialMatching.overlap=10`、`quadratic_overlap=1`、`loop_detection=0`を明示したsequential matcherを一度だけ実行した。dense reconstruction、SIFT抽出、camera model変更、パラメータ再調整は実行していない。

## 時系列 verified-match 連続性

baseline `sparse-v1/database.db` はread-only URIで解析した。各offsetはmanifestの`keep`画像の時系列順であり、`two_view_geometries.rows > 0`だけをverified pairとした。`results/colmap/main-front/sequential-v1/temporal-continuity.json` は全pairについてimage name、timestamp、offset、実frame番号差、inlier数、configurationを保存する。未検証pairのinlier/configurationは`null`であり、raw `matches`だけから判定していない。

| offset | pair数 | verified | min | median | mean | max | zero/unverified |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| +1 | 119 | 118 | 25 | 285.0 | 524.483051 | 3,159 | 1 |
| +2 | 118 | 108 | 15 | 120.5 | 221.425926 | 2,836 | 10 |
| +3 | 117 | 85 | 16 | 59.0 | 112.670588 | 1,032 | 32 |
| +5 | 115 | 52 | 15 | 33.5 | 46.076923 | 200 | 63 |

`+1`で唯一未検証なのは16.0 sのframe 29から17.0 sのframe 31（reject 28/30を除くため実frame差2）である。同じ始点から`+2/+3/+5`にverified pairがある「+1欠落だが長距離あり」の境界は0件だった。便宜的な「bad」閾値は導入していない。最小の+1=25（36.5--37.0 s）には+2=17、+3=18があり、次の+1=26（17.5--18.0 s）には+2=15がある。19.5--20.0 sの+1=26は+2=20、+3=19、+5=19である。これは「最弱の実測+1にも長距離verified matchが残る」観測であり、閾値判定ではない。

| 始点時刻範囲 | +1 verified/全 | +1 min--max | +2 verified/全 | +3 verified/全 | +5 verified/全 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 17.0--23.5 s | 14/14 | 26--277 | 12/14 | 3/14 | 1/14 |
| 36.5 s | 1/1 | 25--25 | 1/1 | 1/1 | 0/1 |
| 55.0 s | 1/1 | 104--104 | 1/1 | 1/1 | 0/1 |
| 58.0--62.5 s | 9/9 | 54--147 | 5/8 | 0/7 | 0/5 |

隣接frameはほぼ連続する一方、17.0--23.5 sと58.0 s以降では2--5 frameの持続的な幾何接続が減少する。36.5 sも+1=25、+2=17、+3=18で局所的に低い。これは測定結果であり、撮影条件の未測定原因を断定しない。

## sequential 実験

baseline DBはSQLite backup APIでコピー後、transaction内で`matches`と`two_view_geometries`だけを削除した。SIFTを再抽出せず、exhaustive verified matchesの混入を防いだ。

| table | reset前 | reset後 |
| --- | ---: | ---: |
| cameras / images / keypoints / descriptors | 1 / 120 / 120 / 120 | 1 / 120 / 120 / 120 |
| matches / two_view_geometries | 7,140 / 7,140 | 0 / 0 |

完全なcommand配列は`run-summary.json`に保存した。主要設定は`--FeatureMatching.use_gpu 1 --SequentialMatching.overlap 10 --SequentialMatching.quadratic_overlap 1 --SequentialMatching.loop_detection 0`、mapperはbaselineと同じ`SIMPLE_RADIAL`、session内共有camera、focal/extra parameter refine、principal point固定である。120 keep画像だけを同一順でsymlink stagingし、reject 28/30とbackside画像はない。

### Sequential match graph

- verified edges: 332
- connected components: 1
- component sizes: 120

### Sequential sparse result

Outcome: **C**。graphは単一連結だがincremental mapperは3モデルに分断した。登録coverageは96から98画像へ2枚改善しただけで、最大modelは56から43へ低下した。

- selected images: 120
- unique registered images: 98/120 (81.7%)、model間overlap 0
- sparse models / sizes: 3 / 29, 26, 43（largest 43）
- matching runtime: 4.260860 s、mapper runtime: 11.060203 s

| model | points | observations | track length | reprojection | final intrinsics (`SIMPLE_RADIAL`, 2160×3840) |
| --- | ---: | ---: | ---: | ---: | --- |
| 0 | 4,319 | 15,668 | 3.627692 | 1.067017 px | f=3354.899069, cx=1080, cy=1920, k=0.062963374 |
| 1 | 5,006 | 16,655 | 3.327008 | 1.081275 px | f=3360.035902, cx=1080, cy=1920, k=-0.058209200 |
| 2 | 5,860 | 20,854 | 3.558703 | 1.104347 px | f=3328.229337, cx=1080, cy=1920, k=0.050282469 |

untracked PLYは各modelの`sparse/{0,1,2}/sparse.ply`にexportした。

## 比較

| metric | Exhaustive + incremental | Calibrated global SfM | Sequential + incremental |
| --- | --- | --- | --- |
| registered coverage | 96/120 (80.0%) | 52/120 (43.3%) | 98/120 (81.7%) |
| model count / largest | 3 / 56 | 1 / 52 | 3 / 43 |
| sparse points | 4,767 / 4,490 / 6,044 | 7,584 | 4,319 / 5,006 / 5,860 |
| reprojection error | 1.070946 / 1.090851 / 1.122347 px | 0.000439 px | 1.067017 / 1.081275 / 1.104347 px |
| focal px | 3343.994 / 4880.268 / 3270.345 | 3260.039 | 3354.899 / 3360.036 / 3328.229 |
| radial k | 0.059741 / -0.043812 / 0.054631 | 0.017368 | 0.062963 / -0.058209 / 0.050282 |
| principal point px | (1080, 1920) / 同左 / 同左 | (1080, 1920) | (1080, 1920) / 同左 / 同左 |

globalの単一modelと低errorはcoverage 43.3%かつbaseline model 0を回収しないため、より良い結果とは扱わない。sequentialはfocalのばらつきがexhaustiveより小さいが、radialはmodel 1だけ符号が逆で物理校正の妥当性は未検証である。今回の測定は、隣接frameの接続だけではfragmentationを解消できず、時間をまたぐverified connectivityの弱さが残ることを示す。これを撮影画像の唯一の原因、またはincremental initializationが無関係であることと断定する根拠はない。

## Validation / 再現

- `sparse-v1`の通常file 43件と`global-v1`の通常file 28件のSHA-256を実験前後で比較し、全件一致した。再現ランナーはregular fileに加えsymlink target文字列もhash対象にする。
- baseline/global/sequentialの各`selected-images`も、baseline時に記録した同一source SHA-256とmanifestに対して再検証し、全てPASSした。
- manifest/symlink target/source hash検証で120 keep画像のみを確認した。prepared images、baseline DB、既存sparse/global outputは書き込んでいない。
- `results/**`によりGit ignoreであることを`git check-ignore -v`で確認した。既存output pathでは失敗する。

```bash
.venv-m3-02/bin/python -m scripts.run_colmap_main_front_sequential \
  --baseline-database results/colmap/main-front/sparse-v1/database.db \
  --global-result-dir results/colmap/main-front/global-v1 \
  --session-dir datasets/prepared/main-front/photogrammetry-v1 \
  --selection configs/selections/main-front-v1.json \
  --result-dir results/colmap/main-front/sequential-v1 \
  --colmap "$HOME/.local/opt/colmap-4.0.1/install/bin/colmap"
```

stop ruleにより、この後のoverlap tuning、SIFT/camera変更、rejected/backside追加、mask、dense reconstruction、recaptureは実行しない。
