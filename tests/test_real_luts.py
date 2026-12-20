"""Physics sanity of real, Spectre-generated LUTs (skipped when absent).

Looks in $VLUT_TEST_LUT_DIR, else in the configured LUT directory, and
runs on every table found there: <pdk>_<dev>_<corner>_<T>C.npz, or the
older <pdk>_<dev>_<corner>.npz.  Run it after regenerating tables or
touching gmid/lut.py.
"""
import glob
import os

import numpy as np
import pytest

from conftest import real_lut_dir
from gmid.lut import MosLUT
from gmid.pdk import parse_lut_name

DIR = real_lut_dir()
FILES = sorted(glob.glob(os.path.join(DIR, "*_*_*.npz"))) if DIR else []
pytestmark = pytest.mark.skipif(not FILES, reason="no real LUTs available")


def load(path):
    # no descriptor here: device and corner names are assumed to hold no "_"
    stem, corner, _ = parse_lut_name(os.path.basename(path)[:-4])
    return MosLUT(path, stem.rpartition("_")[2], corner)


@pytest.fixture(scope="module", params=FILES,
                ids=[os.path.basename(f)[:-4] for f in FILES])
def lut(request):
    return load(request.param)


def test_tables_are_complete(lut):
    for p, cube in lut.raw.items():
        assert cube.shape == (len(lut.L), len(lut.VSB), len(lut.VDS),
                              len(lut.VGS)), p
        assert np.isfinite(cube).all(), p
        assert p == "vth" or (cube >= 0).all(), p
    assert lut.W > 0 and lut.polarity in ("n", "p") and lut.temp is not None
    assert np.all(np.diff(lut.L) > 0) and np.all(np.diff(lut.VGS) > 0)


def test_gmid_falls_with_vgs_everywhere(lut):
    """gm/ID must fall monotonically with VGS (hence with Vov) wherever the
    device conducts; this is what makes the gm/ID lookup single-valued."""
    ids, gm = lut.raw["ids"][:, :, 1:], lut.raw["gm"][:, :, 1:]   # VDS > 0
    g = gm / np.maximum(ids, 1e-30)
    on = ids / lut.W > 1e-9
    rising = (np.diff(g, axis=-1) > 1e-6 * g[..., :-1]) & on[..., :-1] \
        & on[..., 1:]
    assert not rising.any(), "%d rising steps" % rising.sum()
    assert np.all(np.diff(ids, axis=-1)[on[..., :-1]] >= 0)      # ID/W rises


def test_ft_rises_and_gmid_falls_with_vov(lut):
    vds, vsb = lut.vmax / 2, 0.0
    for L in (lut.L[0], lut.L[len(lut.L) // 2], lut.L[-1]):
        qs = [lut.query(L, vsb, vds, vov=v)
              for v in np.arange(-0.05, 0.31, 0.03)]
        assert all(a["gmid"] > b["gmid"] for a, b in zip(qs, qs[1:])), L
        assert all(a["ft"] < b["ft"] for a, b in zip(qs, qs[1:])), L
        assert all(a["idw"] < b["idw"] for a, b in zip(qs, qs[1:])), L


def test_values_are_plausible(lut):
    vds = lut.vmax / 2
    ut = 8.617e-5 * (lut.temp + 273.15)
    for L in lut.L:
        s = lut._slice(L, 0.0, vds)
        on = s["ids"] / lut.W > 1e-9
        gmax = float((s["gm"] / np.maximum(s["ids"], 1e-30))[on].max())
        assert 18 < gmax < 1 / ut, (L, gmax)       # weak-inversion ceiling
        q = lut.query(L, 0.0, vds, gmid=10.0)
        assert 0.2 < q["vth"] < 1.3
        assert 0.05 < q["vov"] < 0.4 and 0.05 < q["vdsat"] < 0.4
        assert 0.05 < q["idw"] < 200                # uA/um
        assert 5 < q["gain"] < 3000
        assert 1e-10 < q["cggw"] < 1e-7             # 0.1 .. 100 fF/um
        assert 5e6 < q["ft"] < 1e11
    ft = [lut.query(L, 0.0, vds, gmid=10.0)["ft"] for L in lut.L]
    assert all(a > b for a, b in zip(ft, ft[1:]))   # fT falls with L


def test_log_and_linear_agree_on_grid(lut):
    for L in (lut.L[0], lut.L[-1]):
        a = lut.query(L, 0.0, lut.vmax / 2, gmid=12.0, interp="linear")
        b = lut.query(L, 0.0, lut.vmax / 2, gmid=12.0, interp="log")
        assert a["idw"] == pytest.approx(b["idw"], rel=0.03)
        assert a["ft"] == pytest.approx(b["ft"], rel=0.02)
