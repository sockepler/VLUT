"""vlut-mcp: Model Context Protocol server (stdio) for the LUT lookups.

A deliberately small, dependency-free JSON-RPC 2.0 loop: one JSON message
per line on stdin/stdout, as the MCP stdio transport specifies.  It exposes
the functions of gmid.api as tools; it never starts Spectre and never
touches Virtuoso.  Register it with an MCP client as the command
`<install>/venv/bin/vlut-mcp` (no arguments).
"""
import json
import sys

from . import api, __version__
from .errors import VlutError, UsageError

PROTOCOLS = ("2024-11-05", "2025-03-26", "2025-06-18")
MAX_ROWS = 400            # keep sweep answers small; use `vlut-cli sweep --csv`

_NUM = {"type": ["number", "string"]}
_LIST = {"type": ["number", "string", "array"]}


def _props(many, extra=()):
    kind = _LIST if many else _NUM
    tail = (" Accepts a list, 'a,b,c' or 'start:stop:step'." if many else
            " Number or SI string such as '0.5u'.")
    p = {
        "device": {"type": "string", "description": "Device name exactly "
                   "as vlut_list prints it."},
        "l": dict(kind, description="Channel length in metres." + tail),
        "gmid": dict(kind, description="Selector: gm/ID in 1/V." + tail),
        "vov": dict(kind, description="Selector: Vgs-Vth in V." + tail),
        "vgs": dict(kind, description="Selector: |VGS| in V." + tail),
        "idw": dict(kind, description="Selector: ID/W in A/m (= uA/um)."
                    + tail),
        "vds": dict(kind, description="|VDS| in V; default vmax/2." + tail),
        "vsb": dict(kind, description="|VSB| in V; default 0." + tail),
        "corner": {"type": "string", "description": "Default: PDK default."},
        "temp": dict(_NUM, description="Table temperature in degC; "
                     "default: PDK default. vlut_list shows which exist."),
        "pdk": {"type": "string", "description": "Default: first PDK."},
        "interp": {"type": "string", "enum": ["log", "linear"],
                   "description": "log (default) interpolates geometrically "
                   "along VGS and L; linear is the straight-line method, "
                   "several percent off between grid lengths."},
        "clamp": {"type": "boolean", "description": "Clamp out-of-grid "
                  "requests to the grid edge instead of failing."},
    }
    p.update(extra)
    return p


def _schema(props, required):
    return {"type": "object", "properties": props, "required": required,
            "additionalProperties": False}


_ONE = "Give exactly one selector: gmid, vov, vgs or idw. Voltages are " \
       "magnitudes for NMOS and PMOS alike. Results are SI, per metre of " \
       "width (1 A/m = 1 uA/um)."

TOOLS = {
    "vlut_list": (
        "List PDKs, MOS devices, corners and which gm/ID LUTs exist (with "
        "their temperatures), plus the directories in use.",
        _schema({}, []), lambda a: api.inventory()),
    "vlut_info": (
        "Grid of one LUT: lengths, bias ranges, reachable gm/ID range per "
        "length, and length intervals that must not be interpolated.",
        _schema({k: v for k, v in _props(False).items()
                 if k in ("device", "corner", "temp", "pdk")}, ["device"]),
        lambda a: api.lut_info(**a)),
    "vlut_query": (
        "Operating point of a MOS device at one length and bias: VGS, Vth, "
        "Vov, Vdsat, ID/W, W per unit current, gm/W, gds/W, intrinsic gain, "
        "fT, capacitances per width. " + _ONE,
        _schema(_props(False), ["device", "l"]),
        lambda a: api.query(**_nums(a))),
    "vlut_size": (
        "Width of a MOS device for a target gm (S) or drain current id (A) "
        "at the selected operating point, with absolute gm, gds, ro and "
        "capacitances. " + _ONE,
        _schema(_props(False, {
            "gm": dict(_NUM, description="Target gm in S, e.g. '1m'."),
            "id": dict(_NUM, description="Target drain current in A."),
            "w_unit_max": dict(_NUM, description="Split into m parallel "
                               "units no wider than this, in metres."),
        }), ["device", "l"]),
        lambda a: api.size(**_nums(a))),
    "vlut_sweep": (
        "Table of operating points over lists of length, bias and one "
        "selector (at most %d rows; for more use `vlut-cli sweep --csv`). "
        % MAX_ROWS + _ONE,
        _schema(_props(True), ["device", "l"]), lambda a: _sweep(a)),
}


def _nums(a):
    keep = ("device", "corner", "pdk", "interp", "clamp")
    return {k: (v if k in keep else api.parse_si(v)) for k, v in a.items()}


def _sweep(a):
    res = api.sweep(**a)
    if res["n_rows"] > MAX_ROWS:
        raise UsageError(
            "sweep has %d rows, more than the %d this tool returns"
            % (res["n_rows"], MAX_ROWS),
            hint="narrow the lists, or run `vlut-cli sweep ... --csv FILE`")
    return res


def _clean(o):
    if isinstance(o, float):
        return o if o == o and abs(o) != float("inf") else None
    if isinstance(o, dict):
        return {k: _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    return o


def _call(params):
    name, args = params.get("name"), params.get("arguments") or {}
    if name not in TOOLS:
        raise KeyError(name)
    try:
        body, bad = TOOLS[name][2](dict(args)), False
    except VlutError as e:
        body, bad = dict(ok=False, error=e.to_dict()), True
    except TypeError as e:               # unknown / missing argument
        body, bad = dict(ok=False, error=dict(code="usage",
                                              message=str(e))), True
    return {"content": [{"type": "text",
                         "text": json.dumps(_clean(body), indent=1)}],
            "isError": bad}


def handle(msg):
    """One JSON-RPC message in, response dict out (None for notifications)."""
    mid, method = msg.get("id"), msg.get("method")
    if mid is None or method is None:
        return None
    try:
        if method == "initialize":
            want = (msg.get("params") or {}).get("protocolVersion")
            result = {
                "protocolVersion": want if want in PROTOCOLS
                else PROTOCOLS[-1],
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "vlut", "version": __version__},
                "instructions": "gm/ID lookup tables for MOS sizing. Start "
                "with vlut_list, then vlut_info for the valid ranges.",
            }
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            # every tool only reads local table files: clients may run
            # them without asking
            result = {"tools": [
                {"name": n, "description": d, "inputSchema": s,
                 "annotations": {"readOnlyHint": True,
                                 "idempotentHint": True,
                                 "openWorldHint": False}}
                for n, (d, s, _) in TOOLS.items()]}
        elif method == "tools/call":
            result = _call(msg.get("params") or {})
        else:
            return {"jsonrpc": "2.0", "id": mid, "error": {
                "code": -32601, "message": "method not found: %s" % method}}
    except KeyError as e:
        return {"jsonrpc": "2.0", "id": mid, "error": {
            "code": -32602, "message": "unknown tool: %s" % e}}
    except Exception as e:
        return {"jsonrpc": "2.0", "id": mid, "error": {
            "code": -32603, "message": "%s: %s" % (type(e).__name__, e)}}
    return {"jsonrpc": "2.0", "id": mid, "result": result}


def main():
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            out = handle(json.loads(line))
        except ValueError:
            out = {"jsonrpc": "2.0", "id": None, "error": {
                "code": -32700, "message": "parse error"}}
        if out is not None:
            sys.stdout.write(json.dumps(out) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
