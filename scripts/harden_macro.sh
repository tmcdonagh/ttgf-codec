#!/usr/bin/env bash
# Harden a digital macro with LibreLane (dockerized) on gf180mcuD and copy the
# views the top-level assembly needs into macro/<name>/out/.
# Usage: scripts/harden_macro.sh <name>     (config: macro/<name>/config.json)
# Env: TOOLS (~/tools), VENV ($TOOLS/venv-ll), HARDEN_PDK (ciel gf180mcu hash pinned by LibreLane 3.0.14)
set -euo pipefail
name="${1:?usage: $0 <macro name>}"
TOOLS="${TOOLS:-$HOME/tools}"
HARDEN_PDK="${HARDEN_PDK:-54435919abffb937387ec956209f9cf5fd2dfbee}"
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DIR="$REPO/macro/$name"
VENV="${VENV:-$TOOLS/venv-ll}"
PDKDIR="$HOME/.ciel/ciel/gf180mcu/versions/$HARDEN_PDK"
source "$REPO/scripts/tooling/preflight.sh"
need_file "$DIR/config.json" "macro config" "create macro/$name/config.json"
need_venv "$VENV"
need_dir "$PDKDIR/gf180mcuD" "gf180mcu PDK $HARDEN_PDK"
need_docker ghcr.io/librelane/librelane:3.0.14
set +u; source "$VENV/bin/activate"; set -u
cd "$DIR"
# --manual-pdk: use exactly this ciel version, don't let LibreLane switch versions
python -m librelane --docker-no-tty --dockerized \
  --pdk-root "$PDKDIR" --manual-pdk --pdk gf180mcuD \
  --run-tag harden --overwrite config.json
F="$DIR/runs/harden/final"
mkdir -p out
cp "$F/gds/$name.gds" "$F/lef/$name.lef" out/
cp "$F/pnl/$name.pnl.v" out/ 2>/dev/null || true
cp "$F/spice/$name.spice" out/ 2>/dev/null || true
cp "$F/metrics.json" out/
echo "macro views in $DIR/out"
