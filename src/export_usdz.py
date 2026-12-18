"""Package the animated cell as a single USDZ file for AR Quick Look.

USDZ is a zip archive of USD layers and textures that one file can carry. The
ARKit variant used here flattens the composed stage first: references, the
variant selection and every time sample are collapsed into one layer. That is
what Apple's Quick Look (macOS, iPhone, iPad) expects, and it plays the baked
animation in a loop.

    python src/export_usdz.py                 # -> renders/turntable.usdz
    python src/export_usdz.py --out cell.usdz
"""

from __future__ import annotations

import argparse
import os
import tempfile

from pxr import Sdf, Usd, UsdUtils

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
STAGE = os.path.join(ROOT, "stage.usda")
DEFAULT_OUT = os.path.join(ROOT, "renders", "turntable.usdz")


def export(stage_path: str = STAGE, out_path: str = DEFAULT_OUT) -> str:
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    if os.path.exists(out_path):
        os.remove(out_path)
    # Flatten explicitly (references + variant selection + time samples -> one
    # layer), so the packager gets a single self-contained file.
    with tempfile.TemporaryDirectory() as tmp:
        flat = os.path.join(tmp, "turntable.usdc")
        Usd.Stage.Open(stage_path).Flatten().Export(flat)
        if not UsdUtils.CreateNewARKitUsdzPackage(Sdf.AssetPath(flat), out_path):
            raise RuntimeError(f"USDZ packaging failed for {stage_path}")

    # Sanity check: the package opens and still carries the animation range.
    stage = Usd.Stage.Open(out_path)
    frames = int(stage.GetEndTimeCode() - stage.GetStartTimeCode()) + 1
    size_kb = os.path.getsize(out_path) / 1024
    print(f"wrote {os.path.relpath(out_path, ROOT)}  ({size_kb:.0f} KB, "
          f"{frames} frames @ {stage.GetTimeCodesPerSecond():g} fps)")
    return out_path


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage", default=STAGE)
    ap.add_argument("--out", default=DEFAULT_OUT)
    a = ap.parse_args()
    export(os.path.abspath(a.stage), os.path.abspath(a.out))


if __name__ == "__main__":
    main()
