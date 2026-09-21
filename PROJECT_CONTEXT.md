# Robot Reconstruction Project Context

## Goal

Reconstruct a small differential-drive robot from iPhone images and generate
a geometrically useful reference mesh for Fusion 360.

The primary objective is CAD reference accuracy, not photorealistic rendering.

## Hardware / Environment

Primary compute machine:

- Windows + WSL2
- Ubuntu 24.04
- NVIDIA GeForce RTX 4070 SUPER
- 12 GB VRAM
- CUDA is available from WSL
- Python environments should be isolated per tool

Secondary machine:

- MacBook Pro M5 Pro
- 48 GB unified memory

The NVIDIA/WSL machine is the primary reconstruction machine because most
target OSS tools are CUDA-oriented.

## Input

Primary input will be static images captured using an iPhone.

Target capture:

- approximately 100-150 still images
- robot remains stationary
- camera moves around the robot
- multiple elevation rings
- known physical dimensions or markers for scale validation

Existing Scaniverse reconstruction is available and should be treated as
Candidate 0 / baseline.

## Candidate reconstruction methods

Candidate 0:
- Existing Scaniverse mesh

Candidate A:
- COLMAP SfM
- COLMAP dense reconstruction / MVS

Candidate B:
- GLUEMAP
- Pi3 as the initial preferred backbone
- export/use COLMAP reconstruction
- dense reconstruction after global optimization

Candidate C:
- MapAnything
- memory-efficient inference
- export to COLMAP when useful
- dense reconstruction using the same downstream pipeline when possible

Optional experiments:
- VGGT / VGGT-Omega using a limited number of views
- SAM 3.x masking only if background/object segmentation improves results

SAM is not a primary 3D reconstruction method.
Do not introduce SAM unless experiments indicate masking is useful.

## Evaluation

Do not choose a winner based only on visual quality.

Compare candidates using as many of the following as practical:

- known-dimension error
- reprojection error
- registered image count
- reconstructed point count
- mesh completeness
- connected component count
- runtime
- peak GPU VRAM
- failure cases

Example known dimensions:

- wheel diameter
- track width
- chassis width
- mounting-hole spacing

Do not invent physical dimensions.
Unknown dimensions must remain unknown until measured.

## Fusion 360 output

The final output should include:

- high-quality archival mesh
- cleaned reference mesh
- lightweight Fusion reference mesh
- STL and/or OBJ as appropriate

Fusion reference meshes should be simplified enough to remain responsive.

Target coordinate system:

- +X: vehicle forward
- +Y: vehicle left
- +Z: vehicle up
- units: millimeters

The reconstructed mesh is primarily a CAD reference.
Do not unnecessarily convert the full photogrammetry mesh into BRep.

## Engineering principles

- Prefer reproducible scripts over manual steps.
- Preserve raw inputs.
- Never modify raw captured images in place.
- Keep each reconstruction candidate isolated.
- Record commands and parameters needed to reproduce results.
- Do not hide failed experiments.
- Do not guess hardware measurements.
- Avoid unnecessary abstractions.
- Keep each PR/task small.
- Do not install packages globally unless unavoidable.
- Avoid running reconstruction workloads from /mnt/c.
- Use the Linux filesystem under /home/mtake.

## Resource constraints

RTX 4070 SUPER has approximately 12 GB VRAM.

Do not assume that 1B-class models can process the complete image set at once.

When using large feed-forward models:

- start with small view counts
- monitor peak VRAM
- use mixed precision when supported
- use memory-efficient/minibatch modes when available
- fail safely instead of causing repeated OOM loops

## Agent efficiency

Do not recursively read the entire repository unless necessary.

Before editing:
1. Read this file.
2. Read TASKS.md and identify the relevant GitHub Project Parent Issue / Sub-Issue.
3. Read only files relevant to the selected task.
4. State which files will be changed.
5. Perform only the selected task.

Avoid dumping large logs into the conversation.
Use grep, tail, head, or targeted extraction.

Do not automatically proceed to the next GitHub Project Sub-Issue after
completing the current one.
