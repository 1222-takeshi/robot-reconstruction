# Robot Reconstruction

Japanese: [docs/README.ja.md](docs/README.ja.md)

This project builds a 3D reference model of a small differential-drive robot
from measurements of the physical machine. The current workflow uses Blender
and its Python API (`bpy`) to generate geometry in background mode. The model
supports the design of jigs and additional parts. Use physical measurements
for mating dimensions.

## Build the robot base

From the repository root, run the maintained base-model script with Blender
4.0.2 on your PATH.

```sh
blender --background --python-exit-code 1 \
  --python scripts/m17_model/build_robot_base.py -- --out-dir out
```

The script writes STL and OBJ exports and renders isometric, top, and side
views. The [physical measurement notes](docs/m16-02-results/README.md)
document the reference dimensions.

## Earlier reconstruction experiments

The repository also contains scripts and notes from image and depth
reconstruction experiments using iPhone RGB and ARKit LiDAR captures. See
the [roadmap](docs/roadmap.md) for the capture, reconstruction, evaluation,
and CAD export work. Historical experiment configs that use `~/` expect the
corresponding dependencies under the current user's home directory.

## License

[MIT](LICENSE)
