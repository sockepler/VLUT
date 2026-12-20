"""Analytic stand-in for a characterized MOS, used to build a test LUT.

A smooth EKV-like model with known closed forms, so interpolation results
can be compared against exact values without Spectre or a real PDK.
"""
import numpy as np

UT, N = 0.02585, 1.3
W = 10e-6
LS_UM = [0.18, 0.25, 0.35, 0.5, 1.0, 2.0]
VSBS = [0.0, 0.3]
VGS = np.round(np.arange(0, 1.8 + 1e-9, 0.02), 6)
VDS = np.round(np.arange(0, 1.8 + 1e-9, 0.1), 6)
PARAMS = ["ids", "vth", "vdsat", "gm", "gds", "gmbs",
          "cgg", "cgs", "cgd", "cgb", "cdd", "css"]

YAML = """name: synth
title: "synthetic test PDK"
model_lib: models.scs
mos_corners: [tt, ff]
default_corner: tt
grids:
  g: {vmax: 1.8, Ls: %s, vsbs: %s, vgs_step: 0.02, vds_step: 0.1}
mos:
  NCH: {polarity: n, grid: g, wchar: 10e-6, desc: "synthetic nmos"}
  PCH: {polarity: p, grid: g, wchar: 10e-6, desc: "synthetic pmos, no LUT"}
  NNAT: {polarity: n, grid: g, wchar: 10e-6, desc: "synthetic native nmos, no LUT"}
""" % (LS_UM, VSBS)

VTH0 = {"NCH": 0.45, "PCH": 0.45, "NNAT": -0.15}     # NNAT: Vth < 0


def model(L, vsb, vds, vgs, vth0=0.45):
    """Exact small-signal values of the synthetic device (W = 10 um)."""
    L, vsb, vds, vgs = np.broadcast_arrays(*[np.asarray(a, dtype=float)
                                             for a in (L, vsb, vds, vgs)])
    vth = vth0 + 0.05 * 0.18e-6 / L + 0.15 * vsb
    x = (vgs - vth) / (2 * N * UT)
    sp = np.logaddexp(0.0, x)                  # ln(1 + e^x)
    sig = 1.0 / (1.0 + np.exp(-x))
    k = 2 * N * 300e-6 * UT ** 2 * W / L
    va = 10e6 * L
    g = (1 + vds / va) * np.tanh(vds / 0.05)
    dg = np.tanh(vds / 0.05) / va + (1 + vds / va) / (
        0.05 * np.cosh(vds / 0.05) ** 2)
    ids = k * sp ** 2 * g
    gm = k * g * 2 * sp * sig / (2 * N * UT)
    cgg = W * L * 8e-3 * (0.5 + 0.3 * sig) + W * 3e-10
    one = np.ones_like(ids)
    return {
        "ids": ids, "vth": vth, "vdsat": 2 * UT + 0.5 * 2 * N * UT * sp,
        "gm": gm, "gds": k * sp ** 2 * dg, "gmbs": 0.2 * gm,
        "cgg": cgg, "cgs": 0.7 * cgg, "cgd": 0.2 * cgg, "cgb": 0.1 * cgg,
        "cdd": W * 1.0e-9 * one, "css": W * 1.2e-9 * one,
    }


def write_lut(path, temp=27.0, ids_scale=1.0, store_temp=True):
    """Write a table of the synthetic NCH to path.  ids_scale marks a
    table (e.g. another temperature) so tests can tell which one was read."""
    L = np.asarray(LS_UM) * 1e-6
    vsb = np.asarray(VSBS)
    cube = model(L[:, None, None, None], vsb[None, :, None, None],
                 VDS[None, None, :, None], VGS[None, None, None, :])
    cube["ids"] = cube["ids"] * ids_scale
    extra = {"temp": np.float64(temp)} if store_temp else {}
    with open(path, "wb") as f:
        np.savez_compressed(
            f, L=L, VSB=vsb, VDS=VDS, VGS=VGS, W=np.float64(W),
            polarity="n", vmax=np.float64(1.8),
            **extra, **{p: cube[p].astype(np.float32) for p in PARAMS})


def write_env(root, temp=27.0):
    """Create <root>/pdks/synth.yaml and <root>/luts/synth_NCH_tt_27C.npz."""
    pdks, luts = root / "pdks", root / "luts"
    pdks.mkdir()
    luts.mkdir()
    (pdks / "synth.yaml").write_text(YAML)
    write_lut(luts / ("synth_NCH_tt_%gC.npz" % temp), temp)
    return pdks, luts
