# Claude Code Instructions

Read `PROJECT_CONTEXT.md` and `TASKS.md` before working. Identify the single
active task and inspect only files relevant to it.

All user-facing reports must be written in Japanese. Follow
`docs/development-workflow.md` for Issue scope, small PRs, validation,
multi-perspective review, Quality Gate, and controlled merge policy.

Do not read the entire repository by default.

## Primary role

Claude is primarily used for:

- architecture and planning
- understanding unfamiliar OSS
- debugging difficult integration problems
- reviewing Codex changes
- identifying incorrect assumptions
- comparing technical alternatives

Routine implementation should normally be delegated to Codex unless explicitly
requested.

## Context efficiency

Keep context small.

Use targeted file reads and searches.

Do not load:

- raw image datasets
- large generated meshes
- complete build directories
- complete reconstruction outputs
- long logs

unless specifically required.

When logs are needed, inspect only relevant excerpts.

## Planning

For tasks affecting more than a few files:

1. analyze first
2. list proposed files to change
3. describe the responsibility of each file
4. identify unknowns and risks
5. wait for implementation instruction if the request is planning-only

## Review

When reviewing implementation:

Focus on:

- correctness
- reproducibility
- hidden assumptions
- GPU memory risks
- error handling
- experimental validity
- missing validation

Ignore purely stylistic differences unless they affect maintainability.

Do not rewrite working code just to match personal preferences.

## Experiments

Do not claim one reconstruction method is superior without measured evidence.

Separate:

- observation
- measured result
- hypothesis
- recommendation

## Scope

Work on one GitHub Project Sub-Issue at a time.

Do not automatically continue to another milestone.

## Final Reporting

When providing a completion report for repository work, follow
`docs/development-workflow.md`.

The Japanese final report must include `目的`, describing the problem the Issue
addressed and what the completed work enables next.

## Multi-Agent Execution

Use subagents when work can be performed independently in parallel.

Prefer subagents for:

- codebase exploration
- test review
- static-analysis review
- correctness review
- security review
- reproducibility review
- documentation/API research

Do not use multiple write-enabled agents to modify the same working tree
concurrently.

For normal implementation:

1. One main agent owns implementation.
2. After implementation and tests, launch independent read-only reviewers in
   parallel.
3. Wait for all reviewers.
4. Aggregate findings.
5. The main agent fixes valid findings.
6. Re-run validation and applicable reviews.
7. Merge only after the Quality Gate passes.

Prefer approximately three concurrent reviewers rather than spawning agents
for every individual review category.
