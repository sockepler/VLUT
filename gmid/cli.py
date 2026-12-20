"""vlut-cli: headless engine for the ADE plugin, scripts and AI agents.

LUT lookups (no Spectre, no display; add -h to any of them for options):
  list                          PDKs, devices, corners, available LUTs
  info  <dev>                   grid and validity range of one LUT
  query <dev> --l L --gmid X    operating point (or --vov / --vgs / --idw)
  size  <dev> --l L --gmid X --gm G | --id I     width for a target
  sweep <dev> --l L.. --gmid A:B:STEP            table as CSV
  Common: --vds V --vsb V --corner C --temp T --pdk P --json
          --interp log|linear (default log)   --clamp
  Exit codes: 0 ok, 1 internal, 2 usage, 3 PDK/device/corner/LUT not found,
              4 outside the LUT range, 5 Spectre missing or failed

Netlist / plugin subcommands (interface used by virtuoso/vlut_ade.il):
  scan <netlist_dir> [pdk]      list PDK devices and top nets found (JSON)
  scan-il <netlist_dir> [pdk]   the same as one SKILL list
  run  <job.json>               gm/ID sweep: size -> full sim -> psf per point
  apply <results.json> <index>  emit SKILL that pushes that point's sizes
  pdks                          SKILL-readable PDK/device/LUT inventory
  char <pdk> <corner> <temp> <nproc> <dev...>   characterize LUTs
                                (writes <pdk>_<dev>_<corner>_<temp>C.npz)

job.json:
{
  "netlist_dir": "/path/to/ade/netlist",
  "pdk": "mypdk",                   // optional, default: first
  "corner": "tt",
  "temp": 27,                       // optional LUT temperature
  "w_max": 10e-6,
  "max_iter": 8,
  "outdir": "/path/for/results",    // optional, default
                                    //   $VLUT_RUN_DIR/sweep_<time>
  "parameters": {"CL": "2p"},       // ADE design-variable overrides
  "fixed":  [{"devices": ["M5"], "gmid": 10, "l": 0.7e-6}],
  "sweep":  {"devices": ["M1","M2"], "gmid": [8,12,16,20], "l": 0.5e-6}
}

Files: Spectre scratch goes to $VLUT_WORK_DIR (default /tmp/$USER/vlut_work),
sweep results to $VLUT_RUN_DIR (default /tmp/$USER/vlut_runs); tables are
read from $VLUT_LUT_DIR (default <install>/luts).  `vlut-cli list` prints
the directories in use.
"""
import json
import os
import sys
import traceback

from . import pdk as pdkmod
from .designer import NetlistDesign


def _skill_str(s):
    return '"%s"' % str(s).replace("\\", "/").replace('"', "'")


def scan(netlist_dir, pdk_name=None):
    pdk = pdkmod.get(pdk_name)
    nd = NetlistDesign(netlist_dir, pdk=pdk)
    devs = [dict(subckt=it.subckt or "", name=it.name, model=it.master,
                 w=it.w, l=it.l, m=it.m, count=len(it.paths))
            for it in nd.mos_items]
    print(json.dumps(dict(devices=devs, nets=_top_nets(nd)), indent=1))
    return 0


def _top_nets(nd):
    """Top-level signal nets (for metric/waveform net dropdowns)."""
    nl = nd.dd.netlist
    nets = set()
    for inst in nl.top_instances.values():
        for n in inst.nodes:
            nets.add(n)
    skip = {"0", "gnd", "gnd!", "vss", "vss!", "vdd", "vdd!"}
    out = [n for n in sorted(nets) if n.lower() not in skip]
    return out or sorted(nets)


def scan_il(netlist_dir, pdk_name=None):
    """SKILL-readable scan: ((dev ...) (net ...))."""
    pdk = pdkmod.get(pdk_name)
    nd = NetlistDesign(netlist_dir, pdk=pdk)
    devs = " ".join('"%s"' % it.name for it in nd.mos_items)
    nets = " ".join('"%s"' % n for n in _top_nets(nd))
    print("((%s) (%s))" % (devs, nets))
    return 0


def _match_items(nd, names):
    names = set(names)
    return [it for it in nd.mos_items if it.name in names]


def _sweep_points(job):
    """Expand one or more sweep groups into a list of points.

    Each point is a list of (devices, gmid, l) assignments. Groups are
    combined by 'sweep_mode': 'product' (nested, every combination) or
    'zip' (lockstep, groups advance together). Back-compatible with the
    old single 'sweep' key.
    """
    import itertools
    groups = job.get("sweeps")
    if not groups and job.get("sweep"):
        groups = [job["sweep"]]
    groups = [g for g in (groups or []) if g.get("devices")]
    if not groups:
        return [[]]                      # one point, no sweep assignment
    vlists = [list(g.get("gmid") or [None]) for g in groups]
    mode = job.get("sweep_mode", "product")
    if mode == "zip":
        n = min(len(v) for v in vlists)
        combos = [tuple(v[i] for v in vlists) for i in range(n)]
    else:
        combos = list(itertools.product(*vlists))
    points = []
    for combo in combos:
        assigns = []
        for g, gv in zip(groups, combo):
            assigns.append((g["devices"], gv,
                            float(g["l"]) if g.get("l") else None))
        points.append(assigns)
    return points


def _point_label(assigns):
    return "; ".join("%s=%g" % ("/".join(devs), gv)
                     for devs, gv, _ in assigns if gv is not None) or "-"


def run(jobfile):
    import shutil
    import time
    from . import config
    job = json.load(open(jobfile))
    outdir = job.get("outdir") or os.path.join(
        config.RUN_DIR, time.strftime("sweep_%Y%m%d_%H%M%S"))
    job["outdir"] = outdir
    os.makedirs(outdir, exist_ok=True)
    staging = set()
    pdk = pdkmod.get(job.get("pdk"))
    corner = job.get("corner", pdk.default_corner)
    sweep_points = _sweep_points(job)
    npts = len(sweep_points)
    points = []
    status_path = os.path.join(outdir, "status.txt")

    def status(msg):
        with open(status_path, "a") as f:
            f.write(msg + "\n")
        print(msg, flush=True)

    for i, assigns in enumerate(sweep_points):
        tag = "pt%02d" % i
        label = _point_label(assigns)
        status("[%d/%d] %s sizing..." % (i + 1, npts, label))
        nd = NetlistDesign(job["netlist_dir"], pdk=pdk, corner=corner,
                           w_max=float(job.get("w_max", 10e-6)),
                           temp=job.get("temp"))
        staging.add(nd.dd.dir)
        nd.dd.dir = _repoint(nd, job, tag)
        nd.dd.param_overrides = dict(job.get("parameters") or {})
        for f in job.get("fixed") or []:
            for it in _match_items(nd, f["devices"]):
                it.target_gmid = float(f["gmid"])
                it.target_l = float(f["l"]) if f.get("l") else None
        for devs, gv, lv in assigns:
            if gv is None:
                continue
            for it in _match_items(nd, devs):
                it.target_gmid = float(gv)
                it.target_l = lv
        ok, niter = nd.iterate(max_iter=int(job.get("max_iter", 8)),
                               tol=0.02)
        status("[%d/%d] sized (converged=%s, %d iters), running analyses..."
               % (i + 1, npts, ok, niter))
        psf = nd.dd.run_full(tag)
        sizes = [dict(subckt=it.subckt or "", name=it.name, model=it.master,
                      w=it.w, l=it.l, m=it.m,
                      ids=it.op.get("ids"), gmid=it.op.get("gmid"))
                 for it in nd.mos_items]
        # primary x-axis value for plotting: first swept group's gm/ID
        xval = next((gv for _, gv, _ in assigns if gv is not None), i)
        points.append(dict(index=i, x=xval, label=label,
                           groups=[dict(devices=d, gmid=g, l=l)
                                   for d, g, l in assigns],
                           converged=ok, iters=niter,
                           psf=psf, sizes=sizes,
                           cellinfo={k or "": list(v) for k, v in
                                     nd.cellinfo.items()}))
        status("[%d/%d] done -> %s" % (i + 1, npts, psf))

    res = dict(job=job, points=points)
    with open(os.path.join(outdir, "results.json"), "w") as f:
        json.dump(res, f, indent=1)
    # SKILL-readable summary (single line for lineread):
    # ((index xval label converged psfdir) ...)
    with open(os.path.join(outdir, "results.il"), "w") as f:
        f.write("(" + " ".join(
            "(%d %s %s %s %s)"
            % (p["index"], p["x"] if p["x"] is not None else p["index"],
               _skill_str(p["label"]),
               "t" if p["converged"] else "nil", _skill_str(p["psf"]))
            for p in points) + ")\n")
    for d in staging:                  # every point has its own copy
        shutil.rmtree(d, ignore_errors=True)
    status("ALL DONE")
    return 0


def apply_point(resultsfile, index, outfile=None):
    res = json.load(open(resultsfile))
    pt = res["points"][int(index)]
    by_cell = {}
    for s in pt["sizes"]:
        info = pt["cellinfo"].get(s["subckt"] or "")
        if not info or not info[0]:
            continue
        by_cell.setdefault(tuple(info), []).append(s)
    lines = ["let((cv inst)"]
    for (lib, cell), items in by_cell.items():
        lines.append('cv = dbOpenCellViewByType("%s" "%s" "schematic" nil "a")'
                     % (lib, cell))
        for s in items:
            mpar = "mr" if s["model"].endswith("_ckt") else "m"
            lines.append('inst = dbFindAnyInstByName(cv "%s")' % s["name"])
            lines.append('when(inst '
                         'dbReplaceProp(inst "w" "string" "%.4gu") '
                         'dbReplaceProp(inst "l" "string" "%.4gu") '
                         'dbReplaceProp(inst "%s" "string" "%d"))'
                         % (s["w"] * 1e6, s["l"] * 1e6, mpar, s["m"]))
        lines.append("dbSave(cv)")
        lines.append("dbClose(cv)")
    lines.append("t)")
    skill = "\n".join(lines)
    if outfile:
        open(outfile, "w").write(skill)
    else:
        print(skill)
    return 0


def _repoint(nd, job, tag):
    """Give each sweep point its own work dir (redo the copy)."""
    import shutil
    src = nd.dd.dir
    dst = os.path.join(job["outdir"], "work_" + tag)
    if os.path.exists(dst):
        shutil.rmtree(dst)
    shutil.copytree(src, dst)
    nd.dd.netlist.path = os.path.join(
        dst, os.path.basename(nd.dd.netlist.path))
    nd.dd.input_scs = os.path.join(dst, "input.scs")
    return dst


def pdks():
    """One-line SKILL inventory:
    ((name title (corners...) ((dev polarity (lut-corners...)) ...)) ...)"""
    from .lut import available_luts
    out = []
    for name, p in pdkmod.registry().items():
        luts = available_luts(p)
        devs = " ".join(
            '("%s" "%s" (%s))' % (d, p.mos[d]["polarity"],
                                  " ".join('"%s"' % c for c in
                                           sorted(luts.get(d, []))))
            for d in p.mos)
        out.append('("%s" "%s" (%s) (%s))'
                   % (name, p.title,
                      " ".join('"%s"' % c for c in p.mos_corners), devs))
    print("(" + " ".join(out) + ")")
    return 0


def char(pdk_name, corner, temp, nproc, devices):
    from .char_mos import CharJob
    from . import config
    from .errors import EXIT_NOT_FOUND, EXIT_SIMULATOR
    import shutil
    import time
    pdk = pdkmod.get(pdk_name)
    bad = [d for d in devices if d not in pdk.mos]
    if bad:
        print("unknown devices: %s" % " ".join(bad))
        return 1
    if corner not in pdk.mos_corners:
        print("charend error unknown corner %s (corners: %s)"
              % (corner, " ".join(pdk.mos_corners)), flush=True)
        return EXIT_NOT_FOUND
    if not shutil.which(config.SPECTRE):
        print("charend error '%s' not found on PATH (load the Cadence "
              "environment, e.g. run through `bash -ic`, or set "
              "VLUT_SPECTRE)" % config.SPECTRE, flush=True)
        return EXIT_SIMULATOR
    os.makedirs(config.LUT_DIR, exist_ok=True)
    job = CharJob(devices, corner=corner, temp=float(temp),
                  nproc=int(nproc), pdk=pdk)
    job.start()
    last = -1
    while True:
        p = job.progress()
        if p["done"] != last:
            last = p["done"]
            print("progress %d/%d %s" % (p["done"], p["total"],
                                         p["message"]), flush=True)
        if p["state"] in ("finished", "error", "stopped"):
            for path in job.written:
                print("wrote %s" % path, flush=True)
            print("charend %s %s" % (p["state"], p["message"]), flush=True)
            if p["state"] == "error":
                return EXIT_SIMULATOR
            return 0 if p["state"] == "finished" else 1
        time.sleep(1)


# ------------------------------------------------------------ LUT lookups
AGENT_COMMANDS = ("list", "info", "query", "size", "sweep")

_LABELS = [  # (key, label) in display order
    ("gmid", "gm/ID"), ("vgs", "VGS"), ("vth", "Vth"), ("vov", "Vov"),
    ("vdsat", "Vdsat"), ("id_w", "ID/W"), ("w_per_id", "W/ID"),
    ("gm_w", "gm/W"), ("gds_w", "gds/W"), ("gmb_w", "gmb/W"),
    ("gain", "gm/gds"), ("gain_db", "gm/gds"), ("ft", "fT"),
    ("ft_gmid", "fT*gm/ID"), ("cgg_w", "Cgg/W"), ("cgs_w", "Cgs/W"),
    ("cgd_w", "Cgd/W"), ("cdd_w", "Cdd/W"),
    ("w", "W"), ("m", "m"), ("w_unit", "W unit"), ("l", "L"), ("id", "ID"),
    ("gm", "gm"), ("gds", "gds"), ("gmb", "gmb"), ("ro", "ro"),
    ("cgg", "Cgg"), ("cgs", "Cgs"), ("cgd", "Cgd"), ("cdd", "Cdd"),
]


# per-width units as designers read them (text output only; JSON stays SI)
_PER_WIDTH = {"A/m": (1.0, "uA/um"), "S/m": (1.0, "uS/um"),
              "m/A": (1.0, "um/uA"), "F/m": (1e9, "fF/um")}


def _eng(v, unit=""):
    """Engineering notation with SI prefix, 4 significant digits."""
    if v is None or v != v:
        return "nan"
    if v in (float("inf"), float("-inf")):
        return "%s %s" % (v, unit)
    if unit in _PER_WIDTH:
        return "%.4g %s" % (v * _PER_WIDTH[unit][0], _PER_WIDTH[unit][1])
    if v == 0 or unit in ("dB", "V/V", "1/V", ""):
        return ("%.4g %s" % (v, unit)).rstrip()
    for mul, pre in [(1e12, "T"), (1e9, "G"), (1e6, "M"), (1e3, "k"),
                     (1, ""), (1e-3, "m"), (1e-6, "u"), (1e-9, "n"),
                     (1e-12, "p"), (1e-15, "f"), (1e-18, "a")]:
        if abs(v) >= mul * 0.99995:
            return "%.4g %s%s" % (v / mul, pre, unit)
    return "%.4g %s" % (v, unit)


def _jsonable(o):
    """Replace nan / inf by null so the output is strict JSON."""
    if isinstance(o, float):
        return o if o == o and abs(o) != float("inf") else None
    if isinstance(o, dict):
        return {k: _jsonable(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_jsonable(v) for v in o]
    return o


def _print_table(block, units):
    for key, label in _LABELS:
        if key in block:
            print("  %-9s %s" % (label, _eng(block[key], units.get(key, ""))))


def _print_text(res):
    cmd = res["command"]
    if cmd == "list":
        print("PDK dir : %s\nLUT dir : %s\nwork dir: %s (Spectre scratch)\n"
              "run dir : %s (sweep results)\ninterp  : %s   spectre: %s"
              % (res["pdk_dir"], res["lut_dir"], res["work_dir"],
                 res["run_dir"], res["default_interp"],
                 res["spectre"] or "not on PATH (lookups do not need it)"))
        for p in res["pdks"]:
            print("%s  %s  corners: %s (default %s, %g degC)"
                  % (p["name"], p["title"], " ".join(p["corners"]),
                     p["default_corner"], p["default_temp_c"]))
            for d in p["devices"]:
                by_t = {}
                for f in d["luts"]:
                    by_t.setdefault(f["temp_c"], []).append(f["corner"])
                luts = "; ".join(
                    "%s @ %s degC" % (" ".join(sorted(set(cs))),
                                      "?" if t is None else "%g" % t)
                    for t, cs in sorted(by_t.items(),
                                        key=lambda kv: (kv[0] is None,
                                                        kv[0] or 0)))
                print("  %-6s %smos  L %.4g..%.4g um  vmax %.3g V  "
                      "LUTs: %s  %s"
                      % (d["name"], d["polarity"], d["l_min"] * 1e6,
                         d["l_max"] * 1e6, d["vmax"], luts or "none",
                         d["desc"]))
        return
    temp = "?" if res["temp_c"] is None else "%g" % res["temp_c"]
    print("%s (%smos) %s %s degC  pdk=%s" % (
        res["device"], res["polarity"], res["corner"], temp, res["pdk"]))
    if cmd == "info":
        g = res["grid"]
        print("  LUT      %s" % res["lut_file"])
        print("  W char   %s" % _eng(res["w_char"], "m"))
        print("  L [um]   %s" % " ".join("%.4g" % (x * 1e6) for x in g["l"]))
        print("  VSB [V]  %s" % " ".join("%.4g" % x for x in g["vsb"]))
        for k in ("vds", "vgs"):
            print("  %s [V]  %.4g..%.4g step %.4g (%d points)" % (
                k.upper(), g[k]["min"], g[k]["max"], g[k]["step"],
                g[k]["n"]))
        key = next(k for k in res if k.startswith("gmid_range"))
        print("  %s:" % key.replace("_", " "))
        for r in res[key]:
            print("    L=%-5.4g um  gm/ID %.3g .. %.3g" % (
                r["l"] * 1e6, r["gmid_min"] or 0, r["gmid_max"] or 0))
        for b in res["l_breaks"]:
            print("  WARNING: gain discontinuity between L=%.4gu and %.4gu "
                  "(%.0f -> %.0f): do not interpolate L in between"
                  % (b["l_lo"] * 1e6, b["l_hi"] * 1e6, b["gain_lo"],
                     b["gain_hi"]))
        return
    b = res["bias"]
    print("  bias: L=%s VDS=%.4g V VSB=%.4g V  interp=%s%s" % (
        _eng(b["l"], "m"), b["vds"], b["vsb"], res["interp"],
        "" if b["l_on_grid"] else "  (L off-grid: interpolated)"))
    if cmd == "size":
        print(" sized for %s:" % ", ".join(
            "%s=%s" % (k, _eng(v, res["units"][k]))
            for k, v in res["target"].items()))
        _print_table(res["sized"], res["units"])
        print(" operating point:")
    _print_table(res["point"], res["units"])


def _agent_parser():
    import argparse
    from .lut import INTERP_MODES

    class Parser(argparse.ArgumentParser):
        def error(self, message):
            from .errors import UsageError
            raise UsageError(message, hint=self.format_usage().strip())

    top = Parser(prog="vlut-cli", description="gm/ID LUT lookups")
    sub = top.add_subparsers(dest="cmd", parser_class=Parser)

    def common(p, device=True):
        if device:
            p.add_argument("device", help="device name as printed by "
                                          "`vlut-cli list`")
            p.add_argument("--pdk", help="PDK name (default: first found)")
            p.add_argument("--corner", help="corner (default: PDK default)")
            p.add_argument("--temp", help="table temperature in degC "
                                          "(default: PDK default)")
        p.add_argument("--json", action="store_true",
                       help="machine-readable output on stdout")

    def point(p, many):
        v = " (list a,b,c or range start:stop:step)" if many else ""
        p.add_argument("--l", required=True,
                       help="channel length in metres, e.g. 0.5u" + v)
        g = p.add_mutually_exclusive_group(required=True)
        g.add_argument("--gmid", help="gm/ID [1/V]" + v)
        g.add_argument("--vov", help="Vgs-Vth [V]" + v)
        g.add_argument("--vgs", help="|VGS| [V]" + v)
        g.add_argument("--idw", help="ID/W [A/m == uA/um]" + v)
        p.add_argument("--vds", help="|VDS| [V] (default vmax/2)" + v)
        p.add_argument("--vsb", default="0",
                       help="|VSB| [V] (default 0)" + v)
        p.add_argument("--interp", choices=INTERP_MODES,
                       help="log (default) = geometric along VGS and L, "
                            "accurate in weak inversion and between grid "
                            "lengths; linear = straight-line (the pre-log "
                            "behaviour).  $VLUT_INTERP changes the default")
        p.add_argument("--clamp", action="store_true",
                       help="clamp out-of-grid L/VDS/VSB/VGS/Vov to the "
                            "grid edge (reported in warnings) instead of "
                            "failing")

    common(sub.add_parser("list", help="PDK / device / LUT inventory"),
           device=False)
    common(sub.add_parser("info", help="grid and range of one LUT"))
    p = sub.add_parser("query", help="operating point at one bias")
    common(p)
    point(p, many=False)
    p = sub.add_parser("size", help="width for a target gm or ID")
    common(p)
    point(p, many=False)
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--gm", help="target transconductance [S], e.g. 1m")
    g.add_argument("--id", help="target drain current [A], e.g. 100u")
    p.add_argument("--w-unit-max", help="split into m parallel units no "
                                        "wider than this [m], e.g. 10u")
    p = sub.add_parser("sweep", help="table over lists of L / bias")
    common(p)
    point(p, many=True)
    p.add_argument("--csv", metavar="FILE",
                   help="write the table here ('-' = stdout, the default "
                        "without --json)")
    return top


def agent_main(argv):
    """Run a LUT-lookup subcommand; returns the process exit code."""
    from . import api
    from .errors import VlutError, EXIT_INTERNAL
    as_json = "--json" in argv
    try:
        a = _agent_parser().parse_args(argv)
        num = lambda v: None if v is None else api.parse_si(v)
        if a.cmd == "list":
            res = api.inventory()
        elif a.cmd == "info":
            res = api.lut_info(a.device, a.pdk, a.corner, a.temp)
        else:
            kw = dict(pdk=a.pdk, corner=a.corner, temp=a.temp,
                      interp=a.interp, clamp=a.clamp)
            if a.cmd == "sweep":
                kw.update(l=a.l, gmid=a.gmid, vov=a.vov, vgs=a.vgs,
                          idw=a.idw, vds=a.vds, vsb=a.vsb)
                res = api.sweep(a.device, **kw)
            else:
                kw.update(l=num(a.l), gmid=num(a.gmid), vov=num(a.vov),
                          vgs=num(a.vgs), idw=num(a.idw), vds=num(a.vds),
                          vsb=num(a.vsb))
                if a.cmd == "size":
                    res = api.size(a.device, gm=num(a.gm), id=num(a.id),
                                   w_unit_max=num(a.w_unit_max), **kw)
                else:
                    res = api.query(a.device, **kw)
        if a.cmd == "sweep" and (a.csv or not as_json):
            if a.csv and a.csv != "-":
                with open(a.csv, "w", newline="") as fh:
                    api.rows_to_csv(res, fh)
                res["csv"] = os.path.abspath(a.csv)
            else:
                api.rows_to_csv(res, sys.stdout)
            del res["rows"]
            if not as_json:
                for s in res["skipped"]:
                    print("vlut-cli: skipped: %s" % s["reason"],
                          file=sys.stderr)
        if as_json:
            print(json.dumps(_jsonable(res), indent=1))
        elif a.cmd != "sweep":
            _print_text(res)
        if not as_json:
            for w in res.get("warnings", []):
                print("vlut-cli: warning: %s" % w, file=sys.stderr)
        return 0
    except VlutError as e:
        err, code = e.to_dict(), e.exit_code
    except Exception as e:                     # a bug: keep the traceback
        traceback.print_exc()
        err, code = dict(code="internal", message="%s: %s" % (
            type(e).__name__, e)), EXIT_INTERNAL
    if as_json:
        print(json.dumps(_jsonable(dict(ok=False, error=err)), indent=1))
    print("vlut-cli: error [%s]: %s" % (err["code"], err["message"]),
          file=sys.stderr)
    if err.get("hint"):
        print("vlut-cli: hint: %s" % err["hint"], file=sys.stderr)
    return code


def main():
    if len(sys.argv) > 1 and sys.argv[1] in ("-V", "--version"):
        from . import __version__
        print("vlut %s" % __version__)
        sys.exit(0)
    if len(sys.argv) < 2 or sys.argv[1] in ("-h", "--help", "help"):
        print(__doc__)
        sys.exit(0 if len(sys.argv) > 1 else 2)
    if sys.argv[1] in AGENT_COMMANDS:
        sys.exit(agent_main(sys.argv[1:]))
    try:
        cmd = sys.argv[1]
        if cmd == "scan":
            sys.exit(scan(sys.argv[2],
                          sys.argv[3] if len(sys.argv) > 3 else None))
        if cmd == "scan-il":
            sys.exit(scan_il(sys.argv[2],
                             sys.argv[3] if len(sys.argv) > 3 else None))
        if cmd == "run":
            sys.exit(run(sys.argv[2]))
        if cmd == "apply":
            sys.exit(apply_point(sys.argv[2], sys.argv[3],
                                 sys.argv[4] if len(sys.argv) > 4 else None))
        if cmd == "pdks":
            sys.exit(pdks())
        if cmd == "char":
            sys.exit(char(sys.argv[2], sys.argv[3], sys.argv[4],
                          sys.argv[5], sys.argv[6:]))
        print(__doc__)
        sys.exit(1)
    except Exception:
        traceback.print_exc()
        sys.exit(2)


if __name__ == "__main__":
    main()
