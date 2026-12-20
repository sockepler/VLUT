"""Interpolation and inverse lookups against the exact synthetic model."""
import numpy as np
import pytest

import synth
from gmid.errors import OutOfRangeError, UsageError
from gmid.lut import MosLUT

L0, VDS0 = 0.5e-6, 0.9          # on-grid length / drain bias


def rel(a, b):
    return abs(a / b - 1)


def test_on_grid_point_is_exact(lut):
    q = lut.query(L0, 0.0, VDS0, vgs=0.6)
    m = synth.model(L0, 0.0, VDS0, 0.6)
    for p in ("ids", "gm", "gds", "cgg", "vth"):
        assert rel(q[p], float(m[p])) < 1e-6
    assert rel(q["gmid"], float(m["gm"] / m["ids"])) < 1e-6
    assert rel(q["ft"], float(m["gm"] / (2 * np.pi * m["cgg"]))) < 1e-6
    assert rel(q["gain"], float(m["gm"] / m["gds"])) < 1e-6
    assert rel(q["idw"], float(m["ids"]) / synth.W) < 1e-6
    assert abs(q["vov"] - (0.6 - float(m["vth"]))) < 1e-7
    assert lut.temp == 27.0


def test_gmid_falls_and_ft_rises_with_vov(lut):
    qs = [lut.query(L0, 0.0, VDS0, vov=v)
          for v in np.arange(-0.1, 0.5, 0.05)]
    assert all(a["gmid"] > b["gmid"] for a, b in zip(qs, qs[1:]))
    assert all(a["ft"] < b["ft"] for a, b in zip(qs, qs[1:]))
    assert all(a["idw"] < b["idw"] for a, b in zip(qs, qs[1:]))


@pytest.mark.parametrize("interp", ["linear", "log"])
def test_selectors_agree(lut, interp):
    """gmid / vov / idw selectors land on the VGS they came from."""
    for vgs in (0.45, 0.613, 0.9, 1.31):
        ref = lut.query(L0, 0.0, VDS0, vgs=vgs, interp=interp)
        for key, name in (("gmid", "gmid"), ("vov", "vov"), ("idw", "idw")):
            q = lut.query(L0, 0.0, VDS0, interp=interp,
                          **{name: ref[key]})
            # linear: gm/ID of interpolated gm and ID is not the
            # interpolated gm/ID, so the round trip is only mV-accurate
            tol = 5e-3 if (interp, key) == ("linear", "gmid") else 1e-6
            assert abs(q["vgs"] - vgs) < tol, (key, vgs)


def test_default_interpolation_is_log(lut, monkeypatch):
    kw = dict(vgs=0.373)                        # weak inversion, off-grid
    q = lut.query(0.7e-6, 0.0, VDS0, **kw)
    log = lut.query(0.7e-6, 0.0, VDS0, interp="log", **kw)
    lin = lut.query(0.7e-6, 0.0, VDS0, interp="linear", **kw)
    assert q == log and rel(lin["ids"], log["ids"]) > 0.02
    from gmid import config
    monkeypatch.setattr(config, "DEFAULT_INTERP", "linear")   # VLUT_INTERP
    assert lut.query(0.7e-6, 0.0, VDS0, **kw) == lin


def test_linear_mode_is_straight_line_interpolation(lut):
    """interp="linear" is plain np.interp of the stored values."""
    iL, iD = list(lut.L).index(L0), int(np.argmin(abs(lut.VDS - VDS0)))
    q = lut.query(L0, 0.0, VDS0, vgs=0.613, interp="linear")
    for p in ("ids", "gm", "gds", "cgg", "vth"):
        want = float(np.interp(0.613, lut.VGS, lut.raw[p][iL, 0, iD]))
        assert q[p] == pytest.approx(want, rel=1e-12), p
    # between two lengths: the mean of the neighbours at the mid point
    a = lut.query(0.5e-6, 0.0, VDS0, vgs=0.7, interp="linear")
    b = lut.query(1.0e-6, 0.0, VDS0, vgs=0.7, interp="linear")
    m = lut.query(0.75e-6, 0.0, VDS0, vgs=0.7, interp="linear")
    assert m["ids"] == pytest.approx((a["ids"] + b["ids"]) / 2, rel=1e-12)


@pytest.mark.parametrize("interp", ["linear", "log"])
@pytest.mark.parametrize("target", [dict(gm=1e-3), dict(ids=1e-4)])
def test_size_for_hits_the_target(lut, interp, target):
    r = lut.size_for(0.3e-6, 0.0, VDS0, 14.0, interp=interp, **target)
    key = next(iter(target))
    assert r[key] == pytest.approx(target[key], rel=1e-12)
    q = lut.query(0.3e-6, 0.0, VDS0, gmid=14.0, interp=interp)
    assert r["W"] / lut.W == pytest.approx(r["ids"] / q["ids"])
    assert r["cgg"] / q["cgg"] == pytest.approx(r["W"] / lut.W)
    with pytest.raises(UsageError):
        lut.size_for(0.3e-6, 0.0, VDS0, 14.0)


def test_log_interpolation_is_closer_to_truth(lut):
    """Off-grid VGS in weak inversion and off-grid L: log beats linear."""
    L, vgs = 0.7e-6, 0.37                       # both between grid points
    truth = synth.model(L, 0.0, VDS0, vgs)
    lin = lut.query(L, 0.0, VDS0, vgs=vgs, interp="linear")
    log = lut.query(L, 0.0, VDS0, vgs=vgs)
    for p in ("ids", "gm", "gds"):
        e_lin, e_log = rel(lin[p], float(truth[p])), rel(log[p],
                                                         float(truth[p]))
        assert e_log < e_lin / 3 and e_log < 0.05, (p, e_lin, e_log)
    assert rel(lin["ids"], float(truth["ids"])) > 0.02   # the known error


def test_log_mode_returns_the_requested_gmid(lut):
    for g in (6.0, 12.34, 21.0):
        q = lut.query(0.3e-6, 0.0, VDS0, gmid=g, interp="log")
        assert q["gmid"] == pytest.approx(g, rel=1e-9)


@pytest.mark.parametrize("kw, par", [
    (dict(L=0.1e-6), "L"), (dict(L=3e-6), "L"), (dict(L=0.5), "L"),
    (dict(vds=2.5), "vds"), (dict(vds=-0.9), "vds"), (dict(vsb=0.9), "vsb"),
])
def test_strict_rejects_bias_outside_grid(lut, kw, par):
    a = dict(L=L0, vsb=0.0, vds=VDS0)
    a.update(kw)
    with pytest.raises(OutOfRangeError) as e:
        lut.query(a["L"], a["vsb"], a["vds"], gmid=10.0)
    assert e.value.details["parameter"] == par
    assert len(e.value.details["valid"]) == 2
    # strict=False moves the request to the grid edge and says so
    notes = []
    q = lut.query(a["L"], a["vsb"], a["vds"], vgs=0.7, strict=False,
                  notes=notes)
    assert q["ids"] >= 0 and len(notes) == 1 and "clamped" in notes[0]


@pytest.mark.parametrize("kw", [dict(vgs=2.5), dict(vov=5.0), dict(vov=-3.0),
                                dict(gmid=60.0), dict(gmid=0.01),
                                dict(idw=1e6)])
def test_strict_rejects_unreachable_selector(lut, kw):
    with pytest.raises(OutOfRangeError):
        lut.query(L0, 0.0, VDS0, **kw)


def test_zero_vds_has_no_gmid(lut):
    with pytest.raises(OutOfRangeError, match="no conducting bias point"):
        lut.query(L0, 0.0, 0.0, gmid=10.0)


def test_selector_count(lut):
    with pytest.raises(UsageError):
        lut.query(L0, 0.0, VDS0)
    with pytest.raises(UsageError):
        lut.query(L0, 0.0, VDS0, gmid=10, vov=0.1)
    with pytest.raises(UsageError):
        lut.query(L0, 0.0, VDS0, gmid=10, interp="cubic")


def test_non_monotonic_tail_is_ignored(lut):
    """A leakage-like tail (gm/ID rising with VGS at low VGS) must not
    pull the solution off the real branch."""
    clean = lut.query(L0, 0.0, VDS0, gmid=15.0)
    tail = lut.VGS < 0.2
    lut.raw["ids"][..., tail] *= np.linspace(4.0, 1.0, tail.sum())
    notes = []
    q = lut.query(L0, 0.0, VDS0, gmid=15.0, notes=notes)
    assert q["vgs"] == pytest.approx(clean["vgs"], abs=1e-9)


def test_l_breaks_flags_a_bin_boundary(lut):
    assert lut.l_breaks() == []
    lut._l_breaks = None
    lut.raw["gds"][3:] *= 6.0                   # gain collapses from L=0.5u
    (lo, hi, g_lo, g_hi), = lut.l_breaks()
    assert (lo, hi) == pytest.approx((0.35e-6, 0.5e-6))
    assert g_hi < 0.7 * g_lo


def test_missing_lut_names_the_command(synth_env):
    from gmid.errors import LutNotFoundError
    with pytest.raises(LutNotFoundError) as e:
        MosLUT.get("NCH", "ff")
    assert "vlut-cli char synth ff 27 <nproc> NCH" in e.value.hint
    assert isinstance(e.value, FileNotFoundError)


# ------------------------------------------------- file names, temperature
def test_lut_name_round_trip():
    from gmid.pdk import parse_lut_name, temp_tag
    for t, tag in ((27, "27C"), (27.0, "27C"), (-40, "m40C"),
                   (125, "125C"), (27.5, "27.5C"), (0, "0C")):
        assert temp_tag(t) == tag
        assert parse_lut_name("nch_lvt_tt_" + tag) == ("nch_lvt", "tt",
                                                       float(t))
    assert parse_lut_name("nch_lvt_tt") == ("nch_lvt", "tt", None)
    assert parse_lut_name("NCH_tt") == ("NCH", "tt", None)


def test_table_name_carries_the_temperature(synth_env):
    from gmid import pdk as pdkmod
    p = pdkmod.get()
    assert p.lut_path("NCH", "tt").endswith("/synth_NCH_tt_27C.npz")
    assert p.lut_path("NCH", "ss", -40).endswith("/synth_NCH_ss_m40C.npz")
    assert MosLUT.get("NCH", "tt").path == p.lut_path("NCH", "tt")


def test_tables_at_several_temperatures(synth_env):
    """A second temperature is a second file; each request names its own."""
    from gmid import pdk as pdkmod
    from gmid.errors import LutNotFoundError
    from gmid.lut import available_temps, lut_files
    p = pdkmod.get()
    synth.write_lut(p.lut_path("NCH", "tt", 85), 85.0, ids_scale=2.0)
    cold = MosLUT.get("NCH", "tt")                    # PDK default: 27
    hot = MosLUT.get("NCH", "tt", temp=85)
    assert (cold.temp, hot.temp) == (27.0, 85.0)
    assert MosLUT.get("NCH", "tt", temp=27.0) is cold
    a, b = (t.query(L0, 0.0, VDS0, vgs=0.7)["ids"] for t in (cold, hot))
    assert b == pytest.approx(2 * a)
    assert available_temps(p) == [27.0, 85.0]
    assert len(lut_files(p)) == 2
    with pytest.raises(LutNotFoundError) as e:
        MosLUT.get("NCH", "tt", temp=125)
    assert e.value.details["available_temps"] == [27.0, 85.0]
    assert "85" in e.value.message and "125" in e.value.hint


def test_old_table_names_are_still_read(synth_env):
    """<pdk>_<dev>_<corner>.npz (no temperature in the name) keeps
    working; a file with the temperature in its name wins over it."""
    import os
    from gmid import pdk as pdkmod
    from gmid.errors import LutNotFoundError
    from gmid.lut import available_luts, lut_files
    p = pdkmod.get()
    old = p.legacy_lut_path("NCH", "ff")
    synth.write_lut(old, 27.0, ids_scale=3.0)
    lut = MosLUT.get("NCH", "ff")
    assert lut.path == old and lut.temp == 27.0
    assert MosLUT.get("NCH", "ff", temp=27) is lut      # temp read from file
    with pytest.raises(LutNotFoundError):
        MosLUT.get("NCH", "ff", temp=85)
    assert available_luts(p) == {"NCH": ["ff", "tt"]}
    assert [f["legacy"] for f in lut_files(p)] == [True, False]
    # same corner under both names: the new name is used
    synth.write_lut(p.legacy_lut_path("NCH", "tt"), 27.0, ids_scale=5.0)
    assert MosLUT.get("NCH", "tt").path == p.lut_path("NCH", "tt")
    # an old table without a stored temperature answers the default request
    os.remove(old)
    synth.write_lut(old, store_temp=False)
    lut = MosLUT.get("NCH", "ff")
    assert lut.temp is None and lut.path == old


def test_other_pdk_with_the_same_prefix_is_not_mixed_in(synth_env):
    from gmid import pdk as pdkmod
    from gmid.lut import lut_files
    p = pdkmod.get()
    synth.write_lut(synth_env["luts"] + "/synth_b_NCH_tt_27C.npz")
    assert [f["dev"] for f in lut_files(p)] == ["NCH"]


def test_regenerated_table_is_reloaded(synth_env):
    import os
    a = MosLUT.get("NCH", "tt")
    assert MosLUT.get("NCH", "tt") is a
    synth.write_lut(a.path, 27.0, ids_scale=2.0)
    os.utime(a.path, (1, 1))                            # a different mtime
    b = MosLUT.get("NCH", "tt")
    assert b is not a
    assert b.raw["ids"].max() == pytest.approx(2 * a.raw["ids"].max())
