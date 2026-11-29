#!/usr/bin/env bash
# FPGA build of tt_um_tmcdonagh_codec for the TT FPGA breakout (UP5K, fabricfoxv2 pcf).
# Mirrors the sister project's fpga-bringup.md "Build". Output: build/tt_um_tmcdonagh_codec.bin
set -euo pipefail
cd "$(dirname "$0")/.."
source ~/tools/oss-cad-suite/environment
TOP=tt_um_tmcdonagh_codec
SEED=${SEED:-10}
mkdir -p build
sed "s/__tt_um_placeholder/$TOP/" ~/tools/tt/fpga/tt_fpga_top.v > build/_tt_fpga_top.v
# NOTE: src/project.v (Task-1 analog spike top) reuses module name codec_mult; excluded.
yosys -l build/01-synth.log -DSYNTH -p "read_verilog -sv build/_tt_fpga_top.v src/$TOP.v src/codec_core.v src/i2s_slave.v src/decim.v src/dac_dsm.v src/mult.v; synth_ice40 -top tt_fpga_top -json build/codec.json"
nextpnr-ice40 -l build/02-nextpnr.log --pcf-allow-unconstrained --seed "$SEED" --freq 12.5 --package sg48 --up5k --asc build/$TOP.asc --pcf ~/tools/tt/fpga/tt_fpga_fabricfoxv2.pcf --json build/codec.json
icepack build/$TOP.asc build/$TOP.bin
sha256sum build/$TOP.bin
grep -E "Max frequency|ICESTORM_LC|ICESTORM_RAM|SB_MAC16|ICESTORM_DSP" build/02-nextpnr.log | tail -8
