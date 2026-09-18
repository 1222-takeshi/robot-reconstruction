# Codex Instructions

## Before any work

1. Read `PROJECT_CONTEXT.md` and `TASKS.md`.
2. Identify the single active task.
3. Inspect only files relevant to that task.
4. State a short plan before making changes.

## Scope

- Work on one Issue/task only; do not implement future milestones.
- Prefer the smallest correct implementation and avoid unrelated cleanup,
  refactoring, formatting, tooling, or documentation changes.
- If useful future work is found, record a concise note in `TASKS.md` without
  implementing it.
- Follow the small-PR and controlled-merge rules in
  `docs/development-workflow.md`.

## Project constraints

- Do not invent hardware measurements or experimental results.
- Preserve raw inputs and keep reconstruction candidates isolated.
- Use isolated environments; do not install packages globally unless
  unavoidable.
- Do not install NVIDIA Linux display drivers inside WSL.
- For GPU work, start small, measure VRAM, and avoid repeated known-OOM runs.

## Validation and reporting

- Run the smallest relevant validation after changes.
- Report exact commands, distinguish passed from not-run checks, and include a
  concise diff summary.
- Do not claim hardware or reconstruction validation that was not run.
- All user-facing reports must be written in Japanese.

The detailed development workflow is defined in
`docs/development-workflow.md`.

## Final Reporting

After completing an Issue, provide the final report in Japanese according to
`docs/development-workflow.md`.

The final report MUST include a `目的` section explaining why the Issue was
needed and what it enables next.
