# M10-03 VGGT-Ω result record

VGGT-Ω 1B-512 was evaluated only as a research comparison under the frozen
M10 contract.  It is not a commercial or product candidate under the FAIR
Noncommercial Research License v1 and its Acceptable Use Policy.

- Upstream: `facebookresearch/vggt-omega` `48b23c8ce72c9a8fcf987f0d7f43d8e4870759f6`
- Checkpoint: official `facebook/VGGT-Omega` revision
  `1041e80fc0e911235d3426b0a3d9a81075111a53`,
  `vggt_omega_1b_512.pt`, 4,576,706,117 bytes,
  SHA-256 `c02da418b18bb01d0392598d3f6147366bcde1bb70fd08a5e3bf7925b0667934`
- Environment: WSL2 / Ubuntu 24.04 / RTX 4070 SUPER 12 GB; Python 3.12.3,
  torch 2.14.0+cu130, bf16 default autocast.
- Precommitted A profiling ladder was 16 → 32 → 64 input views. 64 was
  stopped at 11,927 MiB total GPU use, exceeding the frozen 11.5 GiB limit;
  medium (32 views) was the largest safe tier.
- A and B were evaluated independently. Native depth, confidence, extrinsic,
  intrinsic, poses, and point-cloud exports were byte-identical on the
  same-parameter rerun for each capture.
- Common M10 evaluation used only evaluator-side camera-centre Umeyama
  placement. VGGT candidates remain `ARBITRARY_SCALE` and `CANDIDATE_LOCAL`.
  No LiDAR/ARKit pose optimization, ICP, BA, or A/B alignment was used.
- Blind review failed Gate 4 for both VGGT candidates: wheel/chassis fusion,
  unclear thin/top or underside structure, and isolated streak/smear were
  observed. Outcome is **C**. B Gate 3 retains the frozen caveat that its L0
  reference can overstate coverage due to stray LiDAR points.

The corrected runner also verifies the complete canonical dataset manifest
(all file hashes and no unlisted files), frozen identity and view selection
before inference. A malformed JSONL export during the first A/B attempts was
isolated as an infrastructure failure; the final candidates were regenerated
with the same frozen parameters. Future profile invocations require an explicit
failure-evidence destination; all `Exception` failures (including imports) are
persisted as compact `failure.json` records. No heavy or private artifact is
committed.
