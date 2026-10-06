# M10-08 ARKit-pose-conditioned MapAnything — Outcome C

## 目的

M10-06で失敗したRGB-only MapAnything Apacheに、外部計測済みARKit metric camera
poseだけを追加する。camera pose / pose scale推定の失敗がgeometry破綻の主因だったかを、
paired ablationとして検証する。

## 結論

#140の科学的Outcomeは **C**。A/Bとも数値Gate 2とblind Gate 2 / Gate 4がFAILした。
数値上のpose・scaleはM10-06から大きく改善したが、denseなgeometryは単一のrobot bodyとして
整合しなかった。凍結した解釈ruleにより、H1は支持しない。
「pose推定は問題の一部だったが、metric ARKit poseだけではgeometryは修復されない」と結論する。
自動tuningや追加rerunは行わない。#126は継続する。

## Paired ablationの範囲

- 変更点: `camera_poses`（absent → frozen ARKit metric c2w @ diag(1,−1,−1,1)）、
  `ignore_pose_inputs` / `ignore_pose_scale_inputs`（True → False）、scale class。
  `is_metric_scale`はどちらのlaneでもmodelから見てTrue（M10-06は公式default）。
- 不変: source commit、checkpoint、DINOv2、環境、preprocessing、32 frames/順序、
  memory-efficient/minibatch1/bf16/seed、mask/edge/confidence policy、candidate構築、
  evaluator/baseline/ROI、blind rubric。全比較は
  [paired-invariants.json](paired-invariants.json)（機械生成、testで固定）。
- 提供しない: intrinsics、ray_directions、depth、LiDAR、TSDF、外部scale fit。
- Claimの範囲: orientation、translation、metric translation scaleの複合効果。
  pose精度とpose scale priorの寄与は分離していない。

## Source-level semantics（観察）

pinned `3d10cf7a` を直接読んで確認した（行参照はprotocolの`source_audit`）。

- `camera_poses`単独の入力は有効。view 0のposeは必須。
- 入力poseはmodel内部でview 0基準に変換され、平均ノルムで正規化される。
  metricのノルムは`is_metric_scale=True`のときだけlog-scale encoderで入力される。
- 出力poseはpose headの予測値で、入力のコピーではない（view-0 frame → `CANDIDATE_LOCAL`）。
- `metric_scaling_factor`はforward内でpoints/depth/cam_transに適用済み。adapterは再適用しない。
- M10-06のimages-only modeからdeterministic modeへ切り替わるが、ray/depth branchは
  両laneともゼロ入力×mask 0。追加される非ゼロ特徴はpose特徴だけ。
- Scale class: `METRIC_PRIOR_ASSISTED`（metric情報は外部ARKit translation由来）。

凍結前に独立read-onlyレビューを実施した（BLOCKING0/IMPORTANT0、MINOR6は凍結前に対応）。
内容は[review-prefreeze.json](review-prefreeze.json)。

## Protocolと実行

Protocol precommit `cf40804`、SHA-256 `fb17689e…b8712e`。
環境はM10-06と同一（Python 3.12.3、100 package versions一致、torch 2.14.0+cu130）。
Quality-blindなsmokeは1回だけ実行した（capture-a/32）。結果はSUCCESSで、
reserved 7.814 GiB、total 9470 MiB（上限10 GiB / 11776 MiB以内）。
Canonical runはA primary → A rerun → B primary → B rerunの4回のみ。
詳細は[execution.json](execution.json)。

## 結果（measured）

| 指標 | A M10-06 | A M10-08 | B M10-06 | B M10-08 |
| --- | ---: | ---: | ---: | ---: |
| Pose RMS m | 2.122387 | 0.056901 | 2.097161 | 0.069803 |
| Rotation residual median deg | 5.3736 | 3.1833 | 5.2186 | 2.4494 |
| Scale-free fitted scale | 0.134931 | 1.183863 | 0.131978 | 1.257146 |
| Registered / input views | 32/32 | 32/32 | 32/32 | 32/32 |
| Sector coverage | 0.907407 | 1.0 | 0.856481 | 0.967593 |
| Largest component | 0.792144 | 0.995318 | 0.630309 | 0.998064 |
| Isolated voxel fraction | 0.251431 | 0.005936 | 0.278972 | 0.005959 |
| Learned metric_scaling_factor | 1.700972 | 0.347234 | 1.623474 | 0.343593 |
| Inference s | 6.1785 | 6.3260 | 6.1377 | 6.2009 |
| Peak reserved GiB / total MiB | 7.814 / 8836 | 7.814 / 9470 | 7.814 / 8836 | 7.814 / 9470 |

M10-06の値は不変のM10-06 result/run logから読んだもので、再計算していない
（renderのhashも凍結値と一致）。M10-06のROI指標はscaleが大きく外れた状態で配置された値なので、
M10-08とのROI coverage・component指標の差は、主にscale補正の効果として読む必要がある。

## Gate

| Gate | Capture A | Capture B |
| --- | --- | --- |
| 1 | PASS（546 artifacts byte-identical） | PASS（同） |
| 2 | FAIL（数値FAIL: RMS 0.0569 m, scale 1.184 / blind FAIL） | FAIL（数値FAIL: RMS 0.0698 m, scale 1.257 / blind FAIL） |
| 3 | NUMERIC_CRITERION_MET（Gate2 FAIL後は主張に昇格しない） | NUMERIC_CRITERION_MET（同） |
| 4 | FAIL（blind） | FAIL（blind） |
| 5 | N/A: no mesh | N/A: no mesh |

契約上の非対称性に注意する。ARKit poseを使うlaneでは、pose残差が構造的に小さく出やすい。
このためGate 2の数値改善だけを、geometryが修復された根拠にはしない。
詳細は[final-gates.json](final-gates.json)。

## Blind paired review

各Captureで4候補（M10-08、M10-06、M10-02 full L0、M10-02 full L1）を匿名化した。
reviewerにはpose条件付けの有無もablationの存在も伝えていない。
Sheetのhash、nonce付きmapping hash、promptは`1c39946`で、verdictは`6bb4524`でcommitし、
その後にmappingを開示した。

- M10-08（A04/B04）: Gate2 FAIL / Gate4 FAIL。中央にbodyらしい集積は残るが、
  交差・並走するghost状の面と長い線状成分が広がり、wheel/chassisの分離を追えない。
- M10-06（A03/B02）: Gate2 FAIL / Gate4 FAIL。散乱型のsmear。
- 相対比較: coherenceとwheel/chassis分離ではA/BともM10-08 > M10-06。
  duplication/smearとisolated streaksは、両者とも最下位群で同順位
  （見た目の失敗の型はscatter型からghost-surface型に変わった）。
- 交絡: M10-06のrenderは、scale-free scale約0.13（約7.5倍のずれ）のままrigid配置された結果で、
  ROI内の点はA 7446 / B 5196しかない（M10-08は約93万〜118万点）。このため、blindの相対順位と
  失敗の型の変化も、主にscale補正の効果である可能性がある。pose条件付けがdenseな形状自体を
  改善した証拠としては読まない。Outcome Cの判定（M10-08単独のGate FAIL）には影響しない。
- L0/L1はcontextとしてのみ扱う（B L0 Gate4 INCONCLUSIVE。B L0のcoverage過大評価caveatは継続）。

詳細は[blind-review.json](blind-review.json)と[blind-verdict-anonymous.json](blind-verdict-anonymous.json)。

## M10-06 → M10-08 delta と仮説評価

- 観察（measured）: pose RMSは約37分の1から30分の1に、scale誤差は約87%から18〜26%に縮んだ。
  largest componentは0.99以上になり、isolated voxel fractionは約42〜47分の1になった。
  Kabsch配置後のrotation residual中央値は2.4〜3.2°（M10-06は5.2〜5.4°）。
  これは入力poseとの直接比較ではなく、camera centreで配置した後の残差である。
  ROI指標とblindの順位はscaleの交絡を含む（上記）。
  学習済みmetric_scaling_factorは約1.7から約0.35に変わった。
  runtimeとreserved VRAMはほぼ同じだった。
- Blind: coherenceの順位は上がったが、両CaptureともGate2/4 FAILのまま。
- 評価: 凍結ruleにより、H1は支持しない。pose/scale推定は問題の一部だったが、修復には足りない。
- 仮説（未検証）: 出力poseのscaleが1から外れ、回転残差も残っていることから、
  view間でdepthとposeの予測が一致しないことが、
  ghost状の重複面を生んでいる可能性がある。dense depth予測、解像度（392×518）、
  学習domainとのずれ、細く対称な構造も候補として残る。

## 限界

- 32 viewsの単一frozen laneの結果。物理寸法の精度やmodel全般の能力は検証していない。
- ARKit poseは検証済みのreferenceだが、ground truthではない。
- Blindでは同じmodel familyとして見分けられた可能性がある（どちらがpose付きかは非開示）。
- Fusion内部のdtypeは直接計測していない（出力dtypeはfloat32と記録済み）。
- ray/depth branchがゼロ×maskで等価という点はsource監査に基づく。実行時には計測していない。
- 匿名codeは`secrets.SystemRandom`でcaptureごとにshuffleした。M10-08が両captureで04番になったのは
  偶然（確率1/16）で、seedは使っていない。
- adapterのMINOR 2件（受領記録が5件以上あるとIndexErrorで拒否される点、失敗記録がout側にだけ残る点）は、
  実行の拒否・保存には影響しない。実行に使ったadapterのhashを保つため修正していない。
- COLMAP（M10-07）は64 views・native解像度、learned laneは32 views・downsampledで条件が異なる。
  M10-08とM10-07を同じ条件の比較として読まない。meshは作っていない。

## 次の一手（1つだけ、開始しない）

凍結ruleのB/C分岐に従い、**MapAnything + ARKit pose + ARKit depth** を
別Issue・別protocolのsensor-conditioned laneとして凍結・評価することを推奨する。

## Artifact safety

RGB、native tensors、point clouds、renders、checkpoint、private mappingはGit管理外
（`results/m10/mapanything-arkit-pose-m10-08/`）。Gitで管理するのはprotocol、adapter、
tests、compact metrics、hashes、review evidence、docsのみ。
