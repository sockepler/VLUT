#!/usr/bin/env bash
# VLUT installer: venv + dependencies + launchers on PATH.
#
#   ./install.sh               GUI + command line + Virtuoso ADE plugin
#   ./install.sh --no-plugin   do not touch ~/.cdsinit
#   ./install.sh --cli-only    no PyQt5 / matplotlib: vlut-cli and vlut-mcp
#                              only (headless hosts, AI agents); implies
#                              --no-plugin
#   PYTHON=/path/to/python3.x ./install.sh    choose the interpreter
set -e
cd "$(dirname "$0")"
ROOT=$(pwd)

PLUGIN=1
EXTRAS="[gui]"
for arg in "$@"; do
    case "$arg" in
        --no-plugin) PLUGIN=0 ;;
        --cli-only)  EXTRAS=""; PLUGIN=0 ;;
        -h|--help)   sed -n '2,10p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
        *) echo "ERROR: unknown option $arg (see ./install.sh --help)" >&2; exit 2 ;;
    esac
done

# ---- pick a python (3.9+) ----
PY="${PYTHON:-}"
if [ -z "$PY" ]; then
    for c in python3.12 python3.11 python3.10 python3.9 python3; do
        if command -v "$c" >/dev/null 2>&1 &&
           "$c" -c 'import sys; sys.exit(sys.version_info < (3, 9))' 2>/dev/null; then
            PY="$c"
            break
        fi
    done
fi
if [ -z "$PY" ]; then
    echo "ERROR: no python >= 3.9 found. Set PYTHON=/path/to/python and retry." >&2
    exit 1
fi
echo "==> using $($PY --version) ($PY)"

# ---- venv + package ----
if [ ! -x venv/bin/python ]; then
    echo "==> creating venv"
    "$PY" -m venv venv
fi
echo "==> installing VLUT and dependencies${EXTRAS:+ (with the desktop GUI)}"
./venv/bin/pip install -q --upgrade pip
./venv/bin/pip install -q -e ".$EXTRAS"

# ---- PDK descriptor ----
if ! ls pdks/*.yaml >/dev/null 2>&1; then
    echo "NOTE: no PDK descriptor found."
    echo "      cp pdks/example.yaml.template pdks/<your_pdk>.yaml and edit it,"
    echo "      or start the GUI: it opens the Add-PDK dialog."
fi

# ---- launchers on PATH ----
BIN="$HOME/.local/bin"
mkdir -p "$BIN"
# vlut = desktop GUI, vlut-cli = headless lookups / plugin engine,
# vlut-mcp = MCP stdio server for AI agents
TOOLS="vlut-cli vlut-mcp"
[ -n "$EXTRAS" ] && TOOLS="vlut $TOOLS"
for tool in $TOOLS; do
    cat > "$BIN/$tool" <<LAUNCHER
#!/bin/bash
exec "$ROOT/venv/bin/$tool" "\$@"
LAUNCHER
    chmod +x "$BIN/$tool"
done
echo "==> installed launchers in $BIN: $TOOLS"

case ":$PATH:" in
    *":$BIN:"*) ;;
    *)
        echo "NOTE: $BIN is not on your PATH. Add this line to your shell"
        echo "      startup file (e.g. ~/.bashrc) and open a new shell:"
        echo "        export PATH=\"\$HOME/.local/bin:\$PATH\""
        ;;
esac

# ---- Virtuoso ADE plugin auto-load ----
if [ "$PLUGIN" = 1 ]; then
    "$ROOT/virtuoso/install_plugin.sh" || \
        echo "   (skip plugin auto-load; run virtuoso/install_plugin.sh later)"
fi

echo
echo "Done."
[ -n "$EXTRAS" ] && echo "  Desktop GUI : vlut   (or ./start.sh)"
echo "  Command line: vlut-cli list   (docs/USAGE.*.md; agents: skills/vlut/SKILL.md)"
echo "  MCP server  : vlut-mcp        (stdio; register it with your agent)"
if [ "$PLUGIN" = 1 ]; then
    echo "  Virtuoso    : ADE plugin auto-loads on next Virtuoso start (CIW menu: VLUT)"
else
    echo "  Virtuoso    : plugin not registered (run virtuoso/install_plugin.sh to add it)"
fi
echo "  Scratch     : Spectre runs under /tmp/\$USER/vlut_work, plugin sweeps under"
echo "                /tmp/\$USER/vlut_runs (VLUT_WORK_DIR / VLUT_RUN_DIR override)"
