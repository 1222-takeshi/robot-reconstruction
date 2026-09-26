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
| M4 | #46 GLUEMAP | alternative reconstruction candidate | Backlog; may proceed in parallel |
| M5 | #47 MapAnything | memory-bounded alternative candidate | Backlog; may proceed in parallel |
| M6 | #48 Optional masking | evidence-based masking evaluation | Conditional; remain Backlog absent candidate evidence |
| M7 | #49 Evaluation | common scale-free metrics and geometry validation | Backlog; common metrics may proceed before physical measurements |
| M8 | #50 Fusion export | CAD-reference mesh output | Backlog; awaits an accepted reconstruction and physical scale |

Current M3 position: #83 is complete. The deterministic R116 is 116/125
registered, but remains geometrically inconsistent, is not promoted, and is
not dense-eligible. The next M3 step is to localize the exact mapper/refinement
event that changes frame79 support between its failed and successful
registration attempts. M2/M7 scale-free evaluation and the M4/M5 alternative
candidate lanes can proceed independently; metric accuracy still requires
physical measurements, and final M8 export awaits an accepted candidate and
known scale.
