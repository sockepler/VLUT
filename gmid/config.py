"""Tool-level configuration (paths, simulator, characterization params).

PDK-specific definitions (devices, model libs, sweep grids) live in
pdks/*.yaml — see pdks/example.yaml.template.

Descriptors and tables live under the install directory; everything a
simulator writes goes to local scratch under /tmp/<user>, so an install on
a network file system never receives Spectre logs or result files.  Each
location can be redirected with an environment variable:

  VLUT_PDK_DIR    PDK descriptors (*.yaml)             default <install>/pdks
  VLUT_LUT_DIR    tables <pdk>_<dev>_<corner>_<T>C.npz default <install>/luts
  VLUT_WORK_DIR   Spectre scratch                      default /tmp/<user>/vlut_work
  VLUT_RUN_DIR    ADE-plugin / `vlut-cli run` sweeps   default /tmp/<user>/vlut_runs
  VLUT_SPECTRE    Spectre executable                   default "spectre" on PATH
  VLUT_INTERP     default interpolation, log | linear  default log
"""
import getpass
import os

TOOL_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _path(env, default):
    v = os.environ.get(env, "").strip()
    return os.path.abspath(os.path.expanduser(v)) if v else default


def _user():
    try:
        return getpass.getuser() or "vlut"
    except Exception:                      # no passwd entry (containers)
        return "uid%d" % os.getuid()


SCRATCH = os.path.join("/tmp", _user())

PDK_DIR = _path("VLUT_PDK_DIR", os.path.join(TOOL_ROOT, "pdks"))
LUT_DIR = _path("VLUT_LUT_DIR", os.path.join(TOOL_ROOT, "luts"))
WORK_DIR = _path("VLUT_WORK_DIR", os.path.join(SCRATCH, "vlut_work"))
RUN_DIR = _path("VLUT_RUN_DIR", os.path.join(SCRATCH, "vlut_runs"))

SPECTRE = os.environ.get("VLUT_SPECTRE", "").strip() or "spectre"

INTERP_MODES = ("log", "linear")
DEFAULT_INTERP = os.environ.get("VLUT_INTERP", "").strip().lower() or "log"
if DEFAULT_INTERP not in INTERP_MODES:
    raise SystemExit("VLUT_INTERP must be one of %s, not %r"
                     % (" | ".join(INTERP_MODES), DEFAULT_INTERP))

DEFAULT_TEMP = 27.0

# op-point parameters saved during characterization (magnitudes; vth is
# signed relative to the device polarity, see char_mos.normalise)
MOS_PARAMS = ["ids", "vth", "vdsat", "gm", "gds", "gmbs",
              "cgg", "cgs", "cgd", "cgb", "cdd", "css"]

MAX_PARALLEL_SPECTRE = 4


def work_path(name):
    """Scratch directory for one job of this process.

    The process id keeps two VLUT processes (GUI, a plugin sweep, a `char`
    run) from deleting each other's files.
    """
    return os.path.join(WORK_DIR, "%s_p%d" % (name, os.getpid()))
