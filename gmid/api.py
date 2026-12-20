"""Scripting / agent API on top of the LUTs: plain dicts in, plain dicts out.

No Qt, no Spectre, no printing: everything here reads the pre-generated
LUTs only, so it works headless and returns in milliseconds.  The CLI
(`vlut-cli query|size|sweep|info|list`) and the MCP server are thin
wrappers around these functions.

Conventions
  * SI units everywhere: L and W in metres, currents in A, gm in S, C in F.
  * Voltages are magnitudes, the same for NMOS and PMOS: vgs = |VGS|,
    vds = |VDS|, vsb = |VSB| (reverse body bias).
  * Width-normalised results end in `_w` (per metre of W).
    1 A/m == 1 uA/um, 1 S/m == 1 uS/um, 1 F/m == 1 fF/um * 1e-9.
  * Requests outside the LUT grid raise OutOfRangeError.  clamp=True moves
    them to the grid edge instead and says so in `warnings`.
  * interp: "log" (default; geometric along VGS and L) or "linear".
  * temp: temperature of the table in degC; default is the PDK's default
    temperature.  Every result names the table's temperature in `temp_c`.
"""
import math
import re
import shutil

import numpy as np

from . import config
from . import pdk as pdkmod
from .errors import NotFoundError, UsageError, OutOfRangeError
from .lut import MosLUT, lut_files, IDW_ON, _interp

SELECTORS = ("gmid", "vov", "vgs", "idw")

# name -> unit of every per-point result (also the CSV column order)
POINT_UNITS = {
    "gmid": "1/V", "vgs": "V", "vth": "V", "vov": "V", "vdsat": "V",
    "id_w": "A/m", "w_per_id": "m/A", "gm_w": "S/m", "gds_w": "S/m",
    "gmb_w": "S/m", "gain": "V/V", "gain_db": "dB", "ft": "Hz",
    "ft_gmid": "Hz/V", "cgg_w": "F/m", "cgs_w": "F/m", "cgd_w": "F/m",
    "cdd_w": "F/m",
}
SIZE_UNITS = {
    "w": "m", "l": "m", "id": "A", "gm": "S", "gds": "S", "gmb": "S",
    "ro": "ohm", "cgg": "F", "cgs": "F", "cgd": "F", "cdd": "F",
    "m": "", "w_unit": "m",
}

_SI = {"T": 1e12, "G": 1e9, "M": 1e6, "k": 1e3, "K": 1e3, "": 1.0,
       "m": 1e-3, "u": 1e-6, "n": 1e-9, "p": 1e-12, "f": 1e-15, "a": 1e-18}
_NUM = re.compile(r"^\s*([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)\s*"
                  r"([TGMkKmunpfa]?)\s*$")


def parse_si(text):
    """'0.5u' / '100n' / '2.5e-6' / 12 -> float (SI suffixes, no unit)."""
    if isinstance(text, bool) or text is None:
        raise UsageError("not a number: %r" % (text,))
    if isinstance(text, (int, float)):
        return float(text)
    m = _NUM.match(str(text).replace("µ", "u"))
    if not m:
        raise UsageError("not a number: %r" % (text,),
                         hint="examples: 0.5u  180n  1.2  2.5e-6")
    return float(m.group(1)) * _SI[m.group(2)]


def parse_values(text):
    """List of numbers: '8,10,12', or a range 'start:stop:step' (inclusive).

    Both forms accept SI suffixes ('0.18u,0.5u', '0.1:0.4:50m') and can be
    mixed with commas.  Lists / tuples / single numbers pass through.
    """
    if isinstance(text, (list, tuple)):
        return [parse_si(v) for v in text]
    if isinstance(text, (int, float)):
        return [float(text)]
    out = []
    for tok in str(text).split(","):
        tok = tok.strip()
        if not tok:
            continue
        if ":" in tok:
            parts = [parse_si(p) for p in tok.split(":")]
            if len(parts) != 3 or parts[2] <= 0 or parts[1] < parts[0]:
                raise UsageError("bad range %r" % tok,
                                 hint="use start:stop:step with step > 0, "
                                      "e.g. 5:25:1")
            n = int(math.floor((parts[1] - parts[0]) / parts[2] + 1e-9)) + 1
            out += [parts[0] + i * parts[2] for i in range(n)]
        else:
            out.append(parse_si(tok))
    if not out:
        raise UsageError("empty value list: %r" % (text,))
    return out


# ------------------------------------------------------------------ lookup
def _resolve(dev, pdk=None, corner=None, temp=None):
    p = pdkmod.get(pdk)
    if dev not in p.mos:
        # tolerate the mismatch-wrapper name and a case slip
        base = dev[:-4] if dev.endswith("_ckt") else dev
        match = [d for d in p.mos if d.lower() == base.lower()]
        if not match:
            raise NotFoundError(
                "unknown device '%s' in PDK %s (devices: %s)"
                % (dev, p.name, ", ".join(p.mos) or "none"))
        dev = match[0]
    corner = corner or p.default_corner
    if corner not in p.mos_corners:
        raise NotFoundError(
            "unknown corner '%s' for PDK %s (corners: %s)"
            % (corner, p.name, ", ".join(p.mos_corners)))
    if temp is not None:
        temp = parse_si(temp)
    return p, dev, corner, MosLUT.get(dev, corner, p, temp)


def _selector(kw):
    given = {k: kw[k] for k in SELECTORS if kw.get(k) is not None}
    if len(given) != 1:
        raise UsageError(
            "give exactly one operating-point selector: gmid, vov, vgs or "
            "idw (got %s)" % (", ".join(given) or "none"))
    return given


def _point(q, lut):
    """Legacy query dict -> width-normalised, unit-explicit point."""
    W = lut.W
    gain = q["gain"]
    return {
        "gmid": q["gmid"], "vgs": q["vgs"], "vth": q["vth"],
        "vov": q["vov"], "vdsat": q["vdsat"],
        "id_w": q["ids"] / W,
        "w_per_id": W / q["ids"] if q["ids"] > 0 else float("inf"),
        "gm_w": q["gm"] / W, "gds_w": q["gds"] / W, "gmb_w": q["gmbs"] / W,
        "gain": gain,
        "gain_db": 20 * math.log10(gain) if gain > 0 else float("-inf"),
        "ft": q["ft"], "ft_gmid": q["ftgmid"],
        "cgg_w": q["cgg"] / W, "cgs_w": q["cgs"] / W, "cgd_w": q["cgd"] / W,
        "cdd_w": q["cdd"] / W,
    }


def _l_notes(lut, L, notes, interp):
    on_grid, more = lut.l_notes(L, interp)
    notes += [n for n in more if n not in notes]
    return on_grid


def _temp_notes(p, lut, temp, notes):
    """Say so when the answer comes from a table at another temperature
    than the PDK default without the caller having asked for it."""
    if (temp is None and lut.temp is not None
            and abs(lut.temp - p.default_temp) > 1e-6):
        notes.append(
            "the only %s %s table is at %g degC, not the PDK default "
            "%g degC" % (lut.dev, lut.corner, lut.temp, p.default_temp))


def _head(command, p, dev, corner, lut, interp):
    return {
        "ok": True, "command": command, "pdk": p.name, "device": dev,
        "polarity": lut.polarity, "corner": corner, "temp_c": lut.temp,
        "interp": interp,
    }


# -------------------------------------------------------------- inventory
def inventory():
    """All PDKs: devices, corners, which LUTs exist, where they come from."""
    out = []
    for name, p in pdkmod.registry().items():
        files = lut_files(p)
        devs = []
        for d, m in p.mos.items():
            mine = [f for f in files if f["dev"] == d]
            devs.append({
                "name": d, "polarity": m["polarity"], "desc": m["desc"],
                "vmax": m["vmax"],
                "l_min": min(m["Ls"]) * 1e-6, "l_max": max(m["Ls"]) * 1e-6,
                "lut_corners": sorted({f["corner"] for f in mine}),
                "luts": [{"corner": f["corner"], "temp_c": f["temp"],
                          "file": f["path"]} for f in mine],
            })
        out.append({
            "name": name, "title": p.title, "descriptor": p.path,
            "model_lib": p.model_lib, "corners": list(p.mos_corners),
            "default_corner": p.default_corner,
            "default_temp_c": p.default_temp, "devices": devs,
        })
    return {"ok": True, "command": "list", "pdk_dir": config.PDK_DIR,
            "lut_dir": config.LUT_DIR, "work_dir": config.WORK_DIR,
            "run_dir": config.RUN_DIR,
            "default_interp": config.DEFAULT_INTERP,
            "spectre": shutil.which(config.SPECTRE), "pdks": out}


def lut_info(device, pdk=None, corner=None, temp=None):
    """Grid and validity range of one LUT."""
    p, dev, corner, lut = _resolve(device, pdk, corner, temp)
    vds = lut.vmax / 2
    per_l = []
    for L in lut.L:
        s = lut._slice(L, float(lut.VSB[0]), vds)
        on = s["ids"] / lut.W > IDW_ON
        g = (s["gm"] / np.maximum(s["ids"], 1e-30))[on]
        per_l.append({"l": float(L),
                      "gmid_min": float(g.min()) if g.size else None,
                      "gmid_max": float(g.max()) if g.size else None})
    out = _head("info", p, dev, corner, lut, None)
    del out["interp"]
    out.update({
        "lut_file": lut.path, "w_char": lut.W, "vmax": lut.vmax,
        "grid": {
            "l": [float(x) for x in lut.L],
            "vsb": [float(x) for x in lut.VSB],
            "vds": {"min": float(lut.VDS[0]), "max": float(lut.VDS[-1]),
                    "step": float(lut.VDS[1] - lut.VDS[0]),
                    "n": int(len(lut.VDS))},
            "vgs": {"min": float(lut.VGS[0]), "max": float(lut.VGS[-1]),
                    "step": float(lut.VGS[1] - lut.VGS[0]),
                    "n": int(len(lut.VGS))},
        },
        "gmid_range_at_vds_%.3g_vsb_%.3g" % (vds, float(lut.VSB[0])): per_l,
        "l_breaks": [{"l_lo": lo, "l_hi": hi, "gain_lo": a, "gain_hi": b}
                     for lo, hi, a, b in lut.l_breaks()],
        "selectors": list(SELECTORS),
        "units": dict(POINT_UNITS),
    })
    return out


# ------------------------------------------------------------------ query
def query(device, l, gmid=None, vov=None, vgs=None, idw=None, vds=None,
          vsb=0.0, pdk=None, corner=None, temp=None, interp=None,
          clamp=False):
    """Operating point of `device` at length `l`, selected by ONE of
    gmid [1/V], vov [V], vgs [V] or idw [A/m].  vds defaults to vmax/2."""
    return _query(device, l, gmid, vov, vgs, idw, vds, vsb, pdk, corner,
                  temp, interp, clamp)[0]


def _query(device, l, gmid, vov, vgs, idw, vds, vsb, pdk, corner, temp,
           interp, clamp):
    p, dev, corner, lut = _resolve(device, pdk, corner, temp)
    interp = _interp(interp)
    sel = _selector(dict(gmid=gmid, vov=vov, vgs=vgs, idw=idw))
    vds = lut.vmax / 2 if vds is None else float(vds)
    notes = []
    _temp_notes(p, lut, temp, notes)
    q = lut.query(float(l), float(vsb), vds, strict=not clamp,
                  interp=interp, notes=notes, **sel)
    on_grid = _l_notes(lut, float(l), notes, interp)
    out = _head("query", p, dev, corner, lut, interp)
    out.update({
        "bias": {"l": float(l), "vds": vds, "vsb": float(vsb),
                 "l_on_grid": on_grid},
        "selector": sel, "point": _point(q, lut),
        "units": dict(POINT_UNITS), "warnings": notes,
    })
    return out, lut


def size(device, l, gm=None, id=None, gmid=None, vov=None, vgs=None, idw=None,
         vds=None, vsb=0.0, w_unit_max=None, pdk=None, corner=None,
         temp=None, interp=None, clamp=False):
    """Width (and absolute small-signal values) for a target gm [S] or
    drain current id [A] at the selected operating point.

    w_unit_max [m]: if given, the device is split into m equal parallel
    units no wider than this (m and w_unit are reported).
    """
    if (gm is None) == (id is None):
        raise UsageError("give exactly one target: gm [S] or id [A]")
    target = gm if gm is not None else id
    if not target > 0:
        raise UsageError("the gm / id target must be > 0")
    out, lut = _query(device, l, gmid, vov, vgs, idw, vds, vsb, pdk, corner,
                      temp, interp, clamp)
    pt = out["point"]
    per_w = pt["gm_w"] if gm is not None else pt["id_w"]
    if not per_w > 0:
        raise OutOfRangeError(
            "the device carries no %s at this operating point"
            % ("gm" if gm is not None else "current"))
    w = target / per_w
    sized = {
        "w": w, "l": float(l), "id": pt["id_w"] * w, "gm": pt["gm_w"] * w,
        "gds": pt["gds_w"] * w, "gmb": pt["gmb_w"] * w,
        "ro": 1.0 / (pt["gds_w"] * w) if pt["gds_w"] > 0 else float("inf"),
        "cgg": pt["cgg_w"] * w, "cgs": pt["cgs_w"] * w,
        "cgd": pt["cgd_w"] * w, "cdd": pt["cdd_w"] * w,
    }
    w_unit = w
    if w_unit_max is not None:
        if not w_unit_max > 0:
            raise UsageError("w_unit_max must be > 0")
        sized["m"] = max(1, int(math.ceil(w / w_unit_max - 1e-9)))
        w_unit = sized["w_unit"] = w / sized["m"]
    w_char = lut.W
    if w_unit < 0.1 * w_char:
        out["warnings"].append(
            "unit width %.3gu is far below the characterised width %.3gu: "
            "narrow-width effects (and narrow-W model bins) are not in the "
            "LUT; verify with a simulation"
            % (w_unit * 1e6, w_char * 1e6))
    out["command"] = "size"
    out["target"] = {"gm": gm} if gm is not None else {"id": id}
    out["sized"] = sized
    out["units"] = dict(POINT_UNITS, **SIZE_UNITS)
    return out


def sweep(device, l, gmid=None, vov=None, vgs=None, idw=None, vds=None,
          vsb=0.0, pdk=None, corner=None, temp=None, interp=None,
          clamp=False):
    """Table over the cartesian product of the given lists.

    l, vds, vsb and the selector each accept a number, a list, or a string
    understood by parse_values().  Points outside the LUT are skipped and
    reported in `skipped`; OutOfRangeError is raised only if none is left.
    """
    p, dev, corner, lut = _resolve(device, pdk, corner, temp)
    interp = _interp(interp)
    sel = _selector(dict(gmid=gmid, vov=vov, vgs=vgs, idw=idw))
    key = next(iter(sel))
    ls = parse_values(l)
    vdss = [lut.vmax / 2] if vds is None else parse_values(vds)
    vsbs = parse_values(vsb)
    vals = parse_values(sel[key])
    notes, rows, skipped = [], [], []
    _temp_notes(p, lut, temp, notes)
    for L in ls:
        _l_notes(lut, L, notes, interp)
        for vd in vdss:
            for vb in vsbs:
                for v in vals:
                    try:
                        q = lut.query(L, vb, vd, strict=not clamp,
                                      interp=interp, notes=notes,
                                      **{key: v})
                    except OutOfRangeError as e:
                        skipped.append({"l": L, "vds": vd, "vsb": vb,
                                        key: v, "reason": e.message})
                        continue
                    row = {"l": L, "vds": vd, "vsb": vb}
                    row.update(_point(q, lut))
                    rows.append(row)
    if not rows:
        raise OutOfRangeError(
            "no sweep point lies inside the LUT (%d skipped); first: %s"
            % (len(skipped), skipped[0]["reason"] if skipped else "-"))
    out = _head("sweep", p, dev, corner, lut, interp)
    out.update({
        "swept": key, "columns": ["l", "vds", "vsb"] + list(POINT_UNITS),
        "units": dict(POINT_UNITS, l="m", vds="V", vsb="V"),
        "n_rows": len(rows), "rows": rows, "skipped": skipped,
        "warnings": sorted(set(notes)),
    })
    return out


def rows_to_csv(result, fh):
    """Write a sweep() result as CSV (header = column names, SI units)."""
    import csv
    w = csv.writer(fh, lineterminator="\n")
    w.writerow(result["columns"])
    for r in result["rows"]:
        w.writerow(["%.9g" % r[c] for c in result["columns"]])
