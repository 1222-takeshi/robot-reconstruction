# Repository-local roadmap snapshot

GitHub Project **Robot Reconstruction Development** is the human-facing
planning source of truth. This file is a concise repository-local snapshot for
AI agents; do not duplicate detailed Project fields, individual item status,
or Issue detail here.

## Hierarchy

```text
GitHub Project
  -> Phase / Epic Parent Issue (M1-M10)
    -> implementation or experiment Sub-Issue
      -> Pull Request
```

Before repository work, identify the relevant Phase / Parent Issue and select
or create one open Sub-Issue. Link it to that Parent Issue, add it to the
Project, and set its Phase, Work type, and Status. Closed Issues must never be
reused for new repository changes.

The table below is a phase-level snapshot only; GitHub Project is authoritative
for individual item state.

## Phase snapshot

| Phase | Parent Issue | Focus | Current state |
| --- | --- | --- | --- |
| M1 | #43 Dataset pipeline | reproducible reconstruction inputs | Done |
| M2 | #44 Scaniverse baseline | Candidate 0 metadata and evaluation | Backlog; blocked on original Scaniverse export and provenance metadata |
| M3 | #45 COLMAP baseline | sparse SfM coherence, then dense reconstruction | In Progress; R116 rejected/dense-ineligible, repair stopped for current capture/recipe |
| M4 | #46 GLUEMAP | alternative reconstruction candidate | In Progress; WSL GPU passthrough verified, new CUDA environment and GPU reconstruction are in #98; preserve CPU reference |
| M5 | #47 MapAnything | memory-bounded alternative candidate | In Progress; WSL GPU passthrough verified, new CUDA environment and profiling are in #99; preserve CPU reference |
| M6 | #48 Optional masking | evidence-based masking evaluation | Conditional; remain Backlog absent candidate evidence |
| M7 | #49 Evaluation | common scale-free metrics and geometry validation | In Progress; common scale-free metrics are available, physical validation awaits user measurements |
| M8 | #50 Fusion export | CAD-reference mesh output | Backlog; awaits an accepted reconstruction and physical scale |
| M9 | #118 iPhone RGB + LiDAR capture | one continuous ARKit metric capture (RGB, depth, confidence, pose, intrinsics) | Done; capture pipeline GO for per-capture reconstruction (#125) |
| M10 | #126 Reconstruction Strategy Bake-off | compare reconstruction strategies on frozen Captures A/B, each capture independently | Done; #127 contract frozen; #129 ARKit LiDAR/TSDF metric baseline (Outcome A; B reference carries a blind gate-4 FAIL) |
| M11 | #146 Metric-anchored classical reconstruction | metricize済みCOLMAP、LiDAR融合は却下 | Done |
| M12 | #151 Physical dimensional validation | 物理寸法検証 | Done; M12-01 Outcome C, M12-02 #158 Outcome B |
| M13 | #154 | 用途レベルの決定 | Done（板の上のマウント設計用参照。L1のまま進める） |
| M14 | #155 | A/Bの位置合わせと融合 | Done（M14-01/02 Outcome D。融合は用途上不要と判断して閉じた） |
| M15 | #156 | メッシュ化（Gate5） | Done（M15-01 Outcome B。Capture A単独、下側は開いた形） |
| M16 | #157 | Fusion 360出力と最終検証 | Done（closed, superseded by M17。M16-01 間引きSTL Outcome A、M16-02 実測スケッチ完了。最終盲検の実測は未実施で、L1の達成は主張しない） |
| M17 | #183 | AI CAD Modeling（Blender主系統）: 実機データからリアルかつ高精度な3Dデータを作り、それに合わせた治具・追加部品を設計する | In Progress（A0: #184 凍結入力パックとルーブリック事前登録、#185 実行経路の検証） |

Roadmap detail: [docs/roadmap.md](docs/roadmap.md).

Current M3 position: #83/#75 established that deterministic R116 is 116/125
registered but geometrically inconsistent, not promoted, and not dense-
eligible. #87 compared existing frame79 attempt/stage artifacts and confirmed
42/17 failed versus 207/131 successful 2D–3D support, but only described the
latest support-observation registration context; the creation/availability
event remains unresolved. Further repair is stopped for this capture/recipe.
M2 is blocked on the original Scaniverse export and provenance metadata. M4/M5
GPU passthrough is confirmed on the RTX 4070 SUPER. Existing CPU reference
environments remain untouched while #98 and #99 create separate CUDA-enabled
environments; smoke, profiling, and reconstruction jobs must be serialized
under the shared heavy-compute lock. M7 common scale-free metrics are
available; metric accuracy still requires physical measurements. Final M8
export awaits an accepted candidate and known scale.
