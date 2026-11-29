#!/usr/bin/env bash
# Usage: scripts/area_gf.sh <top> <files...>   prints total cell area (um^2) on GF180 7T 3.3V tt.
set -euo pipefail
TOP=$1; shift
FILES="$*"
LIB=${LIB:-$HOME/.ciel/ciel/gf180mcu/versions/54435919abffb937387ec956209f9cf5fd2dfbee/gf180mcuD/libs.ref/gf180mcu_fd_sc_mcu7t5v0/lib/gf180mcu_fd_sc_mcu7t5v0__tt_025C_3v30.lib}
LOG=$(mktemp)
yosys -q -l "$LOG" -p "read_verilog -sv $FILES; synth -flatten -top $TOP; dfflibmap -liberty $LIB; abc -liberty $LIB; stat -liberty $LIB" >/dev/null
A=$(grep -i "Chip area" "$LOG" | tail -1 | grep -oE '[0-9]+\.[0-9]+')
echo "$TOP: ${A} um^2"
rm -f "$LOG"
