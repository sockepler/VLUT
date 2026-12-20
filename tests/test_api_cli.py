"""Agent API, command line (exit codes, JSON, CSV) and plugin interface."""
import csv
import io
import json
import subprocess
import sys

import pytest

from gmid import api
from gmid.errors import NotFoundError, OutOfRangeError, UsageError


def cli(env, *args):
    r = subprocess.run([sys.executable, "-m", "gmid.cli"] + list(args),
                       env=env["env"], capture_output=True, text=True)
    return r.returncode, r.stdout, r.stderr


# ---------------------------------------------------------------- parsing
def test_parse_si():
    assert api.parse_si("0.5u") == pytest.approx(0.5e-6)
    assert api.parse_si("180n") == pytest.approx(180e-9)
    assert api.parse_si("2.5e-6") == 2.5e-6
    assert api.parse_si(" 1m ") == 1e-3
    assert api.parse_si(12) == 12.0
    for bad in ("", "abc", "1uu", "0.5um", None):
        with pytest.raises(UsageError):
            api.parse_si(bad)


def test_parse_values():
    assert api.parse_values("8,10,12") == [8, 10, 12]
    assert api.parse_values("5:25:5") == [5, 10, 15, 20, 25]
    assert api.parse_values("0.1:0.3:0.1") == pytest.approx([0.1, 0.2, 0.3])
    assert api.parse_values("0.18u,0.5u") == pytest.approx([0.18e-6, 0.5e-6])
    assert api.parse_values([1, "2m"]) == [1.0, 2e-3]
    for bad in ("5:1:1", "1:2", "1:5:0", ","):
        with pytest.raises(UsageError):
            api.parse_values(bad)


# -------------------------------------------------------------------- api
def test_query_point_is_width_normalised(synth_env):
    r = api.query("NCH", 0.5e-6, gmid=12, vds=0.9)
    p = r["point"]
    assert r["ok"] and r["temp_c"] == 27.0 and r["polarity"] == "n"
    assert r["interp"] == "log"                         # the default
    assert p["gmid"] == pytest.approx(12)
    assert p["gm_w"] / p["id_w"] == pytest.approx(12)
    assert p["w_per_id"] * p["id_w"] == pytest.approx(1)
    assert p["gain"] == pytest.approx(p["gm_w"] / p["gds_w"])
    assert p["ft"] == pytest.approx(p["gm_w"] / (6.283185307 * p["cgg_w"]))
    assert p["vov"] == pytest.approx(p["vgs"] - p["vth"])
    assert set(p) == set(r["units"])
    assert r["bias"]["l_on_grid"] and r["warnings"] == []


def test_default_vds_is_half_vmax(synth_env):
    assert api.query("NCH", 0.5e-6, gmid=12)["bias"]["vds"] == 0.9


@pytest.mark.parametrize("target", ["gm", "id"])
def test_size_hits_the_target_exactly(synth_env, target):
    r = api.size("NCH", 0.5e-6, gmid=14, w_unit_max=4e-6, **{target: 1e-3})
    s, p = r["sized"], r["point"]
    assert s[target] == pytest.approx(1e-3)
    assert s["gm"] / s["id"] == pytest.approx(p["gmid"])
    assert s["w"] == pytest.approx(s["id"] / p["id_w"])
    assert s["m"] * s["w_unit"] == pytest.approx(s["w"])
    assert s["w_unit"] <= 4e-6 * (1 + 1e-9)
    assert s["ro"] == pytest.approx(1 / s["gds"])


def test_size_warns_about_narrow_units(synth_env):
    r = api.size("NCH", 0.5e-6, gmid=10, id=1e-6)
    assert any("narrow-width" in w for w in r["warnings"])
    with pytest.raises(UsageError):
        api.size("NCH", 0.5e-6, gmid=10)
    with pytest.raises(UsageError):
        api.size("NCH", 0.5e-6, gmid=10, gm=1e-3, id=1e-4)


def test_off_grid_length_is_flagged_in_linear_mode(synth_env):
    r = api.query("NCH", 0.7e-6, gmid=12)
    assert not r["bias"]["l_on_grid"] and r["warnings"] == []
    r = api.query("NCH", 0.7e-6, gmid=12, interp="linear")
    assert r["interp"] == "linear"
    assert any("--interp log" in w for w in r["warnings"])


def test_temperature_selects_the_table(synth_env):
    import synth
    from gmid import pdk as pdkmod
    from gmid.errors import LutNotFoundError
    p = pdkmod.get()
    synth.write_lut(p.lut_path("NCH", "tt", 85), 85.0, ids_scale=2.0)
    a = api.query("NCH", 0.5e-6, vgs=0.7)
    b = api.query("NCH", 0.5e-6, vgs=0.7, temp=85)
    c = api.query("NCH", 0.5e-6, vgs=0.7, temp="85")
    assert (a["temp_c"], b["temp_c"]) == (27.0, 85.0) and b == c
    assert b["point"]["id_w"] == pytest.approx(2 * a["point"]["id_w"])
    assert a["warnings"] == [] and b["warnings"] == []
    assert api.size("NCH", 0.5e-6, vgs=0.7, id=1e-4, temp=85)["temp_c"] == 85
    assert api.sweep("NCH", "0.5u", vgs="0.6,0.7", temp=85)["temp_c"] == 85
    assert api.lut_info("NCH", temp=85)["lut_file"].endswith("_85C.npz")
    with pytest.raises(LutNotFoundError):
        api.query("NCH", 0.5e-6, vgs=0.7, temp=-40)


def test_old_table_at_another_temperature_is_announced(synth_env):
    """A pre-temperature file name is still the table for its corner; if
    it holds another temperature than the PDK default, the result says so."""
    import synth
    from gmid import pdk as pdkmod
    synth.write_lut(pdkmod.get().legacy_lut_path("NCH", "ff"), 85.0)
    r = api.query("NCH", 0.5e-6, gmid=12, corner="ff")
    assert r["temp_c"] == 85.0
    assert any("85 degC" in w and "27 degC" in w for w in r["warnings"])


def test_sweep_skips_unreachable_points(synth_env):
    r = api.sweep("NCH", "0.18u,0.5u", gmid="4:40:4", vds="0.45,0.9")
    assert r["n_rows"] == len(r["rows"]) > 0 and r["skipped"]
    assert r["n_rows"] + len(r["skipped"]) == 2 * 2 * 10
    assert r["columns"][:3] == ["l", "vds", "vsb"]
    with pytest.raises(OutOfRangeError):
        api.sweep("NCH", "0.5u", gmid="80,90")


def test_unknown_names(synth_env):
    for kw in (dict(device="XYZ"), dict(device="NCH", corner="zz"),
               dict(device="NCH", pdk="nope")):
        with pytest.raises(NotFoundError):
            api.lut_info(**kw)
    assert api.lut_info("nch_ckt")["device"] == "NCH"   # wrapper name, case


def test_inventory_and_info(synth_env):
    res = api.inventory()
    inv = res["pdks"][0]
    devs = {d["name"]: d for d in inv["devices"]}
    assert devs["NCH"]["lut_corners"] == ["tt"]
    assert devs["NCH"]["luts"] == [{
        "corner": "tt", "temp_c": 27.0,
        "file": synth_env["luts"] + "/synth_NCH_tt_27C.npz"}]
    assert devs["PCH"]["lut_corners"] == [] and devs["PCH"]["luts"] == []
    assert inv["default_temp_c"] == 27.0
    assert res["default_interp"] == "log"
    assert res["work_dir"] == synth_env["work"]
    info = api.lut_info("NCH")
    assert info["grid"]["l"][0] == pytest.approx(0.18e-6)
    assert info["grid"]["vgs"]["step"] == pytest.approx(0.02)
    assert info["l_breaks"] == []


def test_relative_model_lib_follows_the_descriptor(synth_env):
    from gmid import pdk as pdkmod
    assert pdkmod.get("synth").model_lib == synth_env["pdks"] + "/models.scs"


# -------------------------------------------------------------------- cli
def test_cli_query_json(synth_env):
    rc, out, err = cli(synth_env, "query", "NCH", "--l", "0.5u", "--gmid",
                       "12", "--json")
    assert rc == 0 and err == ""
    r = json.loads(out)
    assert r["ok"] and r["selector"] == {"gmid": 12.0}
    assert r["bias"]["l"] == pytest.approx(0.5e-6)


def test_cli_text_output(synth_env):
    rc, out, _ = cli(synth_env, "size", "NCH", "--l", "0.5u", "--vov",
                     "0.15", "--id", "100u", "--w-unit-max", "5u")
    assert rc == 0
    assert "sized for id=100 uA" in out and "gm/gds" in out and "fT" in out


@pytest.mark.parametrize("args, code, name", [
    (["query", "NCH", "--l", "0.5u"], 2, "usage"),
    (["query", "NCH", "--l", "0.5u", "--gmid", "12", "--vov", "0.1"], 2,
     "usage"),
    (["query", "NCH", "--l", "abc", "--gmid", "12"], 2, "usage"),
    (["size", "NCH", "--l", "0.5u", "--gmid", "12"], 2, "usage"),
    (["query", "XYZ", "--l", "0.5u", "--gmid", "12"], 3, "not_found"),
    (["query", "NCH", "--l", "0.5u", "--gmid", "12", "--corner", "zz"], 3,
     "not_found"),
    (["query", "NCH", "--l", "0.5u", "--gmid", "12", "--pdk", "nope"], 3,
     "not_found"),
    (["query", "NCH", "--l", "0.5u", "--gmid", "12", "--corner", "ff"], 3,
     "lut_not_found"),
    (["query", "PCH", "--l", "0.5u", "--gmid", "12"], 3, "lut_not_found"),
    (["query", "NCH", "--l", "0.5", "--gmid", "12"], 4, "out_of_range"),
    (["query", "NCH", "--l", "0.5u", "--gmid", "99"], 4, "out_of_range"),
    (["query", "NCH", "--l", "0.5u", "--vgs", "2.5"], 4, "out_of_range"),
    (["query", "NCH", "--l", "0.5u", "--gmid", "12", "--vds", "0"], 4,
     "out_of_range"),
    (["sweep", "NCH", "--l", "0.5u", "--gmid", "80,90"], 4, "out_of_range"),
])
def test_cli_exit_codes(synth_env, args, code, name):
    rc, out, err = cli(synth_env, *(args + ["--json"]))
    assert rc == code, err
    r = json.loads(out)
    assert r["ok"] is False and r["error"]["code"] == name
    assert r["error"]["message"] in err


def test_cli_clamp_moves_to_the_grid_edge(synth_env):
    rc, out, _ = cli(synth_env, "query", "NCH", "--l", "9u", "--vgs", "0.7",
                     "--clamp", "--json")
    assert rc == 0
    edge = api.query("NCH", 2e-6, vgs=0.7)["point"]
    r = json.loads(out)
    assert r["point"]["id_w"] == pytest.approx(edge["id_w"])
    assert any("clamped" in w for w in r["warnings"])
    # the result carries the VGS actually used, not the requested one
    rc, out, _ = cli(synth_env, "query", "NCH", "--l", "0.5u", "--vgs", "9",
                     "--clamp", "--json")
    assert json.loads(out)["point"]["vgs"] == pytest.approx(1.8)


def test_cli_interp_and_temp_options(synth_env):
    import synth
    from gmid import pdk as pdkmod
    synth.write_lut(pdkmod.get().lut_path("NCH", "tt", -40), -40.0,
                    ids_scale=0.5)
    base = ["query", "NCH", "--l", "0.7u", "--vgs", "0.373", "--json"]
    r = {k: json.loads(cli(synth_env, *(base + a))[1]) for k, a in dict(
        default=[], log=["--interp", "log"], lin=["--interp", "linear"],
        cold=["--temp", "-40"]).items()}
    assert r["default"]["interp"] == "log"
    assert r["default"]["point"] == r["log"]["point"]
    assert r["lin"]["point"]["id_w"] > 1.02 * r["log"]["point"]["id_w"]
    assert r["cold"]["temp_c"] == -40.0
    assert r["cold"]["point"]["id_w"] == pytest.approx(
        0.5 * r["log"]["point"]["id_w"])
    # VLUT_INTERP changes the default
    env = dict(synth_env, env=dict(synth_env["env"], VLUT_INTERP="linear"))
    assert json.loads(cli(env, *base)[1])["point"] == r["lin"]["point"]
    rc, out, err = cli(synth_env, "query", "NCH", "--l", "0.5u", "--gmid",
                       "12", "--temp", "125", "--json")
    assert rc == 3 and json.loads(out)["error"]["code"] == "lut_not_found"
    assert json.loads(out)["error"]["details"]["available_temps"] == [-40.0,
                                                                      27.0]


def test_cli_list_names_tables_and_directories(synth_env):
    rc, out, _ = cli(synth_env, "list")
    assert rc == 0
    assert "LUTs: tt @ 27 degC" in out and "LUTs: none" in out
    assert "work dir: " + synth_env["work"] in out
    assert "interp  : log" in out
    assert cli(synth_env, "--version")[1].startswith("vlut ")


def test_scratch_defaults_to_local_tmp(synth_env):
    """Without VLUT_WORK_DIR / VLUT_RUN_DIR nothing a simulator writes
    lands in the install directory: both default to /tmp/<user>/."""
    import getpass
    code = ("from gmid import config;"
            "print(config.WORK_DIR); print(config.RUN_DIR);"
            "print(config.work_path('char_x'))")
    env = {k: v for k, v in synth_env["env"].items()
           if k not in ("VLUT_WORK_DIR", "VLUT_RUN_DIR")}
    out = subprocess.run([sys.executable, "-c", code], env=env,
                         capture_output=True, text=True).stdout.split()
    user = getpass.getuser()
    assert out[0] == "/tmp/%s/vlut_work" % user
    assert out[1] == "/tmp/%s/vlut_runs" % user
    assert out[2].startswith(out[0] + "/char_x_p")
    env.update(VLUT_WORK_DIR="/x/w", VLUT_RUN_DIR="/x/r")
    out = subprocess.run([sys.executable, "-c", code], env=env,
                         capture_output=True, text=True).stdout.split()
    assert out[:2] == ["/x/w", "/x/r"]


def test_cli_sweep_csv(synth_env, tmp_path):
    rc, out, err = cli(synth_env, "sweep", "NCH", "--l", "0.18u,0.5u,1u",
                       "--gmid", "5:25:5")
    assert rc == 0 and err == ""
    rows = list(csv.DictReader(io.StringIO(out)))
    assert len(rows) == 15 and float(rows[0]["l"]) == pytest.approx(0.18e-6)
    assert {"gmid", "id_w", "w_per_id", "ft", "gain", "vgs",
            "vdsat"} <= set(rows[0])
    f = tmp_path / "s.csv"
    rc, out, _ = cli(synth_env, "sweep", "NCH", "--l", "0.5u", "--vov",
                     "0:0.3:0.05", "--csv", str(f), "--json")
    r = json.loads(out)
    assert rc == 0 and r["csv"] == str(f) and "rows" not in r
    assert len(f.read_text().splitlines()) == r["n_rows"] + 1


def test_cli_usage_and_help(synth_env):
    assert cli(synth_env)[0] == 2
    rc, out, _ = cli(synth_env, "--help")
    assert rc == 0 and "query" in out and "scan-il" in out
    rc, out, _ = cli(synth_env, "query", "-h")
    assert rc == 0 and "--gmid" in out


def test_plugin_inventory_format_is_unchanged(synth_env):
    """`vlut-cli pdks` is parsed by virtuoso/vlut_ade.il: one SKILL list."""
    rc, out, _ = cli(synth_env, "pdks")
    assert rc == 0
    assert out == ('(("synth" "synthetic test PDK" ("tt" "ff") '
                   '(("NCH" "n" ("tt")) ("PCH" "p" ()) ("NNAT" "n" ()))))\n')


def test_no_gui_modules_on_cli_paths(synth_env):
    code = ("import sys, gmid.cli, gmid.api, gmid.mcp_server;"
            "gmid.api.query('NCH', 0.5e-6, gmid=12);"
            "bad = [m for m in sys.modules if m.split('.')[0] in "
            "('PyQt5', 'matplotlib', 'scipy')]; sys.exit(1 if bad else 0)")
    r = subprocess.run([sys.executable, "-c", code], env=synth_env["env"])
    assert r.returncode == 0


# -------------------------------------------------------------------- mcp
def test_mcp_stdio_round_trip(synth_env):
    msgs = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
            "protocolVersion": "2025-06-18", "capabilities": {},
            "clientInfo": {"name": "t", "version": "0"}}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {
            "name": "vlut_size", "arguments": {
                "device": "NCH", "l": "0.5u", "gmid": 12, "gm": "1m"}}},
        {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {
            "name": "vlut_query", "arguments": {
                "device": "NCH", "l": 0.5e-6, "gmid": 99}}},
        {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {
            "name": "nope", "arguments": {}}},
        {"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {
            "name": "vlut_sweep", "arguments": {
                "device": "NCH", "l": [0.18e-6, 0.5e-6],
                "gmid": "5:25:5"}}},
        {"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": {
            "name": "vlut_query", "arguments": {
                "device": "NCH", "l": "0.5u", "gmid": 12, "temp": 85}}},
    ]
    r = subprocess.run([sys.executable, "-m", "gmid.mcp_server"],
                       input="".join(json.dumps(m) + "\n" for m in msgs),
                       env=synth_env["env"], capture_output=True, text=True)
    out = {m["id"]: m for m in map(json.loads, r.stdout.splitlines())}
    assert r.returncode == 0 and sorted(out) == [1, 2, 3, 4, 5, 6, 7]
    assert out[1]["result"]["protocolVersion"] == "2025-06-18"
    tools = {t["name"]: t for t in out[2]["result"]["tools"]}
    assert set(tools) == {"vlut_list", "vlut_info", "vlut_query",
                          "vlut_size", "vlut_sweep"}
    assert tools["vlut_query"]["inputSchema"]["required"] == ["device", "l"]
    assert all(t["annotations"]["readOnlyHint"] for t in tools.values())
    sized = json.loads(out[3]["result"]["content"][0]["text"])
    assert out[3]["result"]["isError"] is False
    assert sized["sized"]["gm"] == pytest.approx(1e-3)
    bad = json.loads(out[4]["result"]["content"][0]["text"])
    assert out[4]["result"]["isError"] and \
        bad["error"]["code"] == "out_of_range"
    assert out[5]["error"]["code"] == -32602
    assert json.loads(out[6]["result"]["content"][0]["text"])["n_rows"] == 10
    assert sized["interp"] == "log" and sized["temp_c"] == 27.0
    assert "temp" in tools["vlut_query"]["inputSchema"]["properties"]
    miss = json.loads(out[7]["result"]["content"][0]["text"])
    assert out[7]["result"]["isError"] and \
        miss["error"]["code"] == "lut_not_found"
