#!/usr/bin/env bash
# Top-level LVS: extract gds/<top>.gds with Magic (full transistor-level,
# hierarchical) and compare with netgen against the reference netlist
# src/project.v + the macro's powered netlist + the stdcell SPICE.
# TT precheck has no LVS for gf180mcuD, so this is our own check.
# Usage: scripts/lvs_top.sh        -> lvs/ (extracted spice, netgen report)
# Env: GDS (layout to check, default gds/<top>.gds), OUT (default lvs/)
set -euo pipefail
PRECHECK_PDK="${PRECHECK_PDK:-e8daeda73ca8f5814dbc0b11d1d05802251a3750}"
IMG="${LL_IMAGE:-ghcr.io/librelane/librelane:3.0.14}"
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TOP="$(sed -nE 's/^[[:space:]]*top_module:[[:space:]]*"([^"]+)".*/\1/p' "$REPO/info.yaml")"
MACRO=spike_core
export PDK_ROOT="$HOME/.ciel/ciel/gf180mcu/versions/$PRECHECK_PDK" PDK=gf180mcuD
source "$REPO/scripts/tooling/preflight.sh"
need_dir "$PDK_ROOT/$PDK" "gf180mcu PDK $PRECHECK_PDK"
need_docker "$IMG"
SC="$PDK_ROOT/$PDK/libs.ref/gf180mcu_fd_sc_mcu7t5v0/spice/gf180mcu_fd_sc_mcu7t5v0.spice"
GDS="${GDS:-$REPO/gds/$TOP.gds}"
need_file "$GDS" "layout to check" "run python3 scripts/assemble_top.py"
need_file "$REPO/macro/$MACRO/out/$MACRO.pnl.v" "macro netlist" "run scripts/harden_macro.sh $MACRO"
OUT="${OUT:-$REPO/lvs}"; rm -rf "$OUT"; mkdir -p "$OUT"
cat >"$OUT/extract.tcl" <<TCL
drc off
crashbackups stop
gds read $GDS
load $TOP -dereference
cd $OUT
extract do local
extract no capacitance
extract no coupling
extract no resistance
extract no adjust
extract all
ext2spice lvs
ext2spice -o $OUT/$TOP.spice $TOP.ext
quit -noprompt
TCL
cat >"$OUT/lvs.tcl" <<TCL
set c1 [readnet spice $OUT/$TOP.spice]
set c2 [readnet spice $SC]
readnet verilog $REPO/macro/$MACRO/out/$MACRO.pnl.v \$c2
readnet verilog $REPO/src/project.v \$c2
lvs "\$c1 $TOP" "\$c2 $TOP" $PDK_ROOT/$PDK/libs.tech/netgen/${PDK}_setup.tcl $OUT/lvs.rpt -json
TCL
run() { docker run --rm -u "$(id -u):$(id -g)" -e HOME=/tmp -e PDK_ROOT -e PDK \
          -v /home/tom:/home/tom -v /tmp:/tmp -w "$OUT" "$IMG" "$@"; }
run magic -dnull -noconsole -rcfile "$PDK_ROOT/$PDK/libs.tech/magic/$PDK.magicrc" "$OUT/extract.tcl" >"$OUT/extract.log" 2>&1
run netgen -batch source "$OUT/lvs.tcl" >"$OUT/netgen.log" 2>&1
tail -n 4 "$OUT/netgen.log"
grep -q "Final result: Circuits match uniquely" "$OUT/lvs.rpt" && ! grep -qE "do not match|failed pin matching" "$OUT/lvs.rpt" \
  && { echo "LVS PASS ($OUT/lvs.rpt)"; exit 0; }
echo "LVS FAIL (see $OUT/lvs.rpt)"; exit 1
