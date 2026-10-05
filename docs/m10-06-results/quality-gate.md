# M10-06 final Quality Gate

## 目的

#136の科学条件、実行順序、再現性、失敗の保存、匿名判定、artifact safetyを
確認し、科学的Outcomeと実験完了を区別して記録する。

## 判定

PASS。Scientific Outcome C / experiment Result Success。
A/BともGate 2 FAIL、Gate 4 INCONCLUSIVE。候補の成功とは扱わない。
Protocol、adapter、evaluator、baseline SHAは実行時から同一。
Profilingは16A/B → 32A/B → 64Aの初回SAFETY_LIMITで停止し、64Bは未実行。
Joint-safe tier32をcanonical前に固定し、新規4実行のみ完了。
全482 native/geometry/pose artifactsと10 rendersは各Capture primary/rerunで同一。
Anonymous reviewerはmappingを見る前に6候補のverdictを固定した。

## Validation

実行済み:

```bash
.venv-m10/bin/python -m pytest -q tests/test_m10*.py
.venv-m10/bin/ruff check scripts/m10_mapanything.py tests/test_m10_mapanything.py
.venv-m10/bin/ruff format --check scripts/m10_mapanything.py tests/test_m10_mapanything.py
git diff --check
sha256sum scripts/m10_evaluate.py configs/m10-gate3-baselines-v1.json configs/m10-06-mapanything-apache-v1.json scripts/m10_mapanything.py
```

結果: 84 passed / 5 skipped。Skipはoptional Open3D integrationであり、
MapAnything-focused 22 tests（pinned source semanticsを含む）は全てPASS。
Scoped ruff check / format check、diff check PASS。
Source/environment/checkpointのpreflight、bf16 support、pip checkもPASS。
4 native candidateのschema/evaluator consumption、baseline summarize PASS。
JSON parseとsource evaluator result照合、render hashとmapping commitment照合 PASS。

未実行: repository-root全体pytest、他milestoneのtest/lint、物理寸法/Fusion品質検証。
Known unrelated historical untracked failure:
`results/mapanything/robot-mask-annotation-v1/test_mask_annotation.py:220`
（complete_unreviewed vs incomplete）は今回のPRのregressionに含めない。
今回はtests/test_m10*.pyだけを対象とし、その歴史的failureを再実行していない。

## Independent read-only reviews

| 視点 | Reviewer | BLOCKING | IMPORTANT |
| --- | --- | ---: | ---: |
| Model/geometry/metric-scale | /root/da3_source_precommit | 0 | 0 |
| Fairness/leakage/gates/scope | /root/map_final_fairness | 0 | 0 |
| Reproducibility/license/artifacts | /root/map_runtime_review | 0 | 0 |
| Protocol integrity | /root/map_runtime_review | 0 | 0 |

Protocol-integrity question:
“Were all scientific choices frozen before profiling and canonical inference,
and did resource profiling remain quality-blind?”

Answer: **Yes, based on preserved precommit, identical protocol/adapter hashes,
quality-blind resource-only records, ordered immutable ledger/receipts and the
first-stop/no-retry evidence.**

Fairness reviewのIMPORTANT（summarize errorをREADMEにも明記）は修正後の
再レビューで解消済み。正常なscientific resultに置き換えて隠していない。
Blind geometry reviewerは別agent `/root/anonymous_geometry_136`、method contextを
継承せず匿名12 PNGのみ閲覧。Gate 4の判定保留をそのまま記録した。

## Artifact・license・scope

Checkpoint/RGB/native arrays/points/mesh/rendersのtracked追加なし。
既存evaluator/baseline/raw captures変更なし。旧M5環境は変更なし。
新鮮なisolated envとlocal pinned DINOv2 architectureで実行した。
Code/model/DINOv2 Apache-2.0と依存licenseの製品配布審査は別軸。
GPLv3 plyfile / MPL-2.0 certifi / NVIDIA wheelsとtransitivesの義務確認は未完了。

PRは通常small-PR目安を超えるが、protocol/adapter/tests/provenance/compact
evidenceの1 scientific unitであり、generated lock/evidenceが大きな部分を占める。
独立scope reviewでも分割必須の独立変更なし。無関係なcleanup/refactorなし。

## GitHub / manual Project

PR #137、Closes #136。Quality Gate後にReady / squash merge / branch delete / main sync。
#126はOPENのまま。Project権限不足のため手動:
#136 Phase=M10 / Work type=Experiment / Priority=P0 / Status=Done / Result=Success。
Successは実験完了を意味し、MapAnything候補の成功を意味しない。
