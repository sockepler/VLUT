# VLUT — gm/id Design Tool (GUI, command line, MCP)

**VLUT** is a gm/id lookup-table analog design tool driven by a local
Cadence Spectre, inspired by [ADT](https://adt.master-micro.com/).
Desktop GUI (PyQt5, English / 日本語 UI), a headless command line for
scripts and AI agents, and a Virtuoso ADE plugin.

**使用手册 / 使用マニュアル: [中文](docs/USAGE.zh.md) · [日本語](docs/USAGE.ja.md)**

## Setup & launch

```bash
./install.sh                                     # venv + deps + launchers on PATH
                                                 #   + Virtuoso ADE plugin auto-load
cp pdks/example.yaml.template pdks/my_pdk.yaml   # describe your PDK (or use the GUI)
vlut                                             # desktop GUI (or ./start.sh)
vlut-cli list                                    # command line
```

`install.sh` picks a Python ≥ 3.9, creates `venv/`, pip-installs the
package with the GUI extra, and puts three launchers into `~/.local/bin`:
`vlut` (GUI), `vlut-cli` (lookups, plugin engine) and `vlut-mcp` (MCP
server). It registers the Virtuoso ADE plugin to auto-load on startup
(skip with `--no-plugin`; manage via `virtuoso/install_plugin.sh`) and
does not edit shell startup files.

- `./install.sh --cli-only` installs without PyQt5 / matplotlib: the
  lookups, the MCP server and the plugin engine only (headless hosts,
  agents). With pip: `pip install .` (command line) or
  `pip install '.[gui]'`.
- Requires Linux, `spectre` in PATH to generate tables and run netlists
  (lookups need neither Spectre nor a display), X11 for the GUI, and a
  Spectre corner-section model library from your PDK.
- Language, PDK, corner and table temperature are selected in the toolbar.

## Tabs

| Tab | Function |
|-----|----------|
| Curves | Plot any derived quantity vs any other (gm/ID, ID/W, gm/gds, fT, Vth, …), multiple L, VDS/VSB adjustable |
| Query / Size | Full op lookup at given gm/ID (or VGS/Vov); compute W from target gm or ID. Input outside the table is an error, not clamped |
| **Netlist Designer** | Load an ADE-generated netlist, auto-detect PDK devices, run Spectre OP with the netlist's own biasing, enter per-device gm/ID (and L) targets, then iterate OP → LUT resize → OP … until W converges. W is split into m parallel units below a per-unit width cap. Save the sized netlist or push w/l/m back to the Virtuoso schematics via virtuoso-bridge |
| Topologies | Built-in CS stage / 5T OTA / two-stage Miller OTA: gm/id design + one-click Spectre AC verification (A0/GBW/PM + Bode) |
| Passives / BJT | Resistor measure/solve-L, MIM measure/solve-size, BJT VBE sweeps (IC/β) |
| Characterize | Generate MOS LUTs per device/corner/temp with parallel Spectre jobs (one table file per temperature) |

## Command line and AI agents

`vlut-cli` reads the generated tables without Spectre, Qt or a display:

```bash
vlut-cli list                                    # PDKs, devices, corners, LUTs, directories
vlut-cli info nch                                # grid, ranges, lengths to avoid
vlut-cli query nch --l 0.5u --gmid 12 --vds 0.6  # VGS, Vdsat, ID/W, fT, gm/gds ...
vlut-cli size  nch --l 0.5u --gmid 12 --gm 1m    # W (and gds, ro, C) for a target
vlut-cli sweep nch --l 0.18u,0.5u --gmid 5:25:1 --csv nch.csv
vlut-cli char my_pdk tt 27 6 nch pch             # generate tables (Spectre)
```

Device names are the ones `vlut-cli list` prints. Add `--json` for
machine-readable output (SI units), `--temp 85` for the table of another
temperature, `--corner ss` for another corner.

- **Interpolation** is geometric along VGS and L by default (`--interp
  log`; the GUI uses the same): within a fraction of a percent between
  grid lengths and in weak inversion, where straight-line interpolation
  (`--interp linear`, the behaviour before 0.2) is several percent off.
  `VLUT_INTERP=linear` restores the old default.
- **Out of range is an error**: a request outside the table exits with
  code 4 and names the valid range instead of being clamped (`--clamp`
  opts in, and says so in `warnings`).
- Exit codes: 0 ok, 2 usage, 3 PDK/device/corner/LUT not found, 4 out of
  range, 5 Spectre missing or failed.
- Agents: `AGENTS.md`, and the skill `skills/vlut/SKILL.md` (for Claude Code,
  link it as `~/.claude/skills/vlut`).
- MCP: `vlut-mcp` is a stdio server exposing the same lookups
  (`claude mcp add vlut -- <install>/venv/bin/vlut-mcp`).
- Python: `from gmid import api` (`api.query`, `api.size`, `api.sweep`).
- Tests: `venv/bin/pip install pytest && venv/bin/python -m pytest tests`
  (synthetic device model and a stand-in simulator; no Spectre needed).

### Where files go

| what | default | override |
|---|---|---|
| PDK descriptors | `<install>/pdks/*.yaml` | `VLUT_PDK_DIR` |
| tables | `<install>/luts/<pdk>_<dev>_<corner>_<T>C.npz` | `VLUT_LUT_DIR` |
| Spectre scratch (characterization, netlist designer, verification) | `/tmp/$USER/vlut_work` | `VLUT_WORK_DIR` |
| ADE-plugin / `vlut-cli run` sweep results | `/tmp/$USER/vlut_runs` | `VLUT_RUN_DIR` |
| simulator | `spectre` on PATH | `VLUT_SPECTRE` |

Nothing a simulator writes lands in the install or home directory, so an
install on a network file system stays small. The table temperature is
part of the file name: characterizing at 85 °C adds a table and leaves the
27 °C one alone. Tables named `<pdk>_<dev>_<corner>.npz` by earlier
versions are still read.

## ADE plugin (in-Virtuoso sweep sizing)

`virtuoso/vlut_ade.il` embeds VLUT in the Virtuoso CIW. With an ADE
Explorer/Assembler (Maestro) session open, one menu click netlists the
current session and imports it (`asiNetlist` + `asiGetNetlistDir`) — no
manual browsing. Then set design variables + fixed/swept gm/ID targets in
the form, and for each swept value it resizes the netlist (op → LUT → op)
and runs the netlist's own ADE analyses. Any ADE/OCEAN calculator formula (`gainBwProd`, `phaseMargin`,
`ymax(db20(...))`, …) is the metric; results come back as a table with the
best point marked, a metric-vs-gm/ID ViVA plot, a best-point waveform plot,
and one-click push of the best `w/l/m` to the schematics. The headless
engine is `vlut-cli` (`scan` / `run job.json` / `apply`). See
[virtuoso/README.md](virtuoso/README.md).

## PDK support

PDKs are described by `pdks/<name>.yaml` — model lib path, corner
sections, MOS devices with sweep grids, BJT/resistor/cap device lists.
The desktop GUI can **create one for you**: the **＋ Add PDK** button in
the toolbar opens a dialog that browses to a Spectre model library,
auto-detects its corner sections and BSIM MOS models, and writes the
yaml — no hand-editing needed for the gm/id core. See
[pdks/example.yaml.template](pdks/example.yaml.template) for the format.
The descriptor files are gitignored: site-specific PDK data never leaves
your machine. Multiple PDKs can be installed side by side and switched
from the toolbar; LUTs are stored per PDK in
`luts/<pdk>_<dev>_<corner>_<T>C.npz` (~1 min per device·corner to
generate).

Binned model cards can change the intrinsic gain abruptly at a bin
boundary. `vlut-cli info <dev>` lists such length intervals (`l_breaks`)
and lookups inside one carry a warning; add grid lengths next to the
boundary (`Ls` in the yaml) and regenerate to narrow the interval.

## Netlist Designer details

- Accepts both ADE layouts: maestro (`input.scs` + `include "netlist"`)
  and direct si export (design inline in input.scs). The directory is
  copied to `$VLUT_WORK_DIR/design_p<pid>/` — originals are never modified.
- Handles subckt hierarchy, `\` continuations, `w=(...)` parameter
  parens, `<model>_ckt` inline mismatch wrappers (`mr=` multiplier).
- Model includes pointing at removed/renamed PDK installs are
  auto-remapped to the active PDK (section-aware, deduplicated,
  section-less `.lib` includes expanded); see the remap log.
- Sizing edits the subckt master — all hierarchical occurrences change
  together, matching schematic semantics. `as/ad/ps/pd/nrd/nrs` follow
  the per-unit W; total W is split into m units below "Max unit W".
- Push-to-Virtuoso uses the `// Library name / Cell name` headers in
  the netlist to open each schematic and set instance `w`/`l`/`m`
  properties (requires virtuoso-bridge in local mode).

## Verified behaviour

LUT prediction vs Spectre (typical 0.18 µm process, tt, 27 °C):
5T OTA 40.5→40.3 dB, CS stage 38.0→37.9 dB, Miller OTA 77.6→77.8 dB with
PM 66→64°. Netlist iteration: a 7-device Miller OTA started from uniform
wrong sizes converges in 4 iterations with every gm/ID within 1 % of
target and unit widths within the configured cap.

## Layout

```
pdks/example.yaml.template   PDK descriptor template (real ones gitignored)
gmid/pdk.py                  PDK registry
gmid/char_mos.py             LUT characterization engine (parallel Spectre)
gmid/lut.py                  LUT interpolation / inverse lookup / sizing
gmid/api.py                  lookup API (plain dicts) behind the CLI and MCP server
gmid/cli.py                  vlut-cli: lookups + ADE plugin engine
gmid/mcp_server.py           vlut-mcp: MCP stdio server
gmid/config.py               directories, simulator, defaults (environment)
gmid/netlist.py              ADE netlist parser/editor + op-deck builder
gmid/designer.py             netlist-driven gm/id iteration (W + multiplier)
gmid/topologies.py           built-in topology design procedures
gmid/verify.py               verification testbench generation
gmid/passives.py             R/MIM/BJT one-shot calculators
gmid/i18n.py                 EN/JA strings
gmid/qtgui/                  PyQt5 GUI (main + one module per tab)
skills/vlut/SKILL.md         agent skill: how to drive vlut-cli
tests/                       pytest suite (synthetic device, stand-in simulator,
                             offscreen GUI, real-LUT sanity)
```
