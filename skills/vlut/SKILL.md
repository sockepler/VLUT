---
name: vlut
description: gm/ID lookup tables for MOS devices (VLUT, `vlut-cli`). Use to size a transistor for a target gm or drain current, to read an operating point (VGS, Vdsat, fT, gm/gds, ID/W) at a given L and gm/ID, Vov or VGS, or to tabulate a device over L and bias.
---

# VLUT lookups

`vlut-cli` answers from pre-generated Spectre tables: milliseconds, no licence, no display. It is on PATH after `install.sh`; otherwise call `<install>/venv/bin/vlut-cli`. Options of every subcommand: `vlut-cli <subcommand> -h`.

## Steps

1. **Inventory**: `vlut-cli list --json`. Done when you hold the PDK name, the exact device name, and a corner and temperature listed in that device's `luts`.
2. **Grid**: `vlut-cli info <dev> --corner <c> --json`. Done when you have picked L from `grid.l` and know the VDS / VSB range, the reachable gm/ID range for that L, and every interval in `l_breaks`.
3. **Lookup**, always with `--json` (`nch` stands for the device name from step 1):
   - one point: `vlut-cli query nch --l 0.5u --gmid 12 --vds 0.6 --json`
   - a width: `vlut-cli size nch --l 0.5u --gmid 12 --gm 1m --vds 0.6 --w-unit-max 10u --json`
   - a table: `vlut-cli sweep nch --l 0.18u,0.5u,1u --gmid 5:25:1 --vds 0.6 --csv /tmp/$USER/nch.csv --json`
4. **Check**: exit code 0, and every entry of `warnings` either resolved (move L to a grid length, widen the unit) or carried into your answer.
5. **Report** the numbers together with `pdk`, `device`, `corner`, `temp_c`, `interp` and the bias, so the reader can reproduce the call.

## Conventions

- **Selector**: exactly one of `--gmid` [1/V], `--vov` [V], `--vgs` [V], `--idw` [A/m]. `size` adds exactly one target, `--gm` [S] or `--id` [A].
- **SI input**: L and W in metres with a suffix (`0.5u`, `180n`); a bare `0.5` means half a metre and fails.
- **Magnitudes**: VGS, VDS, VSB are positive for NMOS and PMOS alike (PMOS: |VSG|, |VSD|, |VBS|).
- **Per-width output**: keys ending `_w` are per metre of W. 1 A/m = 1 uA/um, 1 S/m = 1 uS/um, 1 nF/m = 1 fF/um; `w_per_id` in m/A = um/uA.
- **VDS**: defaults to half the device's maximum voltage. Pass the real drain bias: gds, gain and Vth follow it.
- **Corner and temperature**: `--corner`, `--temp` (degC). Without them the PDK defaults apply; the result names both (`corner`, `temp_c`).
- **Lists** (sweep only): `a,b,c` or `start:stop:step`, for `--l`, `--vds`, `--vsb` and the selector.

## Accuracy

- Interpolation is geometric along VGS and L (`interp: log`, the default): typically within 1 % of Spectre between grid lengths and in weak inversion. `--interp linear` is the straight-line method of older versions, several percent off between grid lengths; use it only to reproduce old numbers.
- An L inside an `l_breaks` interval straddles a model-bin boundary: gds and gain there are wrong in either mode. Use one of the two grid lengths.
- A table holds one corner at one temperature, one device of the characterised width (`w_char`), no mismatch. Treat the result as a starting size and confirm it with a simulation of the real circuit.

## Failures

| exit | `error.code` | next move |
|---|---|---|
| 2 | `usage` | fix the command line; `error.hint` shows the usage |
| 3 | `not_found` | take the name from `vlut-cli list` |
| 3 | `lut_not_found` | pick a corner / temperature that has a table (`error.details.available_temps`); generating one is a Spectre job (`error.hint` has the command) that needs the user's go-ahead |
| 4 | `out_of_range` | re-ask inside `error.details.valid`. `--clamp` moves the request to the grid edge and records it in `warnings`; say so if you use it |
| 5 | `simulator` | Spectre is not in the environment; run the `char` command through a login shell |

## Other entry points

- Python: `from gmid import api` — `api.query`, `api.size`, `api.sweep`, `api.lut_info`, `api.inventory` return the same dicts as `--json`.
- MCP: `<install>/venv/bin/vlut-mcp` (stdio) exposes the same five lookups as tools.
- Files: tables in `luts/` under the install directory (`VLUT_LUT_DIR`); Spectre scratch in `/tmp/$USER/vlut_work` (`VLUT_WORK_DIR`); plugin sweep results in `/tmp/$USER/vlut_runs` (`VLUT_RUN_DIR`). `vlut-cli list` prints the directories in use.
