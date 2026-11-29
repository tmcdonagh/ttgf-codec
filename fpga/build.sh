#!/usr/bin/env bash
# FPGA build of tt_um_tmcdonagh_codec for the TT FPGA breakout (UP5K, fabricfoxv2 pcf).
# Mirrors the sister project's fpga-bringup.md "Build". Output: build/tt_um_tmcdonagh_codec.bin
set -euo pipefail
cd "$(dirname "$0")/.."
source ~/tools/oss-cad-suite/environment
TOP=tt_um_tmcdonagh_codec
SEED=${SEED:-10}
# check_fmax LOGFILE: last (post-route) clk "Max frequency" line must be >= 12.5 MHz
check_fmax() {
  local line f
  line=$(grep "Max frequency for clock" "$1" | grep clk | tail -1 || true)
  f=$(sed -E 's/.*: ([0-9.]+) MHz.*/\1/' <<<"$line")
  if [ -z "$line" ] || ! awk -v f="$f" 'BEGIN{exit !(f+0>=12.5)}'; then
    echo "FAIL: post-route fmax '${f:-none}' MHz < 12.5 MHz required" >&2; return 1
  fi
  echo "fmax (post-route): $f MHz (>= 12.5 OK)"
}
if [ "${1:-}" = "--check-only" ]; then check_fmax "$2"; exit; fi
mkdir -p build
sed "s/__tt_um_placeholder/$TOP/" ~/tools/tt/fpga/tt_fpga_top.v > build/_tt_fpga_top.v
# NOTE: src/project.v (Task-1 structural analog spike top) defines the same top module name
# (tt_um_tmcdonagh_codec) as the stub, so it is excluded.
yosys -l build/01-synth.log -DSYNTH -p "read_verilog -sv build/_tt_fpga_top.v src/$TOP.v src/codec_core.v src/i2s_slave.v src/decim.v src/dac_dsm.v src/mult.v; synth_ice40 -top tt_fpga_top -json build/codec.json"
nextpnr-ice40 -l build/02-nextpnr.log --pcf-allow-unconstrained --seed "$SEED" --freq 12.5 --package sg48 --up5k --asc build/$TOP.asc --pcf ~/tools/tt/fpga/tt_fpga_fabricfoxv2.pcf --json build/codec.json
icepack build/$TOP.asc build/$TOP.bin
sha256sum build/$TOP.bin

grep -E "ICESTORM_(LC|RAM|DSP)" build/02-nextpnr.log | tail -3
check_fmax build/02-nextpnr.log || exit 1
