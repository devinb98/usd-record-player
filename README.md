# Robotic Record-Player Cell — an OpenUSD learning project

A hands-on project for learning **OpenUSD** by building a robotic record player, in
pure OpenUSD (the `pxr` Python API) — no Omniverse, Blender, or DCC apps. A robot arm
picks a record from a crate, places it on a turntable, and plays it; later phases flip
the record and cycle through a crate of them.

Built in checkpointed phases:

1. **Turntable** — a record spins on the platter; the tonearm swings in. ✅
2. **Robot arm** — a sim-ready `UsdPhysics` articulation picks a record from the crate
   and places it on the platter (with a baked "grasp handoff"). ✅
3. **Flip** — the arm flips the record to side B (variant sets). ✅
4. **Full loop** — the record returns to the crate so the animation loops seamlessly. ✅
5. **Isaac Sim** — the same scene, with PhysX driving the arm. ✅ (see below)

## Setup (macOS)

```bash
python3.11 -m venv .venv            # usd-core wheels need CPython <= 3.12
source .venv/bin/activate
pip install usd-core numpy Pillow
```

Viewing/validating uses the USD tools macOS already ships at `/usr/bin`
(`usdrecord`, `usdchecker`, `usdcat`) — no conda or `usdview` required.

## Build & render

```bash
./build.sh                      # assets -> stage -> choreography -> GIF (opens it)
./build.sh --frames 48 --width 1000 --mp4   # extra flags pass to render.py
```

The pipeline, if you want to run steps individually:

| Step | Script | Produces |
|---|---|---|
| Assets | `src/build_assets.py` | `assets/{turntable,record,arm,crate}.usda` |
| Static layout | `src/build_stage.py` | `stage.usda` (references, camera, lights) |
| Animation | `src/choreograph.py` | time samples: arm joints, record handoff, spin |
| Sim layer | `src/isaac_prep.py` | `stage_isaac.usda` (+ joint-limit / loop checks) |
| Render | `src/render.py` | `renders/turntable.gif` (+ frames) |
| Package | `src/export_usdz.py` | `renders/turntable.usdz` (flattened, ARKit-valid) |

Open `renders/turntable.usdz` in Finder (space bar) or AirDrop it to an iPhone to see
the animation in AR Quick Look.

Inspect the composed scene as text with `usdcat stage.usda`, or validate with
`usdchecker stage.usda`.

## Code map

- `src/usd_helpers.py` — authoring wrappers (materials, geometry, transforms)
- `src/physics.py` — `UsdPhysics` helpers (rigid bodies, joints, drives, articulation)
- `src/arm_spec.py` — the arm's joint chain, shared by builder + choreographer
- `src/build_assets.py` — authors the referenceable component assets
- `src/build_stage.py` — assembles the static scene
- `src/choreograph.py` — animates the arm and bakes the record handoff
- `src/render.py` — `usdrecord` + Pillow → image sequence and GIF
- `src/export_usdz.py` — flattens the stage into an animated USDZ for AR Quick Look
- `src/isaac_prep.py` — the simulation layer + baked-trajectory reader (pure `pxr`)
- `isaac/run_cell.py` — Isaac Sim runner: PhysX articulation driven by the choreography

## Isaac Sim

See [isaac/README.md](isaac/README.md). In short, on an RTX machine:

```bash
./python.sh /path/to/usd-record-player/isaac/run_cell.py --livestream
```
