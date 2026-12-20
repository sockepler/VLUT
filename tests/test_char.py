"""Characterization flow with a stand-in simulator (no Spectre needed):
file naming, scratch location, sign conventions, stop and failure."""
import os
import subprocess
import sys
import time

import numpy as np
import pytest

import synth
from gmid import config, pdk as pdkmod
from gmid.char_mos import CharJob, normalise
from gmid.lut import MosLUT

HERE = os.path.dirname(os.path.abspath(__file__))
N_RUNS = len(synth.LS_UM) * len(synth.VSBS)          # one per (L, VSB)


@pytest.fixture
def fake(synth_env, tmp_path, monkeypatch):
    """synth_env with config.SPECTRE pointing at tests/fake_spectre.py."""
    exe = tmp_path / "spectre"
    exe.write_text('#!/bin/sh\nexec "%s" "%s/fake_spectre.py" "$@"\n'
                   % (sys.executable, HERE))
    exe.chmod(0o755)
    monkeypatch.setattr(config, "SPECTRE", str(exe))
    synth_env["env"]["VLUT_SPECTRE"] = str(exe)
    return synth_env


def run(devs, **kw):
    job = CharJob(devs, pdk=pdkmod.get(), **kw)
    job._run()
    return job


def test_char_writes_a_table_per_temperature(fake):
    before = MosLUT.get("NCH", "tt")
    job = run(["NCH"], corner="tt", temp=85.0, nproc=3)
    assert job.state == "finished" and job.done == job.total == N_RUNS
    path = fake["luts"] + "/synth_NCH_tt_85C.npz"
    assert job.written == [path]
    # the 27 degC table is a different file and is left alone
    assert sorted(os.listdir(fake["luts"])) == ["synth_NCH_tt_27C.npz",
                                                "synth_NCH_tt_85C.npz"]
    hot = MosLUT.get("NCH", "tt", temp=85)
    assert MosLUT.get("NCH", "tt") is before and hot.temp == 85.0
    assert np.allclose(hot.L, before.L) and np.allclose(hot.VGS, before.VGS)
    for p in config.MOS_PARAMS:
        scale = 1.58 if p == "ids" else 1.0          # the fake's temp mark
        assert np.allclose(hot.raw[p], scale * before.raw[p], rtol=1e-6), p
    # Spectre ran in the scratch directory, which is empty again
    assert os.listdir(fake["work"]) == []


def test_pmos_is_stored_as_magnitudes(fake):
    run(["PCH"], corner="tt", nproc=3)
    p, n = MosLUT.get("PCH", "tt"), MosLUT.get("NCH", "tt")
    assert p.polarity == "p"
    for k in config.MOS_PARAMS:
        assert (p.raw[k] >= 0).all(), k
        assert np.allclose(p.raw[k], n.raw[k], rtol=1e-6), k


def test_negative_threshold_keeps_its_sign(fake):
    """A native / depletion device has Vth < 0; storing |Vth| would turn
    Vov = VGS - Vth upside down."""
    run(["NNAT"], corner="tt", nproc=3)
    lut = MosLUT.get("NNAT", "tt")
    assert (lut.raw["vth"][:, 0] < 0).all()
    q = lut.query(0.5e-6, 0.0, 0.9, vgs=0.2)
    exact = synth.model(0.5e-6, 0.0, 0.9, 0.2, synth.VTH0["NNAT"])
    assert q["vth"] < 0
    assert q["vth"] == pytest.approx(float(exact["vth"]), abs=1e-6)
    assert q["vov"] == pytest.approx(0.2 - float(exact["vth"]), abs=1e-6)
    assert lut.query(0.5e-6, 0.0, 0.9, vov=q["vov"])["vgs"] == \
        pytest.approx(0.2, abs=1e-6)


def test_normalise_sign_rules():
    out = {"ids": np.array([-1.0]), "vth": np.array([-0.4]),
           "cgs": np.array([-2.0]), "gm": np.array([3.0])}
    p = normalise(out, "p")
    assert (p["ids"], p["vth"], p["cgs"], p["gm"]) == (1.0, 0.4, 2.0, 3.0)
    n = normalise(dict(out, ids=np.array([1.0])), "n")
    assert (n["ids"], n["vth"], n["cgs"]) == (1.0, -0.4, 2.0)


def test_failed_run_leaves_no_table(fake, monkeypatch):
    monkeypatch.setenv("FAKE_SPECTRE_FAIL", "1")
    job = run(["NCH"], corner="ff", nproc=2)
    assert job.state == "error" and "spectre failed" in job.message
    assert job.written == []
    assert os.listdir(fake["luts"]) == ["synth_NCH_tt_27C.npz"]
    # the failing run's deck and log stay in scratch for diagnosis
    log = job.message.split("see ")[-1]
    assert log.startswith(fake["work"]) and "simulated failure" in open(
        log).read()


def test_stop_does_not_start_the_queued_runs(fake, tmp_path, monkeypatch):
    count = tmp_path / "count"
    monkeypatch.setenv("FAKE_SPECTRE_COUNT", str(count))
    job = CharJob(["NCH"], corner="ff", nproc=1, pdk=pdkmod.get())
    job.start()
    t0 = time.time()
    while job.progress()["done"] < 1 and time.time() - t0 < 30:
        time.sleep(0.01)
    job.stop()
    job._thread.join(30)
    assert job.progress()["state"] == "stopped"
    assert len(count.read_text().splitlines()) < N_RUNS
    assert os.listdir(fake["luts"]) == ["synth_NCH_tt_27C.npz"]
    assert os.listdir(fake["work"]) == []


def test_cli_char(fake):
    def cli(*args, **env):
        r = subprocess.run([sys.executable, "-m", "gmid.cli", "char"]
                           + list(args), env=dict(fake["env"], **env),
                           capture_output=True, text=True)
        return r.returncode, r.stdout
    rc, out = cli("synth", "ff", "-40", "2", "NCH")
    assert rc == 0, out
    assert "wrote %s/synth_NCH_ff_m40C.npz" % fake["luts"] in out
    assert out.splitlines()[-1] == "charend finished done"
    rc, out = cli("synth", "zz", "27", "2", "NCH")
    assert rc == 3 and "unknown corner" in out
    rc, out = cli("synth", "ff", "27", "2", "NCH", VLUT_SPECTRE="no-such-exe")
    assert rc == 5 and "not found on PATH" in out
    rc, out = cli("synth", "ff", "27", "2", "NCH", FAKE_SPECTRE_FAIL="1")
    assert rc == 5 and out.splitlines()[-1].startswith("charend error")
