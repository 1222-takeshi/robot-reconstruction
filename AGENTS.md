# Codex Instructions

Before doing any work:

1. Read PROJECT_CONTEXT.md.
2. Read TASKS.md.
3. Identify the single active task.
4. Inspect only files relevant to that task.
5. State a short plan before making changes.

## Scope control

Work on one task only.

Do not implement future milestones unless explicitly requested.

If useful future work is discovered, add a concise note to TASKS.md instead of
implementing it immediately.

## Implementation

Prefer the smallest correct implementation.

Avoid:

- broad refactors
- unnecessary frameworks
- speculative abstractions
- duplicated logic
- unrelated formatting changes

Do not invent hardware measurements or experimental results.

## Commands

You may:

- edit repository files
- create isolated virtual environments
- run builds and tests
- run targeted diagnostic commands

Before installing a large dependency or changing system-level packages,
explain why it is required.

Do not install NVIDIA Linux display drivers inside WSL.

## Resource use

This machine has an RTX 4070 SUPER with approximately 12 GB VRAM.

For GPU experiments:

- begin with a small workload
- measure VRAM usage
- do not repeatedly run known OOM configurations
- use memory-efficient settings where supported

## Validation

After making changes:

1. Run the smallest relevant validation.
2. Report exactly what was run.
3. Distinguish passed tests from tests not run.
4. Show a concise git diff summary.

Do not claim hardware or reconstruction validation unless it was actually run.

## Output style

Keep responses concise.

Do not repeat project background already documented in PROJECT_CONTEXT.md.

For long command output, summarize the relevant lines rather than copying the
entire log.
