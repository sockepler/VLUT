"""LUT loading, interpolation, derived quantities and inverse lookups."""
import os
import glob
import math

import numpy as np

from . import config
from .config import INTERP_MODES
from .errors import LutNotFoundError, OutOfRangeError, UsageError
from .pdk import parse_lut_name

# quantities that scale with W and stay positive: in interp="log" mode they
# are interpolated geometrically (exact for exponential / power-law
# behaviour, i.e. weak inversion along VGS and scaling along L)
LOG_PARAMS = ("ids", "gm", "gds", "gmbs", "cgg", "cgs", "cgd", "cgb",
              "cdd", "css")

# a bias point counts as conducting above this ID/W: 1e-9 A/m = 1 fA/um.
# Below it gm/ID is numerical noise and the point is left out of curves
# and of the gm/ID and ID/W inversions.
IDW_ON = 1e-9

# derived expressions available to plots/queries.  Each maps to a function
# of the raw parameter dict (per-width quantities use W of the LUT).
DERIVED = {
    "gmid":  ("gm/ID [1/V]",        lambda p: p["gm"] / _c(p["ids"])),
    "idw":   ("ID/W [A/m]",         lambda p: p["ids"] / p["W"]),
    "gm":    ("gm [S]",             lambda p: p["gm"]),
    "gmw":   ("gm/W [S/m]",         lambda p: p["gm"] / p["W"]),
    "ids":   ("ID [A]",             lambda p: p["ids"]),
    "gds":   ("gds [S]",            lambda p: p["gds"]),
    "gain":  ("gm/gds (本征增益)",   lambda p: p["gm"] / _c(p["gds"])),
    "ft":    ("fT [Hz]",            lambda p: p["gm"] / (2 * math.pi * _c(p["cgg"]))),
    "vth":   ("Vth [V]",            lambda p: p["vth"]),
    "vdsat": ("Vdsat [V]",          lambda p: p["vdsat"]),
    "vov":   ("Vov=Vgs-Vth [V]",    lambda p: p["vgs"] - p["vth"]),
    "vgs":   ("Vgs [V]",            lambda p: p["vgs"]),
    "cgg":   ("Cgg [F]",            lambda p: p["cgg"]),
    "cggw":  ("Cgg/W [F/m]",        lambda p: p["cgg"] / p["W"]),
    "cgsw":  ("Cgs/W [F/m]",        lambda p: p["cgs"] / p["W"]),
    "cgdw":  ("Cgd/W [F/m]",        lambda p: p["cgd"] / p["W"]),
    "cddw":  ("Cdd/W [F/m]",        lambda p: p["cdd"] / p["W"]),
    "gmbs":  ("gmb [S]",            lambda p: p["gmbs"]),
    "ftgmid": ("fT*gm/ID [Hz/V]",   lambda p: p["gm"] / (2 * math.pi * _c(p["cgg"])) * p["gm"] / _c(p["ids"])),
}


def _c(a, floor=1e-30):
    """Clamp away from zero to avoid division blowups."""
    return np.maximum(a, floor)


def _interp(interp):
    interp = config.DEFAULT_INTERP if interp is None else interp
    if interp not in INTERP_MODES:
        raise UsageError("interp must be one of %s (got %r)"
                         % (" / ".join(INTERP_MODES), interp))
    return interp


def stored_temp(path):
    """Characterization temperature [degC] stored inside a table file, or
    None (unreadable file, or a table that predates the field)."""
    try:
        with np.load(path, allow_pickle=False) as z:
            return float(z["temp"]) if "temp" in z.files else None
    except Exception:
        return None


def lut_files(pdk, read_temp=True):
    """Every table of one PDK: [{dev, corner, temp, path, legacy}].

    Tables are named <pdk>_<dev>_<corner>_<T>C.npz.  The older name
    without the temperature is still read (legacy=True); its temperature
    is taken from inside the file when read_temp is set, else left None.
    """
    out, pre = [], pdk.name + "_"
    for fn in sorted(glob.glob(os.path.join(config.LUT_DIR, pre + "*.npz"))):
        dev, corner, temp = parse_lut_name(os.path.basename(fn)[len(pre):-4])
        if dev not in pdk.mos:        # another PDK sharing the name prefix
            continue
        legacy = temp is None
        if legacy and read_temp:
            temp = stored_temp(fn)
        out.append(dict(dev=dev, corner=corner, temp=temp, path=fn,
                        legacy=legacy))
    return out


def available_luts(pdk):
    """dev -> [corners] that have a table (at any temperature)."""
    out = {}
    for f in lut_files(pdk, read_temp=False):
        corners = out.setdefault(f["dev"], [])
        if f["corner"] not in corners:
            corners.append(f["corner"])
    return out


def available_temps(pdk):
    """Sorted temperatures [degC] for which this PDK has any table."""
    return sorted({f["temp"] for f in lut_files(pdk)
                   if f["temp"] is not None})


def find_lut(pdk, dev, corner, temp=None):
    """Path of the table for (dev, corner) at temp [degC].

    temp=None asks for the PDK's default temperature; a table stored under
    the older name without a temperature also answers that request.
    """
    cands = [f for f in lut_files(pdk, read_temp=False)
             if f["dev"] == dev and f["corner"] == corner]
    for f in cands:                   # open only this corner's old files
        if f["legacy"]:
            f["temp"] = stored_temp(f["path"])
    want = pdk.default_temp if temp is None else float(temp)
    for legacy in (False, True):
        for f in cands:
            if (f["legacy"] == legacy and f["temp"] is not None
                    and abs(f["temp"] - want) < 1e-6):
                return f["path"]
    if temp is None:
        for f in cands:
            if f["legacy"]:
                return f["path"]
    cmd = "vlut-cli char %s %s %g <nproc> %s" % (pdk.name, corner, want, dev)
    temps = sorted({f["temp"] for f in cands if f["temp"] is not None})
    if temps:
        raise LutNotFoundError(
            "no %g degC LUT for %s %s %s; tables exist for %s degC"
            % (want, pdk.name, dev, corner,
               ", ".join("%g" % t for t in temps)),
            hint="select one with temp= (--temp), or generate the missing "
                 "one: " + cmd, available_temps=temps)
    raise LutNotFoundError(
        "LUT not found: %s (run characterization first)"
        % pdk.lut_path(dev, corner, want), hint=cmd)


class MosLUT:
    _cache = {}

    @classmethod
    def get(cls, dev, corner, pdk=None, temp=None):
        """Table for (dev, corner) at temp [degC] (None: PDK default).
        Cached per file; a regenerated file is reloaded."""
        from . import pdk as pdkmod
        pdk = pdk or pdkmod.get()
        path = find_lut(pdk, dev, corner, temp)
        mtime = os.path.getmtime(path)
        hit = cls._cache.get(path)
        if hit is None or hit[0] != mtime:
            hit = cls._cache[path] = (mtime, cls(path, dev, corner))
        return hit[1]

    def __init__(self, path, dev, corner):
        self.dev, self.corner = dev, corner
        self.path = path
        with np.load(path, allow_pickle=False) as z:
            # characterization temperature [degC]; None for tables that
            # predate the field
            self.temp = float(z["temp"]) if "temp" in z.files else None
            self.L = z["L"]          # meters
            self.VSB = z["VSB"]
            self.VDS = z["VDS"]
            self.VGS = z["VGS"]
            self.W = float(z["W"])
            self.vmax = float(z["vmax"])
            self.polarity = str(z["polarity"])
            self.raw = {p: z[p].astype(np.float64)
                        for p in config.MOS_PARAMS}

    # ---- low level: slice at (L, VSB, VDS), keep the VGS axis.  VSB and
    # VDS are interpolated linearly; L linearly or (interp="log") log-log
    def _slice(self, L, vsb, vds, interp=None):
        out = {}
        logl = _interp(interp) == "log"
        for p, cube in self.raw.items():
            a = _interp_axis(cube, self.L, L, axis=0,
                             logx=logl, logy=logl and p in LOG_PARAMS)
            a = _interp_axis(a, self.VSB, vsb, axis=0)
            a = _interp_axis(a, self.VDS, vds, axis=0)
            out[p] = a  # 1-D over VGS
        out["vgs"] = self.VGS.copy()
        out["W"] = self.W
        return out

    def curve(self, xexpr, yexpr, L, vsb, vds, interp=None):
        s = self._slice(L, vsb, vds, interp)
        x = DERIVED[xexpr][1](s)
        y = DERIVED[yexpr][1](s)
        ok = s["ids"] / self.W > IDW_ON       # drop off-state points
        return x[ok], y[ok]

    def check_bias(self, L, vsb, vds):
        """Raise OutOfRangeError unless (L, VSB, VDS) lies inside the grid."""
        for e in self._bias_errors(L, vsb, vds):
            raise e

    def _bias_errors(self, L, vsb, vds):
        out = []
        for name, val, grid, unit, scale in (
                ("L", L, self.L, "um", 1e6), ("vsb", vsb, self.VSB, "V", 1),
                ("vds", vds, self.VDS, "V", 1)):
            lo, hi = float(grid[0]), float(grid[-1])
            tol = 1e-9 * max(abs(lo), abs(hi))
            if not lo - tol <= val <= hi + tol:
                hint = None
                if val < 0:
                    hint = ("voltages are magnitudes (PMOS: |VSD|, |VSG|, "
                            "|VBS|); pass positive numbers")
                elif name == "L" and val >= 1e-3:
                    hint = "L is in metres: write 0.5u or 0.5e-6, not 0.5"
                out.append(OutOfRangeError(
                    "%s=%.6g %s is outside the %s %s LUT grid [%.6g, %.6g] %s"
                    % (name, val * scale, unit, self.dev, self.corner,
                       lo * scale, hi * scale, unit),
                    hint=hint, parameter=name, value=float(val),
                    valid=[lo, hi]))
        return out

    # ---- point query at given gm/id (or vgs / vov / id per width)
    def query(self, L, vsb, vds, gmid=None, vgs=None, vov=None, idw=None,
              strict=True, interp=None, notes=None):
        """Operating point at (L, VSB, VDS) selected by ONE of
        gmid [1/V], vgs [V], vov [V] or idw [A/m].  All voltages are
        magnitudes (PMOS: |VSG|, |VSD|, |VBS|); L in metres.

        strict: a request outside the grid raises OutOfRangeError.
        strict=False clamps it to the grid edge instead, returns the VGS
        actually used and records each clamp in notes.
        interp: "log" interpolates W-proportional quantities geometrically
        along VGS and L (and L on a log axis), which removes most of the
        weak-inversion and off-grid-L error of "linear"; None takes
        config.DEFAULT_INTERP (log unless VLUT_INTERP says otherwise).
        notes: optional list that receives human-readable warnings.
        """
        interp = _interp(interp)
        given = [k for k, v in (("gmid", gmid), ("vgs", vgs), ("vov", vov),
                                ("idw", idw)) if v is not None]
        if len(given) != 1:
            raise UsageError("give exactly one of gmid / vgs / vov / idw "
                             "(got %s)" % (", ".join(given) or "none"))
        if notes is None:
            notes = []
        for e in self._bias_errors(L, vsb, vds):
            if strict:
                raise e
            notes.append("clamped to the grid edge: " + e.message)
        log = interp == "log"
        s = self._slice(L, vsb, vds, interp)
        grid = s["vgs"]
        where = "%s %s L=%.4gu VDS=%.4g VSB=%.4g" % (
            self.dev, self.corner, L * 1e6, vds, vsb)
        if vgs is None:
            on = s["ids"] / self.W > IDW_ON
            if gmid is not None or idw is not None:
                if on.sum() < 2:
                    raise OutOfRangeError(
                        "no conducting bias point at %s (ID/W <= %g A/m "
                        "on the whole VGS axis)" % (where, IDW_ON),
                        hint="VDS=0 carries no current; use VDS > 0")
            if gmid is not None:
                g, gv = (s["gm"] / _c(s["ids"]))[on], grid[on]
                # gm/ID falls with VGS: search right of its maximum only,
                # so a non-monotonic leakage tail cannot corrupt the result
                k = int(np.argmax(g))
                vgs = _crossing(gv[k:], g[k:], gmid, log, "gm/ID", "1/V",
                                where, notes)
            elif idw is not None:
                vgs = _crossing(grid[on], (s["ids"] / self.W)[on], idw, log,
                                "ID/W", "A/m", where, notes)
            else:
                vgs = _crossing(grid, grid - s["vth"], vov, False,
                                "Vov", "V", where, notes,
                                clamp=not strict)
        elif not grid[0] <= vgs <= grid[-1]:
            if strict:
                raise OutOfRangeError(
                    "vgs=%.6g V is outside the LUT grid [%.6g, %.6g] V at %s"
                    % (vgs, grid[0], grid[-1], where),
                    hint="voltages are magnitudes" if vgs < 0 else None,
                    parameter="vgs", value=float(vgs),
                    valid=[float(grid[0]), float(grid[-1])])
            notes.append("clamped to the grid edge: vgs=%.6g V is outside "
                         "[%.6g, %.6g] V" % (vgs, grid[0], grid[-1]))
            vgs = float(min(max(vgs, grid[0]), grid[-1]))
        res = {}
        for p in config.MOS_PARAMS:
            res[p] = _interp_point(grid, s[p], vgs, log and p in LOG_PARAMS)
        res["vgs"] = float(vgs)
        d = dict(res)
        d["W"] = self.W
        arr = {k: np.asarray(v) for k, v in d.items()}
        for name, (_, fn) in DERIVED.items():
            try:
                res[name] = float(fn(arr))
            except Exception:
                res[name] = float("nan")
        res["W_char"] = self.W
        return res

    lookup = query                     # earlier name of the checked query

    def l_breaks(self, drop=0.7):
        """L intervals where the intrinsic gain falls as L grows.

        gm/gds normally rises with L.  A drop between two neighbouring grid
        lengths marks a model-bin boundary (binned BSIM cards): values
        interpolated inside such an interval are not trustworthy.
        Returns [(L_lo, L_hi, gain_lo, gain_hi)] in SI units.
        """
        if getattr(self, "_l_breaks", None) is None:
            vsb, vds, gains = float(self.VSB[0]), self.vmax / 2, []
            for L in self.L:
                s = self._slice(L, vsb, vds)
                on = s["ids"] / self.W > IDW_ON
                g = (s["gm"] / _c(s["ids"]))[on]
                gain = (s["gm"] / _c(s["gds"]))[on]
                idx = np.argsort(g)
                tgt = min(max(12.0, g.min()), g.max()) if on.any() else 0
                gains.append(float(np.interp(tgt, g[idx], gain[idx]))
                             if on.sum() > 1 else float("nan"))
            self._l_breaks = [
                (float(self.L[i]), float(self.L[i + 1]), gains[i],
                 gains[i + 1])
                for i in range(len(self.L) - 1)
                if gains[i + 1] < drop * gains[i]]
        return self._l_breaks

    def l_notes(self, L, interp=None):
        """(on_grid, [warnings]) for a channel length: off-grid L under
        linear interpolation, and L inside an l_breaks() interval."""
        notes = []
        on_grid = any(abs(L - g) <= 1e-9 * g for g in self.L)
        if (not on_grid and _interp(interp) == "linear"
                and self.L[0] < L < self.L[-1]):
            notes.append(
                "L=%.4gu is between grid lengths: linear interpolation "
                "along L is several percent off for ID/W and fT; use "
                "interp=log (--interp log) or a grid length" % (L * 1e6))
        for lo, hi, g_lo, g_hi in self.l_breaks():
            if lo * (1 + 1e-9) < L < hi * (1 - 1e-9):
                notes.append(
                    "L=%.4gu lies between grid lengths %.4gu and %.4gu, "
                    "where the intrinsic gain jumps from %.0f to %.0f "
                    "(model-bin boundary): interpolated gds / gain / cdd "
                    "are unreliable there; use one of the two grid lengths"
                    % (L * 1e6, lo * 1e6, hi * 1e6, g_lo, g_hi))
        return on_grid, notes

    def size_for(self, L, vsb, vds, gmid, gm=None, ids=None, strict=True,
                 interp=None, notes=None):
        """Width for a target gm [S] or ID [A] at a gm/ID point: the
        query result with W, L and the W-proportional values scaled so
        that the target is met exactly."""
        q = self.query(L, vsb, vds, gmid=gmid, strict=strict, interp=interp,
                       notes=notes)
        if gm is not None:
            scale = gm / q["gm"]        # width scale vs characterized W
        elif ids is not None:
            scale = ids / q["ids"]
        else:
            raise UsageError("size_for needs a target: gm or ids")
        out = dict(q)
        for p in LOG_PARAMS:
            out[p] = q[p] * scale
        out["W"] = self.W * scale
        out["L"] = L
        return out


def _interp_axis(arr, grid, val, axis, logx=False, logy=False):
    """Interpolation of ndarray along one axis at scalar val (edge-clamped).

    Default is linear.  logx: the axis coordinate is taken on a log scale;
    logy: values are interpolated geometrically where both ends are > 0.
    """
    val = float(val)
    if val <= grid[0]:
        return np.take(arr, 0, axis=axis)
    if val >= grid[-1]:
        return np.take(arr, len(grid) - 1, axis=axis)
    i = int(np.searchsorted(grid, val) - 1)
    if logx and grid[i] > 0:
        t = math.log(val / grid[i]) / math.log(grid[i + 1] / grid[i])
    else:
        t = (val - grid[i]) / (grid[i + 1] - grid[i])
    a = np.take(arr, i, axis=axis)
    b = np.take(arr, i + 1, axis=axis)
    lin = a * (1 - t) + b * t
    if not logy:
        return lin
    pos = (a > 0) & (b > 0)
    with np.errstate(divide="ignore", invalid="ignore"):
        geo = np.exp((1 - t) * np.log(np.where(pos, a, 1.0))
                     + t * np.log(np.where(pos, b, 1.0)))
    return np.where(pos, geo, lin)


def _interp_point(x, y, xv, log=False):
    """y(xv) on a 1-D grid; geometric between positive neighbours if log."""
    if not log:
        return float(np.interp(xv, x, y))
    i = int(min(max(np.searchsorted(x, xv) - 1, 0), len(x) - 2))
    a, b = float(y[i]), float(y[i + 1])
    t = min(max((xv - x[i]) / (x[i + 1] - x[i]), 0.0), 1.0)
    if a > 0 and b > 0:
        return float(math.exp((1 - t) * math.log(a) + t * math.log(b)))
    return a * (1 - t) + b * t


def _crossing(x, y, target, log, label, unit, where, notes, clamp=False):
    """x where the sampled curve y(x) first crosses target (x ascending).

    Raises OutOfRangeError when target is outside [min(y), max(y)] (unless
    clamp, which returns the nearer end like the historical code).  If the
    curve crosses more than once the lowest-x solution is returned and a
    warning is appended to notes.
    """
    lo, hi = float(np.min(y)), float(np.max(y))
    if not lo <= target <= hi:
        if clamp:
            notes.append("clamped to the grid edge: %s=%.6g %s is outside "
                         "[%.6g, %.6g] %s" % (label, target, unit, lo, hi,
                                              unit))
            return float(x[0] if (target < lo) == (y[0] <= y[-1]) else x[-1])
        raise OutOfRangeError(
            "%s=%.6g %s is not reachable at %s: the LUT covers "
            "[%.6g, %.6g] %s" % (label, target, unit, where, lo, hi, unit),
            parameter=label, value=float(target), valid=[lo, hi])
    d = np.asarray(y, dtype=float) - target
    ks = np.nonzero(d[:-1] * d[1:] <= 0)[0]
    # merge neighbouring hits that share a grid point sitting on the target
    ks = [k for n, k in enumerate(ks) if n == 0 or k != ks[n - 1] + 1
          or d[k] != 0]
    if len(ks) > 1:
        notes.append("%s is not monotonic in VGS at %s: %d solutions, "
                     "returning the one at the lowest VGS"
                     % (label, where, len(ks)))
    k = int(ks[0])
    a, b = float(y[k]), float(y[k + 1])
    if a == b:
        t = 0.0
    elif log and a > 0 and b > 0 and target > 0:
        t = math.log(target / a) / math.log(b / a)
    else:
        t = (target - a) / (b - a)
    return float(x[k] + t * (x[k + 1] - x[k]))
