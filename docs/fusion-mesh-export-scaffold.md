# Synthetic mesh transform and export scaffold

## 目的

Prepare generic, behavior-tested utilities for a later Fusion 360 mesh export
without implying that any current reconstruction is geometrically accepted or
has known physical scale.

## Scope and limitations

`scripts/export_mesh_utils.py` provides a caller-supplied proper rotation from
source coordinates to target coordinates, an explicit positive scalar, and
small triangular OBJ/ASCII STL writers. The target vehicle convention is
`+X` forward, `+Y` left, `+Z` up. The utilities never infer an orientation or
physical unit. A scale factor of `1.0` preserves the source's arbitrary scale;
millimeters must not be assigned until physical measurements are available.

Tests use only synthetic vertices and faces in temporary directories. They do
not load robot images, Capture A/B, COLMAP, GLUEMAP, MapAnything, or any
reconstruction artifact. Writes resolving inside the protected raw Capture
directories are refused, including through symlinks.

This is only a tooling scaffold. It does not create or approve a robot mesh,
perform mesh simplification, validate CAD accuracy, or unblock final M8. Final
export still awaits an accepted candidate and physical scale.
