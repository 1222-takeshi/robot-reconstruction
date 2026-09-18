# Reconstruction dataset layout

This directory defines the source data used by reconstruction experiments. It
does not contain experiment outputs or actual image datasets. The layout keeps
original captures separate from anything that can be regenerated.

## Layout

```text
datasets/
├── raw/<capture-id>/
│   └── <original iPhone files>
├── prepared/<capture-id>/<preparation-id>/
│   └── <derived images>
├── masks/<capture-id>/<mask-set-id>/
│   └── <optional masks>
└── metadata/<capture-id>/
    ├── capture.yaml
    ├── calibration.yaml
    └── measurements.yaml

results/<experiment-id>/
└── <reconstruction outputs and run records>
```

The `datasets/raw`, `datasets/prepared`, `datasets/masks`, and
`datasets/metadata` paths are repository-relative. `results/` is a sibling of
`datasets/`, not a dataset source directory.

Git does not track empty directories. Do not add placeholder files solely to
make these directories visible. Create a directory only when the corresponding
capture, derived data, mask set, or metadata exists.

## Directory rules

### `raw/`

Store one capture session below `raw/<capture-id>/`. Copy iPhone files exactly
as captured, including the original filename and file contents. Raw files are
immutable: never resize, recompress, rename, overwrite, or otherwise edit them
in place. If a tool requires a different format or name, create a copy under
`prepared/` and leave the raw file unchanged.

### `prepared/`

Store resized, converted, filtered, or otherwise derived images below a
`<preparation-id>`. Derived files must never be written into `raw/` or replace
another preparation. The preparation identifier should state the relevant
profile or purpose, for example a resolution/profile slug, without relying on
an undocumented default.

### `masks/`

Masks are optional and have their own `<mask-set-id>` below the capture. A mask
must identify the source image it belongs to, normally by retaining the source
stem in its filename. A mask is derived data and must not be stored beside or
over the raw image.

### `metadata/`

Keep small, human-readable metadata below `metadata/<capture-id>/`. Use these
files only when the corresponding information is available; do not fill in
unknown values.

- `capture.yaml`: capture/session identifier and source-image information such
  as relative path, original filename, format, dimensions, and EXIF status.
- `calibration.yaml`: camera calibration information when it is available.
- `measurements.yaml`: known physical measurements and scale references, with
  units and provenance. Unknown dimensions remain absent or explicitly
  unknown; no physical values may be guessed.

The metadata files are intentionally only a minimal documentation-level
schema. M1-01 does not add a metadata processing system.

Example shape, with placeholders rather than measurements:

```yaml
capture_id: <capture-id>
source_images:
  - path: datasets/raw/<capture-id>/<original-filename>
    sha256: <computed-hash>
measurements: []
scale_references: []
calibration: null
```

When metadata refers to a source file, use its repository-relative path and,
where practical, a checksum. Keep the original file as the authoritative
source.

## Experiment inputs and outputs

An experiment reads from one or more explicitly named paths under
`datasets/raw/`, `datasets/prepared/`, or `datasets/masks/`, together with the
relevant capture metadata. It writes all reconstruction outputs under
`results/<experiment-id>/`. Outputs must not be placed inside `datasets/`.

Use an experiment identifier that makes the source capture, input variant,
method, and run attempt distinguishable, for example:
`<capture-id>__<input-set>__<method>__<run-id>`. Method names are labels, not
pre-created method-specific directory trees. A small run record should record
the input paths or checksums, command/parameters, and relevant result notes;
large generated artifacts remain outside Git.

## Naming and tracking policy

- `<capture-id>`, `<preparation-id>`, `<mask-set-id>`, and `<experiment-id>`
  use stable lowercase slugs with hyphens or underscores; do not use spaces.
- Preserve original iPhone filenames under `raw/`. Derived filenames should
  retain the source stem and add an explicit preparation or mask-set suffix.
- Treat `datasets/raw/`, `datasets/prepared/`, `datasets/masks/`, and
  `results/` contents as local or externally stored data. They are ignored by
  Git so photos, masks, databases, meshes, point clouds, and other generated
  artifacts are not accidentally committed.
- Small text metadata and documentation under `metadata/` may be tracked.
  Do not commit actual photos or generated reconstruction artifacts.
- Do not add a guessed calibration, scale, dimension, or other physical
  measurement. Record only measured or otherwise documented values and their
  source.
