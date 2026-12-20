"""PDK registry: load device/grid descriptors from pdks/*.yaml."""
import os
import glob
import re

import yaml

from . import config
from .errors import NotFoundError


_TAGGED = re.compile(r"^(.+)_([^_]+)_(m?\d+(?:\.\d+)?)C$")


def temp_tag(temp):
    """Temperature part of a table file name: 27 -> '27C', -40 -> 'm40C'."""
    return ("%g" % float(temp)).replace("-", "m") + "C"


def parse_lut_name(stem):
    """'<dev>_<corner>_<T>C' or the older '<dev>_<corner>' (PDK prefix
    already removed) -> (dev, corner, temp or None)."""
    m = _TAGGED.match(stem)
    if m:
        return m.group(1), m.group(2), float(m.group(3).replace("m", "-"))
    dev, _, corner = stem.rpartition("_")
    return dev, corner, None


def _frange(start, stop, step):
    n = int(round((stop - start) / step)) + 1
    return [round(start + i * step, 6) for i in range(n)]


class PDK:
    def __init__(self, path):
        with open(path) as f:
            y = yaml.safe_load(f)
        self.path = path
        self.name = y["name"]
        self.title = y.get("title", self.name)
        # a relative model_lib is taken relative to the descriptor, so a
        # PDK directory can be moved / shared without editing the yaml
        self.model_lib = y["model_lib"]
        if not os.path.isabs(self.model_lib):
            self.model_lib = os.path.normpath(os.path.join(
                os.path.dirname(os.path.abspath(path)), self.model_lib))
        self.mos_corners = y["mos_corners"]
        self.default_corner = y.get("default_corner", self.mos_corners[0])
        self.default_temp = float(y.get("default_temp", 27.0))

        grids = y.get("grids", {})
        self.mos = {}
        for dev, d in (y.get("mos") or {}).items():
            g = grids[d["grid"]]
            vmax = float(g["vmax"])
            self.mos[dev] = dict(
                polarity=d["polarity"], vmax=vmax,
                wchar=float(d.get("wchar", 10e-6)),
                desc=d.get("desc", ""),
                Ls=[float(x) for x in g["Ls"]],
                vsbs=[float(x) for x in g["vsbs"]],
                vgs=_frange(0.0, vmax, float(g["vgs_step"])),
                vds=_frange(0.0, vmax, float(g["vds_step"])),
            )

        b = y.get("bjt") or {}
        self.bjt_sections = b.get("section", {})
        self.bjt_models = b.get("models", {})
        r = y.get("res") or {}
        self.res_sections = r.get("section", {})
        self.res_devices = r.get("devices", {})
        c = y.get("cap") or {}
        self.cap_sections = c.get("section", {})
        self.cap_devices = c.get("devices", {})

    def mos_models(self):
        return list(self.mos)

    def all_models(self):
        """model/subckt name -> class ('mos'/'bjt'/'res'/'cap')."""
        out = {m: "mos" for m in self.mos}
        for m in list(self.mos):
            out[m + "_ckt"] = "mos"    # inline-subckt mismatch wrappers
        for fam in self.bjt_models.values():
            for m in fam:
                out[m] = "bjt"
        for name, d in self.res_devices.items():
            out[d["subckt"]] = "res"
            out[name] = "res"
        for name, d in self.cap_devices.items():
            out[d["subckt"]] = "cap"
            out[name] = "cap"
        return out

    def lut_path(self, dev, corner, temp=None):
        """File a table for (dev, corner, temp) is written to.  The
        temperature is part of the name, so characterizing at another
        temperature never replaces an existing table."""
        temp = self.default_temp if temp is None else temp
        return os.path.join(config.LUT_DIR, "%s_%s_%s_%s.npz" % (
            self.name, dev, corner, temp_tag(temp)))

    def legacy_lut_path(self, dev, corner):
        """Name used before the temperature was part of it (still read)."""
        return os.path.join(config.LUT_DIR,
                            "%s_%s_%s.npz" % (self.name, dev, corner))


_registry = None
_active = None


def registry():
    global _registry
    if _registry is None:
        _registry = {}
        for fn in sorted(glob.glob(os.path.join(config.PDK_DIR, "*.yaml"))):
            p = PDK(fn)
            _registry[p.name] = p
    return _registry


def get(name=None):
    global _active
    reg = registry()
    if name:
        if name not in reg:
            raise NotFoundError(
                "unknown PDK '%s' (available: %s)"
                % (name, ", ".join(reg) or "none"),
                hint="PDK descriptors are read from %s/*.yaml"
                     % config.PDK_DIR)
        _active = reg[name]
    if _active is None:
        if not reg:
            raise NotFoundError(
                "no PDK descriptor found in %s" % config.PDK_DIR,
                hint="copy pdks/example.yaml.template to <name>.yaml there, "
                     "or point VLUT_PDK_DIR at a directory that has one")
        _active = next(iter(reg.values()))
    return _active
