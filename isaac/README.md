# Running the cell in Isaac Sim

Same USD scene, but now the **PhysX articulation solver moves the arm**. Nothing plays
back the arm's keyframes. Each physics step, the baked choreography is sent to the
five revolute joints as angular **drive targets** (PD motors), and the record is
re-attached to wherever the *simulated* gripper actually ends up.

```
stage_isaac.usda   ── sublayers ──▶  stage.usda  ── references ──▶  assets/*.usda
 (sim-only opinions:                  (layout + baked
  PhysicsScene, PhysX tuning,          animation)
  joint defaults that shadow
  the baked curves, RTX lights)
```

`isaac/run_cell.py` regenerates `stage_isaac.usda`, opens it, plays the timeline and
on every step: sets drive targets → `app.update()` (physics + render) → places the
record. After each loop it prints the **gripper tracking error**, the distance
between the simulated and the baked grasp point.

## Requirements

Isaac Sim needs an **NVIDIA RTX GPU on Linux or Windows**. It does not run on Apple
Silicon. From a Mac, run it on a cloud GPU and **stream** the viewport back.

## Cloud setup (Mac → cloud RTX box)

1. **Rent a GPU VM with an RTX-class GPU**, for example AWS `g6e.xlarge` (L40S) or
   `g5.xlarge` (A10G), Ubuntu 22.04, about 100 GB of disk. NVIDIA also publishes an
   Isaac Sim image on the AWS Marketplace and Brev "launchables", and either one skips
   the install. Data-center GPUs without RT cores (A100, H100) **won't** render.
2. **Open ports** in the security group, restricted to your own IP:
   `22/tcp` (SSH), `49100/tcp` (WebRTC signaling), `47998/udp` (WebRTC media).
3. **Install Isaac Sim**, using one of these:
   - Container: `docker pull nvcr.io/nvidia/isaac-sim:<version>`, then run it with
     `--gpus all --network host`. Scripts run with `./python.sh` inside the container.
   - pip (Python 3.11): `pip install "isaacsim[all,extscache]==<version>" --extra-index-url https://pypi.nvidia.com`.
     Then plain `python isaac/run_cell.py` works.
   Use the version that NVIDIA's install docs list as current.
4. **Copy the project over**: `git clone` it, or
   `rsync -av --exclude .venv ./ ubuntu@<ip>:usd-record-player/`.
5. **Smoke test, headless.** This checks that PhysX loads the articulation and the
   drives track:
   ```bash
   ./python.sh ~/usd-record-player/isaac/run_cell.py --headless --loops 1
   ```
   Expect a line like `loop 1: gripper tracking error mean … mm, max … mm`.
6. **Stream it:**
   ```bash
   ./python.sh ~/usd-record-player/isaac/run_cell.py --livestream
   ```
   On the Mac, open the **Isaac Sim WebRTC Streaming Client** (download it from NVIDIA's
   "Livestream Clients" docs page). Enter the VM's public IP and connect.
7. **Stop the VM when you're done.** GPU instances bill by the hour.

### Interview-day insurance
- Do a full dry run **a day or two before**. Internet WebRTC streaming is the most
  fragile part: NVIDIA's forums report connection problems from EC2 and from TCP-only
  networks.
- Record a run with QuickTime (File → New Screen Recording) while streaming, and keep
  the clip as a backup.
- `renders/turntable.gif` from `./build.sh` is the no-GPU fallback.

## Interview talking points

- **One scene, many consumers.** The assets are pure `UsdPhysics` and were authored
  without Omniverse. Storm renders them on macOS, and PhysX/RTX simulate them in
  Isaac Sim.
- **Layering instead of forking.** `stage_isaac.usda` *sublayers* the animated stage.
  A default value in a stronger layer shadows time samples in a weaker one, which
  switches the arm from keyframed to simulated without editing `stage.usda`.
- **Kinematic playback vs dynamics.** Forward kinematics will happily do things a
  physics solver won't. Making the scene sim-ready surfaced three real bugs:
  - The wrist roll was keyed to 360°, past the joint's ±200° limit. It now unwinds
    back to 0. `isaac_prep.py` checks limits and loop continuity automatically.
  - The base was a *kinematic* rigid body, and PhysX articulations can't contain
    kinematic links. It is now pinned by its fixed joint to the world.
  - `CollisionAPI` sat on link Xforms. It now sits on the gprims that own the shapes,
    so PhysX can derive each link's inertia from them.
- **Closing the loop.** Tracking error (simulated vs commanded gripper pose) is the
  metric for tuning drive stiffness and damping. That is the bridge from animation
  to control.
