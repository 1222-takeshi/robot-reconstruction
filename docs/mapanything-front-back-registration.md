# M7 front/back MapAnything registration diagnosis

Issue #108 evaluates whether the existing main-front and backside
MapAnything 16-view candidates can be aligned by cross-capture evidence. The
source reconstructions are independent arbitrary-scale coordinate systems.
This is a registration-feasibility result, not metric or Fusion validation.

## Candidate provenance and integrity

Source candidates:

- Main-front: #99 / PR #103, internally useful but coverage-incomplete per
  #104 / PR #105.
- Backside: #106 / PR #107, complementary coverage per its Outcome A.

All values below are SHA-256. The candidate input manifests contain the 16
selected-image hashes for each side; the analysis JSON records those hashes and
the hashes of all 32 processed matching images.

| Main-front source | SHA-256 |
| --- | --- |
| input manifest | `e84c2078d49de60bd9f3385d921d712146d595188b2d30884ec7f731daf15157` |
| M7 candidate manifest | `7ab1d83130b33ebfdba08eca58006b5e29a4115c84d742d562708185cba5a019` |
| GLB | `28cfffa43ee59c5f90190992ee82ca6cb7e5110757fe8b789e88533ecc2b38c1` |
| `cameras.bin` | `36936b3893573db613a231c5ca9e9035bf844e6988f006a259571c68a30203cd` |
| `images.bin` | `a0b2664f755f731b53f6e0f34b7dbb548fe30d045ac3642648f8625c9bd7402c` |
| `points3D.bin` | `6d56ab5492b422fe7bc2a0d47419f79fcfa8870c09b26e1b784a17c9f7f0fca6` |
| `points.ply` | `17fc44b9a8a66f3bc6371f399df3c0bcdda85c4322ac89b3c62b93a6e19349f8` |

| Backside source | SHA-256 |
| --- | --- |
| input manifest | `fc7929e083bd975c9c912335327fef466b6554a708355200dd34ef9d1e9f7925` |
| M7 candidate manifest | `d49b3038623c3265aa3536c591352ed2b9be6683c8cc42a0e44938dc6dd9b98e` |
| GLB | `919f2402aed7350a4ad8186a349729748ccef8181bfdaf39932a3849dfe0ef4a` |
| `cameras.bin` | `b7dc96b3e6a37971ef8eecedc755fb6c62f6bcf0d0558332a13575c3b71b4f3b` |
| `images.bin` | `634e0d3c0544895a56710e8874198aa7d38eee341dbb934abe26bcc9f2eab1c8` |
| `points3D.bin` | `04addef2756be7bc5c03cbeb9edc0786abbe63e7f2dbf473696de14f8c8b94a7` |
| `points.ply` | `1e0332bae57e517ccf5c25a3ff5397672b1c74491b1df166db93f4be513903e1` |

The candidate directory membership, 16 registered views per side, camera and
point finiteness, and each listed artifact hash matched provenance before and
after analysis. No candidate artifact was modified.

## Correspondence semantics and image matching

Pinned MapAnything exporter semantics do not provide source feature tracks or
an exact pixel-to-GLB-vertex index. Its exported COLMAP `Point2D` entries are
synthetic projections of the voxel-downsampled global point cloud into each
view. Therefore the only available method used here was an explicitly
approximate nearest synthetic-`Point2D` mapping, not an exact
feature-to-3D observation.

SIFT was run on the saved 294×518 processed candidate images. All 256
cross-capture pairs were tested with bidirectional ratio matching, mutual
intersection, and per-pair seeded USAC_MAGSAC fundamental-matrix verification.
The fixed image-match protocol and seeds are recorded in the ignored
`precommit.json`. Results:

- 185,216 directed KNN query entries; 922 mutual ratio matches.
- 146 Fundamental-matrix model inliers over pairs with a fitted matrix; 118
  were in the 12 pair groups passing the minimum-eight-inlier verification
  rule. The remaining 28 belong to groups explicitly marked below that rule.
- 54 verified image matches mapped on both sides to 2D–3D candidates;
  same-Point3D-pair repeats were deduplicated to 46 pairs across 11 image-pair
  groups, with 41 unique front points and 43 unique backside points.
- 41/54 front mappings and 23/54 backside mappings had multiple distinct
  Point3D candidates within 1 processed-image pixel. Median nearest mapping
  offsets were 0.405 px (front) and 0.589 px (back); the offsets only bound
  image-plane proximity, not depth or visibility correctness.
- Five front Point3D IDs had multiple backside counterparts and three
  backside IDs had multiple front counterparts (maximum multiplicity two).

The support was not confined to a single tiny 3D cell, but each verified image
pair covered only 2–7 of 16 image-grid cells. This broadens the evidence beyond
one tiny patch but does not resolve its uncertain 2D-to-3D identity.

## Sim(3) and held-out validation

The precommitted direction was backside sparse world to main-front sparse
world, `p_front = s R p_back + t`. Estimation used seeded 3-point RANSAC and
Umeyama refitting, 10,000 trials, seed 108, positive scale/proper rotation
only, and an inlier classification radius of 1% of the main-front 1–99%
geometry extent (11.867 arbitrary units; radius 0.1187 arbitrary units). The
threshold is descriptive estimator configuration, not a physical accuracy
criterion.

Pair groups were assigned by the committed SHA-256 four-fold rule. The
primary fold-0 transform used folds 1–3 for fitting and two fold-0 image-pair
groups for held-out evaluation:

- Fit: 37 unique 3D pairs / 9 image-pair groups; RANSAC consensus 6. Consensus
  residual median 0.00362, p95 0.00606 of the main-front robust extent.
- Held out: 9 unique pairs / 2 image-pair groups; residual median 0.196,
  p90 0.245, p95 0.276, maximum 0.307 of that extent.
- Across four precommitted folds, consensus sizes were only 4–6 pairs. Held-out
  medians ranged from 0.091 to 0.196 of the extent. Estimated scales ranged
  from 0.332 to 1.719. Relative to fold 0, maximum scale difference was 4.18,
  rotation difference 154.5°, and translation difference 0.353 normalized
  extent.

Thus a transform can be numerically fit to a small subset, but it does not
generalize to held-out groups and is highly fold-dependent. The fold-0
transform is retained only as a tentative diagnostic for renders; it is not an
accepted registration and must not be used as a merged candidate.

## Mesh, camera, and coverage diagnostics

Mesh comparison was limited to per-view GLB neighborhoods around fold-0
held-out anchors. It used seeded area-weighted triangle-surface sampling, not
whole-mesh ICP and not non-overlapping surfaces. On those limited regions, the
symmetric sampled-surface distance median was 0.0543, p90 0.1495, and p95
0.1570 of the main-front robust extent. The per-direction medians differed
(front→back 0.1453; back→front 0.0525). Only two front per-view nodes and one
backside node contributed; this is supporting diagnostic evidence, not an
independent validation of the transform.

Backside camera centers and `cam_from_world` poses were transformed through
the GLB scene frame and tentative fold-0 Sim(3). Views were sorted by each
candidate manifest's actual timestamp. In the tentative common frame, robust
camera-center extents were 12.13 (front) and 1.65 (back) arbitrary units; the
median consecutive center steps normalized by the front geometry extent were
0.242 (front) and 0.021 (back). These different trajectories are not by
themselves proof of an error because the captures and camera paths differ, but
the tentative alignment does not establish mutually compatible camera
coverage. Per-view centers, rotations, and timestamp steps are in
`camera-consistency.json`.

Six-view deterministic renders are in the ignored `renders/` directory:

- `main-front-only-views.png`
- `transformed-backside-only-views.png`
- `combined-diagnostic-colors-views.png`
- `combined-geometry-only-views.png`

Visual review found limited central overlap and potentially complementary
surfaces, alongside thin/scattered structures. It did not show an unambiguous,
coherent whole-object union. Since the transform fails held-out and stability
checks, apparent visual overlap cannot rescue the registration.

## Outcome and candidate state

**Outcome D — reliable cross-capture 3D↔3D evidence is insufficient to
estimate and validate a defensible Sim(3).** The computed transforms are
unstable and fail held-out evidence, but those failures cannot be separated
from the high ambiguity of nearest synthetic-Point2D mapping. This is not a
claim that the underlying front and backside candidate geometries are
physically contradictory.

- No registration manifest was created.
- No common aligned candidate was accepted.
- Main-front remains `metric-validation-pending / coverage-incomplete`;
  backside remains `metric-validation-pending / complementary-coverage`.
  Neither becomes metric-validated or Fusion-eligible.
- Physical measurements are **not required now**.

Exactly one recommended next experiment: test a bounded, depth-aware
per-view-GLB-to-image mapping for the already selected cross-capture feature
matches (project per-view mesh geometry through its saved camera and measure
pixel/depth ambiguity). Do not estimate another Sim(3) unless that diagnostic
first establishes materially less ambiguous 3D support. This follow-up was
not executed here.

## Artifact safety and execution notes

Capture B was checked by filesystem hashes only; no raw SQLite path was
opened. DB, WAL, current incident SHM, and the #73 R116 sparse five-file set
matched their expected current hashes before/after. The historical SHM byte
identity had already been lost in #75 and was neither reconstructed nor
claimed here. The JSON records `raw_sqlite_opened: false` and unchanged source
hash snapshots.

The first analysis execution reached matching, fitting, and two renders, then
stopped during final report assembly because the collector treated a pycolmap
Point3D object as an XYZ array. Its ignored partial artifacts were preserved.
After correcting that report-only defect, the diagnostic was rerun into a
separate ignored directory. The corrected run completed all 256 pairs. A
subsequent metadata-only correction distinguished all Fundamental-matrix
model inliers from pairs that passed the minimum-inlier verification gate; no
match, 3D pair, Sim(3), residual, or coverage result changed.

Canonical derived results:

`results/mapanything/front-back-registration-v1/recovery-after-summary-fix/`

No GLB, aligned mesh, render, or analysis JSON is tracked.
