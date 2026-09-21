# Tasks

Only one task should be active at a time.

## M0 - Repository foundation

### M0-01 Repository scaffold

Status: TODO

Create the minimum repository structure and documentation required for
reproducible reconstruction experiments.

Acceptance criteria:

- PROJECT_CONTEXT.md exists
- AGENTS.md exists
- CLAUDE.md exists
- .gitignore exists
- dataset/result directories are defined
- no reconstruction framework installed yet

---

## M1 - Dataset pipeline

### M1-01 Define dataset structure

Status: DONE (#3)

Define directories for:

- raw images
- derived/resized images
- masks
- calibration
- known dimensions

Raw images must never be overwritten.

### M1-02 Image preprocessing

Status: DONE (#6)

Implement reproducible video-to-frame extraction and image validation.

Record:

- source and output image dimensions
- extraction timestamps and parameters
- metadata stripping

### M1-03 Prepare reconstruction frame sets

Status: DONE (#8)

Determine conservative static-object intervals for the two real video capture
sessions and generate independent photogrammetry input frame sets using the
M1-02 extraction pipeline.

### M1-04 Frame quality analysis

Status: DONE (#12)

Measure non-destructive, lightweight quality and neighboring-frame redundancy
metrics for the prepared front and backside photogrammetry sessions.

### M1-05 Visual review preparation and selection manifest

Status: DONE (#14, #16, #18)

Generate human-review contact sheets and add a separate reproducible selection
manifest mechanism without automatically selecting or deleting frames.

---

## M2 - Scaniverse baseline

### M2-01 Import existing baseline

Status: TODO

Store metadata describing the existing Scaniverse reconstruction.

Do not commit unnecessarily large binary assets.

### M2-02 Baseline evaluation

Status: TODO

Measure known dimensions when ground-truth measurements become available.

---

## M3 - COLMAP baseline

### M3-01 Install COLMAP environment

Status: DONE (#29)

Establish a reproducible COLMAP installation suitable for WSL2 and RTX 4070
SUPER.

### M3-02 Sparse reconstruction

Status: DONE (#31)

Run SfM and record:

- registered images
- reprojection error
- sparse point count
- runtime

### M3-02D Diagnose main-front sparse components

Status: DONE (#33)

Analyze the existing `sparse-v1` sub-model overlap and camera solutions, and
attempt only evidence-supported official model merging without changing the baseline.

### M3-02G Diagnose main-front view graph and global SfM

Status: DONE (#35)

Measure geometrically verified graph connectivity and run one calibrated global
SfM experiment on a copied baseline database when the graph supports it.

### M3-02S Diagnose main-front temporal matches and sequential SfM

Status: DONE (#37)

Measure temporal continuity from the exhaustive baseline's geometrically
verified matches, then run exactly one isolated sequential-matching plus
incremental-mapper experiment reusing its SIFT features.

### M3-02B Ablate rejected main-front bridge frame 30

Status: DONE (#39)

Test only whether rejected frame 30 changes main-front exhaustive incremental
SfM connectivity, without changing the canonical selection.

### M3-03 Dense reconstruction

Status: TODO

Generate a dense point cloud and mesh.

---

## M4 - GLUEMAP

### M4-01 Install GLUEMAP

Status: TODO

Use an isolated environment.

Start with Pi3 unless measured evidence supports another backbone.

### M4-02 Reconstruction

Status: TODO

Produce a reconstruction compatible with the common evaluation pipeline.

---

## M5 - MapAnything

### M5-01 Install MapAnything

Status: TODO

Use an isolated environment.

### M5-02 VRAM profiling

Status: TODO

Measure feasible image/view counts on the RTX 4070 SUPER.

Stop before repeated OOM configurations.

### M5-03 Reconstruction

Status: TODO

Export results into the common evaluation format.

---

## M6 - Optional masking

### M6-01 Evaluate need for SAM

Status: TODO

Only perform this task if previous reconstructions indicate that object masking
may improve geometry.

---

## M7 - Evaluation

### M7-01 Common metrics

Status: TODO

Compare all candidates using common measurable metrics.

### M7-02 Geometry validation

Status: BLOCKED

Blocked until physical reference dimensions are measured.

---

## M8 - Fusion export

### M8-01 Mesh cleanup

Status: TODO

Produce:

- archival mesh
- cleaned mesh
- lightweight reference mesh

### M8-02 Coordinate and scale normalization

Status: BLOCKED

Blocked until reliable physical scale is available.

### M8-03 Fusion 360 export

Status: TODO

Export OBJ/STL with:

- X forward
- Y left
- Z up
- millimeter scale
