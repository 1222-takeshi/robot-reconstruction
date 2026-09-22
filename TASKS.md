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
| M2 | #44 Scaniverse baseline | Candidate 0 metadata and evaluation | Backlog |
| M3 | #45 COLMAP baseline | sparse SfM coherence, then dense reconstruction | In Progress |
| M4 | #46 GLUEMAP | alternative reconstruction candidate | Backlog |
| M5 | #47 MapAnything | memory-bounded alternative candidate | Backlog |
| M6 | #48 Optional masking | evidence-based masking evaluation | Backlog |
| M7 | #49 Evaluation | common metrics and geometry validation | Backlog |
| M8 | #50 Fusion export | CAD-reference mesh output | Backlog |

Current M3 position: the controlled baseline (#41), actual partition diagnosis
(#55), frontier-chain experiments (#57, #59), deduplicated reference (#61),
and overlap-extension diagnostic (#63) are complete. #63 did not reproduce a
multi-image frontier overlap, so model merger and dense reconstruction remain
blocked. #65 found identical final mapper-relevant DB state and matching
mapper-only replay structures, but the pre-mapper handoff was not persistently
captured; a future controlled Sub-Issue must capture that handoff before
attributing the #63 divergence to an upstream or mapper stage.
