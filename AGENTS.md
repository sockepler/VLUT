# VLUT

gm/ID lookup-table design tool: Spectre characterises each MOS device once into `luts/<pdk>_<dev>_<corner>_<T>C.npz`; a PyQt5 GUI (`vlut`), a headless CLI (`vlut-cli`), an MCP server (`vlut-mcp`) and a Virtuoso ADE plugin read those tables.

## Using the tool

To size a transistor or look up a device, follow `skills/vlut/SKILL.md`.

## Changing the code

| path | role |
|---|---|
| `gmid/config.py` | directories, simulator and defaults, each with an environment override |
| `gmid/lut.py` | table files, loading, interpolation, inverse lookups |
| `gmid/api.py` | lookup API returning plain dicts (CLI and MCP wrap it) |
| `gmid/cli.py` | `vlut-cli`: lookups, plus the plugin engine (`pdks`, `scan`, `scan-il`, `run`, `apply`, `char`) |
| `gmid/mcp_server.py` | `vlut-mcp`, JSON-RPC over stdio, standard library only |
| `gmid/char_mos.py` | Spectre characterisation that writes the tables |
| `gmid/designer.py`, `gmid/netlist.py` | netlist-driven iterative sizing (needs Spectre) |
| `gmid/qtgui/` | desktop GUI; the only place that imports Qt or matplotlib |
| `virtuoso/vlut_ade.il` | ADE plugin; parses the stdout of the plugin-engine commands |

Contracts a change must keep:

- **One lookup path**: GUI, CLI, MCP and the sizing loop all go through `MosLUT.query()`. Its defaults are the product defaults: `interp=None` takes `config.DEFAULT_INTERP` (log), `strict=True` raises `OutOfRangeError` outside the grid. Only a caller that corrects the result itself (the netlist sizing loop) passes `strict=False`.
- **Plugin stdout**: `pdks`, `scan-il`, `run`, `apply`, `char` keep their output format and argument order.
- **Headless**: everything outside `gmid/qtgui/` imports with numpy and PyYAML alone.
- **Tables are generated data**: change the grid in the PDK descriptor and regenerate with `vlut-cli char`; table files are never edited. The file name carries the temperature; names without it are read for backward compatibility and never written.
- **Simulator output goes to scratch**: anything Spectre writes belongs under `config.WORK_DIR` or `config.RUN_DIR` (default `/tmp/$USER/...`), through `config.work_path()` so that concurrent processes do not collide. Never under the install or home directory.
- **No site data in the repository**: PDK descriptors, model-library wrappers and tables are gitignored and stay on the machine that owns the PDK. Tests use the synthetic device in `tests/synth.py` and the stand-in simulator `tests/fake_spectre.py`; documentation uses made-up device names.

A change is done when `python -m pytest tests` passes in an environment with PyQt5 (GUI tests run offscreen) and in one without. `tests/test_real_luts.py` checks real tables from `luts/` or `$VLUT_TEST_LUT_DIR` and skips without them; run it against real tables after touching `gmid/lut.py` or regenerating tables.
