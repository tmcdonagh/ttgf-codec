#!/usr/bin/env python3
# SPDX-FileCopyrightText: © 2026 Thomas McDonagh
# SPDX-License-Identifier: Apache-2.0
"""Assemble the TT analog top cell in Magic.

Reads the TT analog template DEF (pins + die area), drops in the hardened
digital macro (its GDS, read-only, so the LibreLane cells are written out
byte-for-byte), draws the power stripes over the macro's Metal4 straps and
the signal routes (macro pin -> Metal2 -> via stack -> Metal4 -> TT pin),
then writes gds/<top>.gds, lef/<top>.lef and mag/<top>.mag.

All coordinates are derived from the macro LEF and the template DEF, so a
re-hardened macro with moved pins still lines up (or the asserts fire).

Usage: scripts/assemble_top.py            (Magic runs via a docker wrapper)
Env:   MAGIC (default scripts/tooling/bin-precheck/magic),
       PDK_ROOT (default: the ciel gf180mcu version pinned by TT precheck)
"""
import os
import re
import subprocess
import sys

REPO = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
TOP = "tt_um_tmcdonagh_codec"
MACRO = "spike_core"
DEF = os.path.join(REPO, "def/tt_analog_2x2.def")
MACRO_GDS = os.path.join(REPO, f"macro/{MACRO}/out/{MACRO}.gds")
MACRO_LEF = os.path.join(REPO, f"macro/{MACRO}/out/{MACRO}.lef")
PRECHECK_PDK = "e8daeda73ca8f5814dbc0b11d1d05802251a3750"
PDK_ROOT = os.environ.get(
    "PDK_ROOT", os.path.expanduser(f"~/.ciel/ciel/gf180mcu/versions/{PRECHECK_PDK}")
)
MAGIC = os.environ.get("MAGIC", os.path.join(REPO, "scripts/tooling/bin-precheck/magic"))


def preflight():
    """Fail early with a fix hint when an input or tool is missing."""
    import shutil
    checks = [
        (os.path.isfile(MACRO_GDS) and os.path.isfile(MACRO_LEF),
         f"macro views missing ({MACRO_GDS}, .lef)", f"run scripts/harden_macro.sh {MACRO}"),
        (os.path.isfile(DEF), f"template DEF missing ({DEF})", "restore def/ from git"),
        (os.path.isdir(os.path.join(PDK_ROOT, "gf180mcuD")), f"PDK not found at {PDK_ROOT}",
         "run scripts/tooling/setup_tools.sh"),
        (os.access(MAGIC, os.X_OK), f"magic wrapper not executable ({MAGIC})", "set MAGIC"),
        (shutil.which("docker") is not None, "docker not on PATH", "install docker"),
    ]
    for ok, what, fix in checks:
        if not ok:
            sys.exit(f"preflight: {what}\npreflight: fix: {fix}")

# Macro placement (lower-left of the macro in the top cell, um). X0 puts the
# macro's q pin over ua[0]; both are multiples of the 0.56 um site / 3.92 um row.
X0, Y0 = 294.56, 101.92
STRIPE_Y = (5.0, 320.36)  # power stripe extent (TT: within 10 um of both edges)
VIA = 2.0                 # via-stack pad size (um)


def r(v):
    return round(v, 3)


def lef_pins(path):
    """{pin: [(layer, x1, y1, x2, y2), ...]} from a LEF macro."""
    pins, cur, layer = {}, None, None
    for line in open(path):
        s = line.strip()
        if m := re.match(r"PIN (\S+)", s):
            cur = m[1]
            pins[cur] = []
        elif cur and s.startswith("END " + cur):
            cur = None
        elif cur and (m := re.match(r"LAYER (\S+) ;", s)):
            layer = m[1]
        elif cur and (m := re.match(r"RECT (\S+) (\S+) (\S+) (\S+) ;", s)):
            pins[cur].append((layer, *map(float, m.groups())))
        elif s == "OBS":
            break
    return pins


def def_pins(path):
    """{pin: (layer, x1, y1, x2, y2)} in um from the template DEF."""
    txt = open(path).read()
    dbu = int(re.search(r"UNITS DISTANCE MICRONS (\d+)", txt)[1])
    pins = {}
    for m in re.finditer(
        r"- (\S+) \+ NET \S+.*?\+ LAYER (\S+) \( (\S+) (\S+) \) \( (\S+) (\S+) \)\s*"
        r"\+ PLACED \( (\S+) (\S+) \)",
        txt,
        re.S,
    ):
        name, layer = m[1], m[2]
        lx, by, rx, ty, ox, oy = (int(v) / dbu for v in m.groups()[2:])
        pins[name] = (layer, ox + lx, oy + by, ox + rx, oy + ty)
    die = re.search(r"DIEAREA \( 0 0 \) \( (\d+) (\d+) \)", txt)
    return pins, (int(die[1]) / dbu, int(die[2]) / dbu)


def main():
    preflight()
    mp = lef_pins(MACRO_LEF)
    tp, (die_w, die_h) = def_pins(DEF)
    size = re.search(r"SIZE (\S+) BY (\S+) ;", open(MACRO_LEF).read())
    mw, mh = float(size[1]), float(size[2])

    tcl = []
    box = lambda x1, y1, x2, y2: tcl.append(
        f"box {r(x1)}um {r(y1)}um {r(x2)}um {r(y2)}um"
    )

    def paint(layer, x1, y1, x2, y2):
        box(x1, y1, x2, y2)
        tcl.append(f"paint {layer}")

    def via_stack(cx, cy, lo, hi):
        """Stacked vias from metal<lo> to metal<hi>, centred on (cx, cy)."""
        for n in range(lo, hi):
            paint(f"via{n}", cx - VIA / 2, cy - VIA / 2, cx + VIA / 2, cy + VIA / 2)

    def mpin(name):
        (layer, x1, y1, x2, y2), = mp[name]
        assert layer == "Metal2", (name, layer)
        return X0 + x1, Y0 + y1, X0 + x2, Y0 + y2

    # --- q (macro south edge, Metal2) -> ua[0] (Metal4 pad on the bottom edge)
    qx1, qy1, qx2, qy2 = mpin("q")
    _, ax1, ay1, ax2, ay2 = tp["ua[0]"]
    qcx = (qx1 + qx2) / 2
    assert ax1 + VIA / 2 <= qcx <= ax2 - VIA / 2, "q pin not above ua[0]; move X0"
    vy = qy1 - 6.0  # via stack centre, 6 um below the macro
    paint("metal2", qx1, vy - VIA / 2, qx2, qy2)
    via_stack(qcx, vy, 2, 4)
    paint("metal4", ax1, ay1, ax2, vy + VIA / 2)

    # --- ua[1..4]: spike placeholders. info.yaml declares analog_pins: 5 and
    # precheck requires every declared pin to touch metal, so each gets a
    # short dangling Metal4 stub (later tasks wire the analog blocks here).
    for n in range(1, 5):
        _, sx1, sy1, sx2, sy2 = tp[f"ua[{n}]"]
        paint("metal4", sx1, sy1, sx2, sy2 + 3.0)

    # --- clk / rst_n (macro north edge, Metal2) -> TT pins (Metal4, top edge).
    # Metal2 up out of the macro, a Metal3 jog, then Metal4 up to the pin.
    # Each net gets its own jog height so the Metal3 jogs never cross.
    for i, net in enumerate(("clk", "rst_n")):
        px1, py1, px2, py2 = mpin(net)
        _, tx1, ty1, tx2, ty2 = tp[net]
        pcx, tcx = (px1 + px2) / 2, (tx1 + tx2) / 2
        jy = Y0 + mh + 7.0 + 6.0 * i
        paint("metal2", px1, py1, px2, jy + VIA / 2)
        via_stack(pcx, jy, 2, 3)
        paint("metal3", min(pcx, tcx) - VIA / 2, jy - VIA / 2, max(pcx, tcx) + VIA / 2, jy + VIA / 2)
        via_stack(tcx, jy, 3, 4)
        paint("metal4", tx1, jy - VIA / 2, tx2, ty2)

    # --- power: extend the macro's right-most VDPWR / VGND Metal4 straps to
    # full-height stripes; they are the project's power ports.
    stripes = []
    for net in ("VDPWR", "VGND"):
        rects = [p for p in mp[net] if p[0] == "Metal4"]
        layer, x1, y1, x2, y2 = max(rects, key=lambda p: p[1])
        stripes.append((net, X0 + x1, X0 + x2))
    for net, x1, x2 in stripes:
        paint("metal4", x1, STRIPE_Y[0], x2, STRIPE_Y[1])
        tcl.append(f"label {net} FreeSans 0.25u -metal4")
        tcl.append("port make")
        tcl.append(f"port use {'ground' if net == 'VGND' else 'power'}")
        tcl.append("port class bidirectional")
        tcl.append("port connections n s e w")

    # sanity: nothing we drew may leave the die
    assert 0 < X0 and X0 + mw < die_w and 0 < Y0 and Y0 + mh < die_h

    os.makedirs(os.path.join(REPO, "gds"), exist_ok=True)
    os.makedirs(os.path.join(REPO, "lef"), exist_ok=True)
    os.makedirs(os.path.join(REPO, "mag"), exist_ok=True)
    script = f"""# generated by scripts/assemble_top.py - do not edit
drc off
crashbackups stop
gds readonly true
gds rescale false
gds read {MACRO_GDS}
def read {DEF}
cellname rename tt_um_template {TOP}
load {TOP}
select top cell
box {r(X0)}um {r(Y0)}um {r(X0)}um {r(Y0)}um
getcell {MACRO} child 0 0
{chr(10).join(tcl)}
select clear
cd {REPO}/mag
save {TOP}.mag
cd {REPO}
gds write gds/{TOP}.gds
lef write lef/{TOP}.lef -hide -pinonly
quit -noprompt
"""
    tcl_path = os.path.join(REPO, "mag", "assemble_top.tcl")
    with open(tcl_path, "w") as f:
        f.write(script)
    env = dict(os.environ, PDK_ROOT=PDK_ROOT, PDK="gf180mcuD")
    rc = subprocess.run(
        [MAGIC, "-dnull", "-noconsole", "-rcfile",
         f"{PDK_ROOT}/gf180mcuD/libs.tech/magic/gf180mcuD.magicrc", tcl_path],
        cwd=REPO, env=env,
    ).returncode
    if rc:
        sys.exit(f"magic failed rc={rc}")
    print(f"wrote gds/{TOP}.gds lef/{TOP}.lef mag/{TOP}.mag")


if __name__ == "__main__":
    main()
