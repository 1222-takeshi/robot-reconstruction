# M7: MapAnything per-view GLB depth-aware mapping diagnostic

Issue #110 isolates the mapping layer that limited #108 front/back
registration. It tests whether the already verified cross-capture feature
pixels can be mapped more deterministically to each candidate's own visible
per-view GLB surface. It does not estimate Sim(3), align candidates, rerun
MapAnything, or establish physical accuracy.

## Source evidence and provenance

Primary evidence is the 118 Fundamental-matrix inliers in the 12 #108 image-pair
groups that passed its minimum-eight-inlier gate. The other 28 fitted-model
inliers remain excluded. #108 did not preserve raw coordinates/inlier
identities for all 118 matches, so this Issue deterministically regenerated
feature matches using the merged #109 runner, OpenCV 4.10.0, one thread, and
the recorded SIFT / mutual-ratio / USAC_MAGSAC protocol. It reproduced:

- 256 processed image pairs, 185,216 directed KNN query entries, 922 mutual
  ratio matches, and 146 fitted Fundamental-model inliers;
- exactly 118 accepted inliers in the same 12 groups, with the same per-group
  counts;
- normalized Fundamental matrices within the precommitted `1e-6`
  Frobenius-difference tolerance;
- the #108 approximate-mapping gate: 54 bilateral mappings, 46 deduplicated
  Point3D pairs, 41 unique front / 43 unique backside Point3D IDs, and
  ambiguity within one processed-image pixel for 41/54 front and 23/54
  backside mappings.

This is an exact recorded-protocol/count/group/F-matrix gate, not recovery of
the original 118 feature identities. The original match sidecar was absent;
the new feature coordinates are deterministic regenerated evidence and are
labelled that way in the ignored output.

The three canonical #108 JSON hashes, both candidate input/M7 manifests,
processed and selected source images, GLBs, exported COLMAP files, Capture B
DB/WAL/current SHM filesystem hashes, and the #73 sparse five-file hashes are
recorded in the ignored `precommit.json` and `report.json`. Before/after
snapshots match. Raw Capture A/B SQLite was never opened.

## Exporter and camera semantics

The pinned MapAnything source is commit
`3d10cf7a3016fc0f9bb13a071ee66c47b10be0d9`. Its exporter constructs each
per-view mesh from a dense per-pixel pointmap with adjacent-pixel triangle
topology. It removes masked, unreferenced vertices and does not decimate, but
the saved GLB discards pixel indices and has no UVs or camera nodes. Vertex
colors originate from the corresponding processed image. `geometry_i` maps to
the lexically sorted saved image / COLMAP view order.

The corresponding exported COLMAP model supplies the saved PINHOLE camera and
`cam_from_world` pose for each view. The raster is width 294 × height 518
(array shape 518 × 294), with camera parameters `[fx, fy, cx, cy]`. Each GLB
node has the shared proper `Rx(pi)` scene transform. Raycasting applies this
node transform once to the node-local mesh and camera pose; mapped hits are
transformed back once into candidate world coordinates. No axis flip or
`cam_from_world` inversion is applied twice.

Because the GLB does not retain exact pixel-to-vertex identity, the chosen
method is a depth-aware camera ray intersected against only that image's own
per-view mesh. All positive-depth triangle hits are retained, numerical
coincident triangle hits are grouped, and the first visible camera-Z layer is
the mapped point. This is a model-conditioned surface association, not an
exporter-provided exact feature track or physical ground truth.

## Depth-aware mapping results

The full 118-match evidence, per-ray hits, camera/mesh semantics, and
deterministic visual artifacts are in the ignored directory:

`results/mapanything/front-back-depth-mapping-v1/run-v1/`

| Measure | Main-front | Backside |
| --- | ---: | ---: |
| Center-ray hits | 101 / 118 | 109 / 118 |
| No center hit | 17 | 9 |
| Center hits with >1 separated depth layer | 0 | 0 |
| Hit observations stable over all nine local rays | 99 / 101 | 103 / 109 |
| Old and new mappings both available | 72 | 65 |
| New mapping only | 29 | 44 |
| Old mapping only | 14 | 6 |
| Neither | 3 | 3 |

There are 96 bilateral depth-aware matches across all 12 qualifying image-pair
groups; 92 are locally stable on both sides under the fixed center-plus-eight
±0.5-pixel probes. No center ray produced a second separated depth layer.
Triangle multiplicity and separated depth ambiguity were recorded separately;
no multi-depth example occurred in this run. The deterministic high-instability
render therefore shows the largest unstable local-neighborhood case instead
of fabricating a multi-depth example.

For local depth spread (p90–p10 across successful probe rays), normalized by
each candidate's own 1–99% mesh extent, the median / p95 / maximum were
0.000311 / 0.001396 / 0.001700 (front) and 0.000349 / 0.000882 / 0.003117
(back). These are diagnostic spreads in arbitrary candidate units, not
accuracy thresholds.

Among mappings available by both methods, old-to-new location difference
normalized by each candidate's own robust extent had median / p90 / p95 / max
0.0602 / 0.2220 / 0.2401 / 0.3448 (front, 72 observations), and
0.00491 / 0.03174 / 0.04002 / 0.15758 (back, 65 observations). These
differences show that nearest synthetic `Point2D` identity can materially
change the chosen location, especially for the front candidate. No universal
cutoff was applied.

The 96 bilateral mapped observations occupy 37 of the diagnostic 8³ cells in
front candidate coordinates and 34 cells in backside coordinates. Their PCA
standard-deviation ratios are `[1, 0.421, 0.196]` (front) and
`[1, 0.401, 0.162]` (back). They contribute from four front and nine backside
views and all 12 image-pair groups. Exact-coordinate keys after rounding to
`1e-8` candidate units yield 66 front and 77 backside locations; this is only
serialized-coordinate deduplication, not a count of unique physical
landmarks. The candidate frames and units are independent and arbitrary.

## Visual and interpretation limits

Deterministic processed-image overlays, per-view depth maps, 3D point overlays,
and low-ambiguity / highest-local-instability / no-hit / old-new-disagreement
examples are saved under `renders/`. Manual inspection of the examples found
some matched feature locations on the colored work mat/background as well as
on robot surfaces. Therefore stable ray mapping does not by itself prove that
the feature is on the robot or that front and backside points denote the same
physical landmark. This requires independent registration validation.

## Outcome and candidate state

**Outcome A — depth-aware per-view surface mapping materially reduces the
specific nearest-synthetic-Point2D identity ambiguity for a useful portion of
the verified feature set.** The ray method yields 96 bilateral mappings and 92
bilaterally locally stable mappings across 12 image-pair groups, with no
multiple separated center-ray depth layer among successful hits. It also
avoids choosing among multiple sparse Point3D IDs within the old one-pixel
mapping cap.

This does not establish that all 96 pairs are correct cross-capture physical
landmarks, that either candidate has correct geometry, or that their
coordinate systems are alignable. Some features map to background, and no
Sim(3), ICP, alignment, physical dimension, metric accuracy, or Fusion
eligibility was evaluated.

Exactly one next experiment is recommended: **M7: re-estimate front/back
Sim(3) using the frozen depth-aware correspondences**, with independent
held-out image-pair-group validation and explicit background/outlier handling.
Do not execute it as part of Issue #110.
