"""Isaac Sim prep: turn the baked animation into a PhysX-drivable scene.

Pure `pxr`, so it runs (and is tested) on macOS too; `isaac/run_cell.py` imports it
inside Isaac Sim.

Two pieces:

* `write_sim_layer()` authors `stage_isaac.usda`, a thin layer that SUBLAYERS
  `stage.usda` and adds only what simulation needs: a PhysicsScene, PhysX tuning,
  RTX-scale light intensities, and *default* values for the arm joints and the
  record. A default in a stronger layer shadows time samples in a weaker one, so the
  baked joint curves no longer drive the arm's transforms: PhysX does.

* `Trajectory` reads the baked choreography back out of `stage.usda` (joint angles,
  record pose, grasp windows) so the runner can feed it in as joint DRIVE TARGETS
  each step, and re-attach the record to wherever the simulated gripper really is.

    python src/isaac_prep.py     # writes stage_isaac.usda and checks the trajectory
"""

from __future__ import annotations

import os

from pxr import Gf, Sdf, Usd, UsdGeom, UsdLux, UsdPhysics

import choreograph as ch

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
STAGE = os.path.join(ROOT, "stage.usda")
SIM_STAGE = os.path.join(ROOT, "stage_isaac.usda")

ARM_ROOT = "/Cell/Arm"
ROLL_LINK = ch.ROLL_PATH                      # the rigid body the grasp point rides on
PHYSICS_SCENE = "/Cell/PhysicsScene"
DRIVE_ATTR = "drive:angular:physics:targetPosition"

# usdrecord/Storm light units -> RTX (physically based) units.
RTX_LIGHT_SCALE = 1000.0


def joint_prims(stage: Usd.Stage) -> dict[str, Usd.Prim]:
    """Map choreography joint name -> its PhysicsRevoluteJoint prim (matched by body1)."""
    by_body1 = {}
    for prim in Usd.PrimRange(stage.GetPrimAtPath(ARM_ROOT)):
        if prim.IsA(UsdPhysics.RevoluteJoint):
            targets = UsdPhysics.RevoluteJoint(prim).GetBody1Rel().GetTargets()
            if targets:
                by_body1[str(targets[0])] = prim
    return {name: by_body1[path] for name, (path, _attr) in ch.JOINT_INFO.items()}


class Trajectory:
    """The baked choreography, sampled per frame, for driving the simulation."""

    def __init__(self, stage_path: str = STAGE):
        stage = Usd.Stage.Open(stage_path)
        self.start = int(stage.GetStartTimeCode())
        self.end = int(stage.GetEndTimeCode())
        self.fps = stage.GetTimeCodesPerSecond()

        attrs = {n: stage.GetPrimAtPath(p).GetAttribute(a)
                 for n, (p, a) in ch.JOINT_INFO.items()}
        rec = stage.GetPrimAtPath(ch.RECORD).GetAttribute("xformOp:transform")
        grasp = stage.GetPrimAtPath(ch.GRASP)

        self.joints = {n: [] for n in attrs}
        self.record, self.grasp = [], []
        for f in range(self.start, self.end + 1):
            t = Usd.TimeCode(f)
            for n, a in attrs.items():
                self.joints[n].append(float(a.Get(t)))
            self.record.append(rec.Get(t))
            self.grasp.append(UsdGeom.XformCache(t).GetLocalToWorldTransform(grasp))

        # The record's pose in the grasp frame while held — constant by construction
        # in choreograph.py, so recover it from any held frame.
        i = self._index(ch.PICK1 + 5)
        self.m_local = self.record[i] * self.grasp[i].GetInverse()

        # Grasp point relative to the roll link (a fixed child offset, no joint).
        cache = UsdGeom.XformCache()
        self.grasp_in_roll = cache.ComputeRelativeTransform(
            grasp, stage.GetPrimAtPath(ROLL_LINK))[0]

        lims = {}
        for n, prim in joint_prims(stage).items():
            j = UsdPhysics.RevoluteJoint(prim)
            lims[n] = (j.GetLowerLimitAttr().Get(), j.GetUpperLimitAttr().Get())
        self.limits = lims

    # -- sampling --------------------------------------------------------------
    def wrap(self, frame: float) -> float:
        """Fold any frame into [start, end] (the animation loops seamlessly)."""
        span = self.end - self.start
        return self.start + (frame - self.start) % span

    def _index(self, frame: float) -> int:
        return int(round(self.wrap(frame))) - self.start

    def target(self, joint: str, frame: float) -> float:
        """Joint angle (degrees) at a fractional frame, linearly interpolated."""
        f = self.wrap(frame) - self.start
        i = int(f)
        a = self.joints[joint][i]
        b = self.joints[joint][min(i + 1, len(self.joints[joint]) - 1)]
        return a + (b - a) * (f - i)

    def held(self, frame: float) -> bool:
        f = self._index(frame) + self.start
        return any(lo <= f <= hi for lo, hi in
                   ((ch.PICK1, ch.PLACE1), (ch.PICK2, ch.PLACE2), (ch.PICK3, ch.PLACE3)))

    def baked_record(self, frame: float) -> Gf.Matrix4d:
        return self.record[self._index(frame)]

    def baked_grasp(self, frame: float) -> Gf.Matrix4d:
        return self.grasp[self._index(frame)]

    # -- checks ----------------------------------------------------------------
    def check(self) -> list[str]:
        """Problems PhysX would hit that a pure-FK playback silently ignores."""
        problems = []
        for n, (lo, hi) in self.limits.items():
            vals = self.joints[n]
            if min(vals) < lo or max(vals) > hi:
                problems.append(f"{n}: trajectory [{min(vals):.1f}, {max(vals):.1f}] "
                                f"exceeds joint limits [{lo}, {hi}]")
        for n, vals in self.joints.items():
            if abs(vals[0] - vals[-1]) > 1e-3:
                problems.append(f"{n}: first/last frame differ "
                                f"({vals[0]:.1f} vs {vals[-1]:.1f}); loop would snap")
        return problems


def write_sim_layer(path: str = SIM_STAGE, traj: Trajectory | None = None) -> str:
    """Author stage_isaac.usda: stage.usda + the simulation-only opinions."""
    traj = traj or Trajectory()
    layer = Sdf.Layer.CreateNew(path) if not os.path.exists(path) else Sdf.Layer.FindOrOpen(path)
    layer.Clear()
    layer.subLayerPaths.append("./stage.usda")
    stage = Usd.Stage.Open(layer)
    stage.SetEditTarget(stage.GetRootLayer())
    stage.SetDefaultPrim(stage.GetPrimAtPath("/Cell"))
    # Stage metadata is read from the ROOT layer only, never from sublayers.
    base = Sdf.Layer.FindOrOpen(STAGE)
    for key in ("upAxis", "metersPerUnit", "startTimeCode", "endTimeCode",
                "timeCodesPerSecond", "framesPerSecond"):
        if base.pseudoRoot.HasInfo(key):
            layer.pseudoRoot.SetInfo(key, base.pseudoRoot.GetInfo(key))

    # Physics scene: Y-up stage, so gravity points down -Y.
    scene = UsdPhysics.Scene.Define(stage, PHYSICS_SCENE)
    scene.CreateGravityDirectionAttr(Gf.Vec3f(0, -1, 0))
    scene.CreateGravityMagnitudeAttr(9.81)

    # PhysX-specific: no self-collision between the arm's own links (they overlap at
    # the joints by design). Authored by name so usd-core needs no PhysxSchema.
    arm = stage.GetPrimAtPath(ARM_ROOT)
    arm.AddAppliedSchema("PhysxArticulationAPI")
    arm.CreateAttribute("physxArticulation:enabledSelfCollisions",
                        Sdf.ValueTypeNames.Bool).Set(False)

    # Start pose = frame 1, both as the link transforms and as the drive targets,
    # so the articulation starts at rest exactly where the timeline starts.
    first = traj.start
    for n, (prim_path, attr) in ch.JOINT_INFO.items():
        stage.GetPrimAtPath(prim_path).GetAttribute(attr).Set(traj.target(n, first))
    for n, jprim in joint_prims(stage).items():
        jprim.GetAttribute(DRIVE_ATTR).Set(traj.target(n, first))

    # Record: a default here shadows its baked samples; the runner rewrites it live.
    stage.GetPrimAtPath(ch.RECORD).GetAttribute("xformOp:transform").Set(
        traj.baked_record(first))

    # Brighten lights for RTX (the stage values are tuned for usdrecord/Storm).
    for prim in stage.Traverse():
        if prim.HasAPI(UsdLux.LightAPI):
            light = UsdLux.LightAPI(prim)
            light.GetIntensityAttr().Set(light.GetIntensityAttr().Get() * RTX_LIGHT_SCALE)

    layer.Save()
    return path


def main() -> None:
    traj = Trajectory()
    problems = traj.check()
    for p in problems:
        print("  PROBLEM:", p)
    path = write_sim_layer(traj=traj)
    print(f"wrote {os.path.relpath(path, ROOT)}  "
          f"({traj.end - traj.start + 1} frames @ {traj.fps:g} fps, "
          f"{len(traj.joints)} driven joints, {'OK' if not problems else 'see problems'})")
    if problems:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
