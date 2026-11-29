#!/usr/bin/env bash
# Run the Tiny Tapeout precheck locally on gds/<top>.gds, the way the
# tt-gds-action precheck job does (tt-support-tools main, PDK pinned by
# precheck/action.yml), but without Nix: magic/klayout are docker wrappers.
# Usage: scripts/precheck_local.sh
# Env: TTGF (~/tools/ttgf: tt-support-tools clone), VENV (~/tools/venv-ll),
#      PRECHECK_PDK (ciel gf180mcu hash from tt-gds-action precheck/action.yml)
set -euo pipefail
TTGF="${TTGF:-$HOME/tools/ttgf}"
PRECHECK_PDK="${PRECHECK_PDK:-e8daeda73ca8f5814dbc0b11d1d05802251a3750}"
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TOP="$(sed -nE 's/^[[:space:]]*top_module:[[:space:]]*"([^"]+)".*/\1/p' "$REPO/info.yaml")"
VENV="${VENV:-$HOME/tools/venv-ll}"
PDKDIR="$HOME/.ciel/ciel/gf180mcu/versions/$PRECHECK_PDK"
WRAP="$REPO/scripts/tooling/bin-precheck"   # docker-wrapped magic + klayout
PC="$TTGF/tt-support-tools/precheck"
source "$REPO/scripts/tooling/preflight.sh"
need_venv "$VENV"
need_file "$PC/precheck.py" "TT precheck" "run scripts/tooling/setup_tools.sh"
need_dir "$PDKDIR/gf180mcuD" "gf180mcu PDK $PRECHECK_PDK"
need_file "$REPO/gds/$TOP.gds" "top GDS" "run python3 scripts/assemble_top.py"
need_docker ghcr.io/librelane/librelane:3.0.14 tt-klayout:0.30.12
# tt_submission/ mirrors the custom_gds action: gds, lef, verilog (src/project.v)
SUB="$REPO/tt_submission"
rm -rf "$SUB"; mkdir -p "$SUB"
cp "$REPO/gds/$TOP.gds" "$REPO/lef/$TOP.lef" "$SUB/"
cp "$REPO/src/project.v" "$SUB/$TOP.v"
echo '{"PDK": "gf180mcuD"}' >"$SUB/pdk.json"
set +u; source "$VENV/bin/activate"; set -u
rm -f "$PC/reports/results.md" "$PC/reports/results.xml"
rc=0
( cd "$PC" && PDK_ROOT="$PDKDIR" PDK=gf180mcuD \
    PATH="$WRAP:$PATH" python precheck.py --gds "$SUB/$TOP.gds" --tech gf180mcuD ) || rc=$?
cp "$PC/reports/results.md" "$SUB/precheck_results.md" 2>/dev/null || true
cat "$SUB/precheck_results.md" 2>/dev/null || true
exit $rc
