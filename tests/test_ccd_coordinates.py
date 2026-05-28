import shutil
import subprocess
from pathlib import Path

import pytest


@pytest.mark.skipif(shutil.which("node") is None, reason="node is required for JS coordinate tests")
def test_ccd_coordinate_transform_round_trip_against_real_js():
    project_root = Path(__file__).resolve().parents[1]
    js_path = project_root / "static" / "js" / "panels" / "ccd" / "05_canvas_snapshot.js"
    script = r'''
const fs = require("fs");
const vm = require("vm");
let rotate90 = false;
global.ccdZoomWindow = null;
global.ccdLastFrameMeta = null;
global.ccdLastMeta = null;
global.clampCCDNumber = (value, minValue, maxValue) => Math.max(minValue, Math.min(maxValue, Number(value)));
global.isCCDRotate90CwEnabled = () => rotate90;
vm.runInThisContext(fs.readFileSync(process.argv[1], "utf8"));
function assertEq(actual, expected, label) {
  if (actual !== expected) throw new Error(`${label}: expected ${expected}, got ${actual}`);
}
function assertNear(actual, expected, eps, label) {
  if (Math.abs(actual - expected) > eps) throw new Error(`${label}: expected ${expected}, got ${actual}`);
}
rotate90 = false;
let p = convertCCDCanvasToSourcePoint(0, 0, 100, 100, 100, 100);
assertEq(p.sourceX, 0, "no-rotate canvas top-left sourceX");
assertEq(p.sourceY, 99, "no-rotate canvas top-left sourceY lower-left origin");
let d = convertCCDSourceToDisplayPoint(10, 20, 100, 80);
assertEq(d.displayX, 10, "no-rotate displayX");
assertEq(d.displayY, 20, "no-rotate displayY");
let inv = convertCCDDisplayToSourcePoint(d.displayX, d.displayY, 100, 80);
assertEq(inv.sourceX, 10, "no-rotate inverse sourceX");
assertEq(inv.sourceY, 20, "no-rotate inverse sourceY");
rotate90 = true;
d = convertCCDSourceToDisplayPoint(0, 0, 4, 3);
assertEq(d.displayX, 0, "rotated displayX");
assertEq(d.displayY, 3, "rotated displayY");
assertEq(d.displayWidth, 3, "rotated displayWidth");
assertEq(d.displayHeight, 4, "rotated displayHeight");
inv = convertCCDDisplayToSourcePoint(d.displayX, d.displayY, 4, 3);
assertEq(inv.sourceX, 0, "rotated inverse sourceX");
assertEq(inv.sourceY, 0, "rotated inverse sourceY");
global.ccdZoomWindow = {x0: 10, y0: 20, x1: 30, y1: 50};
rotate90 = false;
p = convertCCDCanvasToSourcePoint(50, 50, 100, 100, 100, 100);
assertEq(p.sourceX, 20, "zoomed no-rotate sourceX");
assertEq(p.sourceY, 34, "zoomed no-rotate sourceY");
let c = convertCCDSourceToCanvasPoint(20, 34, 100, 100, 100, 100);
assertNear(c.canvasX, 52.5, 1e-9, "zoomed source to canvas X");
assertNear(c.canvasY, 51.6666666667, 1e-9, "zoomed source to canvas Y");
'''
    completed = subprocess.run(["node", "-e", script, str(js_path)], cwd=project_root, text=True, capture_output=True)
    assert completed.returncode == 0, completed.stderr or completed.stdout
