# Repository-local roadmap snapshot

GitHub Project **Robot Reconstruction Development** is the human-facing
planning source of truth. This file is a concise repository-local snapshot for
AI agents; do not duplicate detailed Project fields, individual item status,
or Issue detail here.

## Hierarchy

```text
GitHub Project
  -> Phase / Epic Parent Issue (M1-M8)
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
| M4 | #46 GLUEMAP | alternative reconstruction candidate | Backlog; isolated CPU setup done, GPU reconstruction blocked on CUDA availability |
| M5 | #47 MapAnything | memory-bounded alternative candidate | Backlog; isolated CPU setup done, GPU profiling/reconstruction blocked on CUDA availability |
| M6 | #48 Optional masking | evidence-based masking evaluation | Conditional; remain Backlog absent candidate evidence |
| M7 | #49 Evaluation | common scale-free metrics and geometry validation | In Progress; common metrics implementation is under PR #94 review, physical validation awaits user measurements |
| M8 | #50 Fusion export | CAD-reference mesh output | Backlog; awaits an accepted reconstruction and physical scale |

Current M3 position: #83/#75 established that deterministic R116 is 116/125
registered but geometrically inconsistent, not promoted, and not dense-
eligible. #87 compared existing frame79 attempt/stage artifacts and confirmed
42/17 failed versus 207/131 successful 2D–3D support, but only described the
latest support-observation registration context; the creation/availability
event remains unresolved. Further repair is stopped for this capture/recipe.
M2 is blocked on the original Scaniverse export and provenance metadata. M4/M5
isolated CPU setup is recorded, but GPU work awaits CUDA availability. M7
common scale-free metrics are under review in PR #94; metric accuracy still
requires physical measurements. Final M8 export awaits an accepted candidate
and known scale.
