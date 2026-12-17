"""Run the record-player cell in Isaac Sim, with PhysX driving the arm.

The arm is NOT played back from baked keyframes here. Each step, the baked
choreography (from stage.usda) is fed in as the joints' angular DRIVE TARGETS and the
PhysX articulation solver moves the links. While a record is held it is re-attached
to wherever the *simulated* gripper actually is. Platter and tonearm (not physics
bodies) still play their baked animation from the timeline.

Run with Isaac Sim's Python (from the Isaac Sim install directory):

    ./python.sh  /path/to/usd-record-player/isaac/run_cell.py              # GUI
    ./python.sh  /path/to/usd-record-player/isaac/run_cell.py --livestream # remote
    ./python.sh  /path/to/usd-record-player/isaac/run_cell.py --headless --loops 1

On Windows use python.bat. Each loop prints the gripper tracking error (simulated vs
baked grasp point), which says how well the drives follow the choreography.
"""

from __future__ import annotations

import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "src"))

ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
ap.add_argument("--headless", action="store_true", help="no window (smoke test)")
ap.add_argument("--livestream", action="store_true",
                help="headless + WebRTC livestream (connect with the Isaac Sim "
                     "WebRTC Streaming Client)")
ap.add_argument("--loops", type=int, default=0,
                help="quit after N animation loops (0 = run until closed)")
args, _unknown = ap.parse_known_args()

# SimulationApp must be created before any omni.* import.
try:
    from isaacsim import SimulationApp            # Isaac Sim 4.5+
except ImportError:
    from omni.isaac.kit import SimulationApp      # Isaac Sim 4.0 and earlier

app = SimulationApp({"headless": args.headless or args.livestream,
                     "width": 1600, "height": 900})

import carb                                       # noqa: E402
import omni.kit.app                               # noqa: E402
import omni.timeline                              # noqa: E402
import omni.usd                                   # noqa: E402
from pxr import Gf, UsdGeom                       # noqa: E402

import choreograph as ch                          # noqa: E402
import isaac_prep as prep                         # noqa: E402

ext = omni.kit.app.get_app().get_extension_manager()
if args.livestream:
    app.set_setting("/app/window/drawMouse", True)
    ext.set_extension_enabled_immediate("omni.kit.livestream.webrtc", True)

# --- scene --------------------------------------------------------------------
traj = prep.Trajectory(prep.STAGE)
for problem in traj.check():
    carb.log_error(f"[record-player] {problem}")
sim_path = prep.write_sim_layer(traj=traj)        # fresh stage_isaac.usda

ctx = omni.usd.get_context()
if not ctx.open_stage(sim_path):
    raise SystemExit(f"could not open {sim_path}")
for _ in range(10):                               # let the stage + renderer settle
    app.update()
stage = ctx.get_stage()

try:
    from omni.kit.viewport.utility import get_active_viewport
    get_active_viewport().camera_path = "/Cell/Camera"
except Exception as e:                            # headless builds may lack a viewport
    carb.log_warn(f"[record-player] could not set camera: {e}")

drives = {n: p.GetAttribute(prep.DRIVE_ATTR) for n, p in prep.joint_prims(stage).items()}
record_xf = stage.GetPrimAtPath(ch.RECORD).GetAttribute("xformOp:transform")
grasp_prim = stage.GetPrimAtPath(ch.GRASP)

try:
    from omni.physx import get_physx_interface
    physx = get_physx_interface()
except ImportError:
    physx = None
_warned = False


def simulated_grasp() -> Gf.Matrix4d:
    """World pose of the grasp point as PhysX has it right now.

    Asks PhysX for the roll link's pose (valid whether results land in USD or Fabric)
    and applies the grasp point's fixed offset; falls back to reading USD.
    """
    global _warned
    if physx is not None:
        try:
            t = physx.get_rigidbody_transformation(prep.ROLL_LINK)
            if t and t.get("ret_val"):
                p, q = t["position"], t["rotation"]          # q is (x, y, z, w)
                roll = Gf.Matrix4d().SetRotate(
                    Gf.Quatd(q[3], Gf.Vec3d(q[0], q[1], q[2])))
                roll.SetTranslateOnly(Gf.Vec3d(p[0], p[1], p[2]))
                return traj.grasp_in_roll * roll
        except Exception as e:
            if not _warned:
                carb.log_warn(f"[record-player] PhysX pose query failed ({e}); using USD")
                _warned = True
    return UsdGeom.XformCache().GetLocalToWorldTransform(grasp_prim)


# --- run ----------------------------------------------------------------------
timeline = omni.timeline.get_timeline_interface()
timeline.set_looping(True)
timeline.set_current_time(traj.start / traj.fps)
timeline.play()


def current_frame() -> float:
    return timeline.get_current_time() * traj.fps


loops, prev = 0, current_frame()
err_sum = err_max = 0.0
n = 0
print(f"[record-player] running {sim_path} — {traj.end - traj.start + 1} frames "
      f"@ {traj.fps:g} fps, PhysX-driven arm", flush=True)

while app.is_running():
    frame = current_frame()
    for name, attr in drives.items():             # command the motors
        attr.Set(traj.target(name, frame))

    app.update()                                  # physics step(s) + render

    frame = current_frame()
    grasp = simulated_grasp()
    record_xf.Set(traj.m_local * grasp if traj.held(frame) else traj.baked_record(frame))

    err = (grasp.ExtractTranslation() - traj.baked_grasp(frame).ExtractTranslation()).GetLength()
    err_sum += err
    err_max = max(err_max, err)
    n += 1

    if frame < prev:                              # timeline wrapped: one loop done
        loops += 1
        print(f"[record-player] loop {loops}: gripper tracking error "
              f"mean {1000 * err_sum / n:.1f} mm, max {1000 * err_max:.1f} mm", flush=True)
        err_sum = err_max = 0.0
        n = 0
        if args.loops and loops >= args.loops:
            break
    prev = frame

timeline.stop()
app.close()
