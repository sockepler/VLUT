#!/usr/bin/env bash
# Register (or remove) VLUT auto-load in the user's ~/.cdsinit so the ADE
# plugin loads on every Virtuoso startup. Idempotent; safe if the plugin
# file is missing (the load is guarded). ~/.cdsinit is rewritten in place
# (a symlink and the file mode are kept) and only when its content changes.
#
#   virtuoso/install_plugin.sh              # install auto-load
#   virtuoso/install_plugin.sh --uninstall  # remove it
set -e

HERE=$(cd "$(dirname "$0")" && pwd)
PLUGIN="$HERE/vlut_ade.il"
CDSINIT="${CDSINIT:-$HOME/.cdsinit}"
BEGIN=";; >>> VLUT ADE plugin (managed by install_plugin.sh) >>>"
END=";; <<< VLUT ADE plugin <<<"
TMP="$CDSINIT.vlut.tmp"

# current file without any managed block -> $TMP
strip_block() {
    if [ -f "$CDSINIT" ]; then
        awk -v b="$BEGIN" -v e="$END" '
            $0==b {skip=1} !skip {print} $0==e {skip=0}' "$CDSINIT" > "$TMP"
    else
        : > "$TMP"
    fi
}

# replace the content of ~/.cdsinit by $TMP if it differs
commit() {
    if [ -f "$CDSINIT" ] && cmp -s "$TMP" "$CDSINIT"; then
        rm -f "$TMP"
        return 1
    fi
    cat "$TMP" > "$CDSINIT"
    rm -f "$TMP"
}

if [ "$1" = "--uninstall" ]; then
    strip_block
    commit || true
    echo "==> removed VLUT auto-load from $CDSINIT"
    exit 0
fi

if [ ! -f "$PLUGIN" ]; then
    echo "ERROR: plugin not found at $PLUGIN" >&2
    exit 1
fi

strip_block   # drop an old block first so re-running just updates it
cat >> "$TMP" <<BLOCK
$BEGIN
setShellEnvVar(sprintf(nil "VLUT_ROOT=%s" "$(cd "$HERE/.." && pwd)"))
when(isFile("$PLUGIN") load("$PLUGIN"))
$END
BLOCK

if commit; then
    echo "==> VLUT auto-load added to $CDSINIT"
else
    echo "==> VLUT auto-load already present in $CDSINIT (unchanged)"
fi
echo "    (loads $PLUGIN on Virtuoso startup; CIW menu: VLUT)"
echo "    Restart Virtuoso, or load it now in the CIW:"
echo "      load(\"$PLUGIN\")"
