import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import synth  # noqa: E402


@pytest.fixture
def synth_env(tmp_path, monkeypatch):
    """Synthetic PDK + LUT; the library is pointed at it for one test."""
    from gmid import config, pdk as pdkmod
    from gmid.lut import MosLUT
    pdks, luts = synth.write_env(tmp_path)
    work, runs = tmp_path / "work", tmp_path / "runs"
    monkeypatch.setattr(config, "PDK_DIR", str(pdks))
    monkeypatch.setattr(config, "LUT_DIR", str(luts))
    monkeypatch.setattr(config, "WORK_DIR", str(work))
    monkeypatch.setattr(config, "RUN_DIR", str(runs))
    monkeypatch.setattr(config, "DEFAULT_INTERP", "log")
    monkeypatch.setattr(pdkmod, "_registry", None)
    monkeypatch.setattr(pdkmod, "_active", None)
    MosLUT._cache.clear()
    env = {k: v for k, v in os.environ.items() if not k.startswith("VLUT_")}
    env.update(VLUT_PDK_DIR=str(pdks), VLUT_LUT_DIR=str(luts),
               VLUT_WORK_DIR=str(work), VLUT_RUN_DIR=str(runs),
               PYTHONPATH=ROOT)
    yield {"pdks": str(pdks), "luts": str(luts), "work": str(work),
           "env": env}
    MosLUT._cache.clear()


@pytest.fixture
def lut(synth_env):
    from gmid.lut import MosLUT
    return MosLUT.get("NCH", "tt")


def real_lut_dir():
    """Directory with real LUTs for the physics checks, or None."""
    from gmid import config
    d = os.environ.get("VLUT_TEST_LUT_DIR") or config.LUT_DIR
    return d if os.path.isdir(d) else None
