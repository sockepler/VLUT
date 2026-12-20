# VLUT 使用手册（中文）

> 语言 / 言語: **中文** · [日本語](USAGE.ja.md)

**VLUT** 是一款基于 gm/id 方法的模拟电路设计工具。它用本机的 Cadence
Spectre 把晶体管特性做成查找表（LUT），在桌面 GUI 里浏览特性曲线、算尺寸、
做拓扑设计，并对 **ADE 网表做迭代定尺寸**。设计参考了
[ADT (Analog Designer's Toolbox)](https://adt.master-micro.com/)。

---

## 1. 运行环境

| 项目 | 要求 |
|------|------|
| 操作系统 | Linux（需要 X11，已在 RHEL8 验证） |
| 仿真器 | Cadence Spectre（`spectre` 在 PATH 中） |
| Python | 3.9 以上（脚本会自建 venv） |
| PDK | Spectre 模型库（带 corner section 的 `.lib`） |
| 原理图联动（可选） | virtuoso-bridge（local 模式） |

## 2. 安装与启动

```bash
git clone https://github.com/sockepler/VLUT.git && cd VLUT
./install.sh        # 建 venv + 装依赖 + 注册 vlut / vlut-cli / vlut-mcp + ADE 插件自启
cp pdks/example.yaml.template pdks/my_pdk.yaml   # 写自己的 PDK（或在 GUI 里新建）
vlut                # 启动桌面 GUI（也可 ./start.sh）
vlut-cli list       # 命令行：列出 PDK、器件和已有 LUT（见第 6 节）
```

`install.sh` 会自动选一个 3.9 以上的 Python 建 venv，把 `vlut`（GUI）、
`vlut-cli`（命令行）、`vlut-mcp`（MCP 服务器）三个启动器放到
`~/.local/bin`，并把 Virtuoso ADE 插件注册到 `~/.cdsinit` 自启。它不改
shell 的启动文件：`~/.local/bin` 不在 PATH 里时会提示要加的那一行。

| 选项 | 作用 |
|---|---|
| `--no-plugin` | 不改 `~/.cdsinit` |
| `--cli-only` | 不装 PyQt5 / matplotlib，只要 `vlut-cli` 和 `vlut-mcp`（无显示器的机器、给 agent 用） |
| `PYTHON=/path/python3.x ./install.sh` | 指定 Python |

- 界面语言（English / 日本語）和 PDK 在工具栏切换，选择会保存到下次启动。
- 工艺角（tt/ff/ss/…）也在工具栏选，所有页面统一生效。
- **LUT T [°C]** 选用哪个温度的 LUT（列出已表征的温度，默认是 PDK 的默认
  温度）。
- 还没有任何 PDK 时，GUI 启动后直接打开"新建 PDK"对话框。

## 3. 配置 / 新增 PDK

### 3.1 在 GUI 里新建 PDK（推荐）

点工具栏 **＋ Add PDK** 打开对话框，不用手写 yaml：

1. **Browse** 选一个 Spectre 模型库（带 `section` 的 corner `.lib`）——就是你
   ADE 里 "Setup → Model Libraries" 指向的那个文件。
2. 工具自动扫描（会跟随 `include`），列出 **corner section** 和 **BSIM MOS
   模型名（含极性）**。选对文件后会显示绿色提示"检测到 N 个 corner、M 个模型"；
   选错（如裸 `.mdl`/`.ckt`）会红色提示该选哪种文件。
3. 勾选要登记的 corner（默认 tt/ff/ss）和模型。每个模型的 Vmax 从名字自动
   猜（含 "33" 视为 3.3V），可改。
4. 设置抽出网格（L 列表、VSB、步长，有默认值）。
5. **Save** 写出 `pdks/<名字>.yaml` 并自动切换到该 PDK。会按 Vmax 分组建
   grid，3.3V 系自动剔除小于 lmin 的 L；BJT/电阻/MIM 的 section 若存在会自动
   补上（器件名可后续在 yaml 里补）。

之后到"器件表征"页就能给这个 PDK 生成 LUT。对话框内容过长时可滚动
（Save/Cancel 固定在底部）。

### 3.2 直接写 yaml

把 `pdks/<名字>.yaml` 放进去也会出现在 PDK 菜单里。格式：

```yaml
name: my_pdk180
title: "My 0.18um PDK"
model_lib: /path/to/models/spectre/xxx.lib   # 带 section 的 corner lib
mos_corners: [tt, ff, ss]
default_corner: tt
grids:                      # 抽出扫描网格（共享预设）
  g18:
    vmax: 1.8
    Ls: [0.18, 0.28, 0.5, 1.0, 2.0, 5.0]     # µm
    vsbs: [0.0, 0.3, 0.6, 0.9]               # V
    vgs_step: 0.02
    vds_step: 0.05
mos:
  nch: {polarity: n, grid: g18, wchar: 10e-6, desc: "core NMOS"}
  pch: {polarity: p, grid: g18, wchar: 10e-6, desc: "core PMOS"}
bjt:
  section: {tt: bjt_tt, ff: bjt_ff, ss: bjt_ss}
  models:
    pnp: [pnp_2x2, pnp_5x5]
res:
  section: {tt: res_tt, ff: res_ff, ss: res_ss}
  devices:
    rpoly: {subckt: rpoly_ckt, terms: 2, desc: "poly resistor"}
cap:
  section: {tt: mim_tt, ff: mim_ff, ss: mim_ss}
  devices:
    mim: {subckt: mim_ckt, desc: "MIM"}
```

要点：

- `wchar` 是抽出时的基准栅宽；结果按 W 归一化，建议取宽一点（10µm 左右）。
- 若 MOS 模型的 `lmin` 大于网格里最小的 L 会报错（如 CMI-2215）。native 等
  器件请单独配网格。
- LUT 存到 `luts/<pdk名>_<器件>_<corner>_<温度>C.npz`，例如
  `my_pdk180_nch_tt_27C.npz`（零下写作 `m40C`）。温度写在文件名里，所以在
  别的温度表征不会覆盖已有的表。旧版本生成的 `<pdk名>_<器件>_<corner>.npz`
  仍然可以读，不用改名。
- `default_temp: 27.0` 可写在 yaml 顶层，指定不给温度时用哪个温度的表。

## 4. 各页面用法

### 4.1 器件表征（Characterize）

首次使用先跑一次，生成 LUT：

1. 勾选目标 MOS 器件
2. 设 corner（工具栏）、温度、并行任务数
3. **Start** —— 每个 (L, VSB) 起一个 Spectre 任务（一个器件一个 corner
   约 1 分钟 / 6 并行）

抽出的 OP 参数：ids, vth, vdsat, gm, gds, gmbs, cgg, cgs, cgd, cgb, cdd,
css（四维网格 L × VSB × VDS × VGS）。全部按绝对值保存；Vth 对增强型器件
为正，耗尽型 / native 器件保留负号。

- 每个温度一个文件：换一个温度再跑，会多出一张表，工具栏的 **LUT T** 里就
  能选到。
- Spectre 的临时文件在 `/tmp/$USER/vlut_work`（可用 `VLUT_WORK_DIR` 改），
  跑完自动删除；出错时保留该次的网表和日志以便排查。
- 命令行等价写法：`vlut-cli char <pdk> <corner> <温度> <并行数> <器件...>`。

### 4.2 特性曲线（Curves）

任意派生量互相作图。X/Y 可选 gm/ID、ID/W、gm/gds、fT、Vth、Vdsat、Vov、
各种电容等；支持多 L 叠画、指定 VDS/VSB、对数轴、matplotlib 工具栏缩放/保存。

常用：

- **ID/W vs gm/ID** —— 电流密度设计图（定尺寸的基础）
- **fT vs gm/ID** —— 速度与效率的折中
- **gm/gds vs gm/ID** —— 各 L 的本征增益

### 4.3 查询 / 尺寸（Query / Size）

单点查询与 W 计算：

- 输入：器件、L、VDS、VSB + 「gm/ID」「VGS」「Vov」之一
- 输出：全部 OP 参数（含 fT、gm/gds、ID/W）
- 再在「尺寸目标」给定 gm 或 ID，可反推 **所需 W**（目标值精确命中）
- 表格上方一行显示用的是哪张表、温度和插值方式，以及需要注意的事项
  （例如 L 落在模型换 bin 的区间内）。
- **越界会报错**：L、VDS、VSB、VGS、Vov、gm/ID 超出表的范围时弹出错误并
  给出合法范围，不再显示夹到边界后的数。
- L 可以填网格之间的值：默认用对数插值（见 6.3）。

### 4.4 网表设计（Netlist Designer）—— 核心功能

读入 ADE 生成的网表，在真实偏置下做 gm/ID 迭代定尺寸。

**步骤：**

1. **Browse** 选 ADE 的 netlist 目录（有 `input.scs` 的那个），点 **Load**。
   - 同时支持 maestro 布局（`input.scs` + `include "netlist"`）和 si 直接
     导出（电路内联在 input.scs）
   - 不改原目录（复制到 `/tmp/$USER/vlut_work/design_p<进程号>/` 里操作）
2. 表格列出所有 MOS（自动识别 subckt 层次、`_ckt` 封装、`m=`/`mr=` 乘数）。
   点 **Run OP** 显示各管实测 ID / gm/ID / VGS / VDS / Vdsat / gm/gds。
3. 给要调的器件填 **「→ gm/ID」**（需要的话也填 **「→ L」**）。留空的器件
   锁定不变。
4. 设 **单体 W 上限 [µm]**（默认 10）。算出的总 W 会拆成若干个不超过该上限的
   单体 W × m 并联。
5. **Iterate** —— OP → 查 LUT 重算 W/m → 改网表 → OP …… 直到 W 收敛
   （一般 3~5 次）。
6. 保存结果：
   - **Save netlist** —— 导出定好尺寸的网表
   - **Push to Virtuoso** —— 经 virtuoso-bridge 直接改各原理图实例的
     `w` / `l` / `m`（`mr`）属性（用网表里 `// Library / Cell name` 注释
     定位目标 cell）

**说明：**

- 定尺寸改的是 subckt 母版，同一 subckt 的多个实例一起变（和改原理图一样）。
- `as/ad/ps/pd/nrd/nrs` 随单体 W 重算。
- 指向旧 PDK 的模型 include 会自动重映射到当前 PDK（对应 section、去重、无
  section 的 `.lib` 展开）；日志里 `[remap]` 行可查。
- ADE 里没赋值的设计变量（如 `parameters Vos`）会补 0。
- 差分对 / 电流镜等对称器件各自按实测 ID 独立定尺寸，收敛后 W 可能相差
  <1%；要严格一致就保存后手工对齐。
- 没测试台的裸 cell 网表也能读，但没偏置，OP 全零、无法迭代。

### 4.5 拓扑设计（Topologies）

内置拓扑的 gm/id 设计 + Spectre 验证：

| 拓扑 | 内容 |
|------|------|
| 共源级 | NMOS 输入 + PMOS 电流源负载 |
| 五管 OTA | NMOS 差分对 + PMOS 镜像 + 尾电流 |
| 两级 Miller OTA | 上述 + PMOS 共源第二级、Cc + Rz 补偿 |

填规格（GBW、CL、相位裕度、各处 gm/ID·L）→ **Design** 显示 W/L/ID 表和
预测指标（A0/GBW/PM/功耗/摆幅）→ **Spectre verify** 用真实模型跑 AC（用大
电感闭 DC 环的方式），显示实测 A0/GBW/PM 和 Bode 图。LUT 预测与实测通常在
2dB / 几个百分点内吻合。

### 4.6 无源器件 / BJT（Passives / BJT）

- **电阻**：给 W/L 实测，或给目标 R 反解 L（Spectre 单点）
- **MIM 电容**：给尺寸实测，或给目标 C 反解方形边长
- **BJT**：扫 VBE 出 |IC| 与 β 曲线（带隙设计用）

## 5. Virtuoso ADE 插件（不开 GUI，在 ADE 里直接跑）

把 `virtuoso/vlut_ade.il` 载入 Virtuoso 后，可以在 ADE 里做 gm/ID 扫描定
尺寸，并用 ADE/OCEAN 公式挑最优点。

### 5.1 载入

```
load("/path/to/VLUT/virtuoso/vlut_ade.il")
```

**每次自启**只需执行一次：

```
virtuoso/install_plugin.sh            # 往 ~/.cdsinit 加一段带保护的 load
virtuoso/install_plugin.sh --uninstall
```

（`install.sh` 在没加 `--no-plugin` 时会自动做这一步。）加载行带
`when(isFile ...)` 保护，文件不存在也不会中断 Virtuoso 启动。**VLUT** 菜单会
同时出现在 **CIW** 和 **每个 ADE Explorer / Assembler（Maestro）窗口内**
（通过窗口触发器自动注册，开 Maestro 就有）。三项：

- **Netlist current ADE/Maestro into VLUT…** —— 把当前打开的 ADE/Maestro
  会话网表化并一键导入表单
- **gm/ID Sweep Sizing…** —— 扫描定尺寸表单
- **PDK / LUT Manager…** —— 切换 PDK、表征 LUT

### 5.2 gm/ID Sweep Sizing 表单

**除数字和 parameter 外都不用手打**：目录用文件浏览，corner/PDK/器件/网名/
指标全是下拉或多选列表。

1. 导入网表（任选其一）：
   - **从 Maestro/ADE 一键**：开着 ADE Explorer/Assembler，用 CIW 菜单
     **Netlist current ADE/Maestro into VLUT…**，或表单上的 **Netlist open
     ADE/Maestro → import** 按钮。自动把当前会话网表化（`asiNetlist`）、读入
     其 netlist 目录并扫描（不用浏览）。
   - **手动**：**…or Browse netlist dir** 选有 `input.scs` 的目录，再点
     **Re-scan devices/nets** 解析。
2. **PDK / Corner** 下拉选择（corner 随 PDK 变）。
3. **扫描组（可多组）**：多选器件，填一串 gm/ID 值（`8 12 16`）和 L →
   **Add sweep group** 加入。加多组即可 **同时扫描**。**Combine** 选组合方式：
   - `product` = 各组所有组合（嵌套的二维及以上扫描）
   - `zip` = 各组等长、**同步**推进（锁步）
4. **固定组**：多选 Fixed devices + 填 Fixed gm/ID / L（数字）→ **Add fixed
   group** 加入固定组（可多组，**Clear** 清空）。
5. **Analysis**（ac/tran/dc）与 **Metric**。指标由 **net**/**net2** 下拉和
   **t1/t2/阈值** 数字自动拼成 ADE 公式：
   - AC 类：直流增益、相位裕度、GBW、单位增益频率、带宽
   - **tran（时间）类**：`V(net) at t1`、`dV net t1→t2`（两时刻电压差）、
     `dV (net−net2) at t1` / `|net−net2| at t1`（差分，如比较器输出）、
     `cross time @thr`（网穿过阈值的时刻＝判定时间）、
     `settle t (net vs net2 @thr)`（比较器建立＝\|net−net2\| 达到阈值的时刻）、
     `delay net→net2 @thr`、`peak-to-peak`
   例：`value(v("out") 5e-7)-value(v("out") 1e-9)`、
   `cross(abs(v("outp")-v("outn")) 0.9 1 "rising")`。**Goal** 选最大化/最小化。
   （用时间类指标记得把 Analysis 选成 tran。）
6. **Run sweep** —— 每个扫描点定尺寸（OP→LUT→OP）后跑网表自带分析；完成后
   在每点求指标，**Results** 表标出最优点。
7. **Plot metric vs gm/ID**（ViVA 指标曲线）、**Plot best waveform**（最优点
   波形）、**Apply best to schematic**（把最优 w/l/m 写回原理图）。

要用不常见的公式，可在 `vlut_ade.il` 顶部的 `VLUTMetricTypes` /
`VLUTWaveTypes` 里加一行（`("标签" "带 @net@/@t1@… 占位符的公式")`）。

### 5.3 PDK / LUT Manager 表单

- 选 **PDK** 后显示每个器件已表征了哪些 corner。
- **Characterize LUTs** —— 指定器件/corner/温度/并行数，后台表征（进度打到
  CIW）。
- 往 `pdks/` 加了新 yaml 后，点 **Refresh status** 刷新。

### 5.4 结果放在哪里

每次扫描的网表副本、Spectre psf 和日志都在
`/tmp/$USER/vlut_runs/sweep_<时间>/`。想换目录，就在启动 Virtuoso 的环境里
设 `VLUT_RUN_DIR`（建议仍放本机磁盘，这些文件大而且是临时的）。在没有图形
界面的会话里（`virtuoso -nograph`）加载插件只定义函数，不建菜单。

## 6. 命令行与 AI agent（vlut-cli / vlut-mcp）

`vlut-cli` 直接读已生成的 LUT：不启动 Spectre、不需要显示器，毫秒级返回。
适合写脚本，也是 AI agent（Claude Code 等）使用 VLUT 的入口。

### 6.1 五个查询命令

```bash
vlut-cli list                    # PDK、器件、corner、已有 LUT（含温度）和各目录
vlut-cli info nch                # 网格、电压范围、各 L 可达的 gm/ID、不可插值的 L 区间
vlut-cli query nch --l 0.5u --gmid 12 --vds 0.6           # 一个工作点
vlut-cli size  nch --l 0.5u --gmid 12 --gm 1m --w-unit-max 10u   # 按目标 gm 定 W
vlut-cli size  pch --l 1u --vov 0.2 --id 100u             # 按目标电流定 W
vlut-cli sweep nch --l 0.18u,0.5u,1u --gmid 5:25:1 --vds 0.6 --csv nch.csv
```

- 器件名用 `vlut-cli list` 打印的名字（上面的 `nch` / `pch` 只是示例）。
- **选择量**四选一：`--gmid` [1/V]、`--vov` [V]、`--vgs` [V]、`--idw`
  [A/m = µA/µm]。`size` 另给一个目标：`--gm` [S] 或 `--id` [A]。
- **单位**：L、W 用米并带后缀（`0.5u`、`180n`）；只写 `0.5` 表示 0.5 米，会报
  越界。电压一律写绝对值，NMOS / PMOS 相同（PMOS 即 |VSG|、|VSD|、|VBS|）。
- `--vds` 不给时取 vmax/2；`--vsb` 默认 0；`--corner`、`--pdk` 不给时取默认。
- `--temp 85` 选用 85 °C 的表；不给时取 PDK 的默认温度（`default_temp`，
  默认 27 °C）。有哪些温度看 `vlut-cli list`。
- `sweep` 的 `--l`、`--vds`、`--vsb` 和选择量可以写列表 `a,b,c` 或范围
  `起:止:步长`，输出 CSV（`--csv 文件`，不给则打到标准输出）。
- 每个子命令都有 `-h`。

### 6.2 输出与退出码

加 `--json` 得到机器可读的结果（全部 SI 单位，按宽度归一化的量以 `_w`
结尾：1 A/m = 1 µA/µm，1 S/m = 1 µS/µm，1 nF/m = 1 fF/µm）。结果里带有
`pdk`、`device`、`corner`、`temp_c`、`interp` 和偏置，便于复现；`warnings`
列出需要注意的事项。

| 退出码 | `error.code` | 含义 |
|---|---|---|
| 0 | — | 正常 |
| 2 | `usage` | 命令行写错（缺参数、数字格式不对） |
| 3 | `not_found` / `lut_not_found` | PDK、器件、corner 不存在，或该温度的 LUT 还没生成 |
| 4 | `out_of_range` | 请求超出 LUT 范围；`error.details.valid` 给出合法范围 |
| 5 | `simulator` | 找不到 Spectre 或 Spectre 失败（只有 `char`、`run` 会用到） |

### 6.3 插值与越界

- **默认对数插值**（`--interp log`，GUI 相同）：沿 VGS 和 L 对与 W 成正比的量
  （ID、gm、gds、电容）做几何插值，弱反型区和非网格 L 上比直线插值准得多。
  `--interp linear` 是旧的直线插值；L 不在网格上时，直线插值的 ID/W、fT 会
  偏几个百分点，结果里会有警告。环境变量 `VLUT_INTERP=linear` 可改默认值。
- **越界即报错**：L、VDS、VSB、VGS、Vov、gm/ID 超出表的范围时退出码为 4，
  不再悄悄夹到边界。确实想夹边时加 `--clamp`，结果的 `warnings` 会写明夹了
  什么，并给出实际使用的 VGS。GUI 的查询页同样报错。
- **模型分 bin 的 L 区间**：有的模型在某个 L 处换 bin，本征增益会跳变。
  `vlut-cli info` 的 `l_breaks` 列出这种区间；L 落在其中时 gds / 增益不可信
  （两种插值都一样），请改用区间两端的网格 L，或在 yaml 的 `Ls` 里加密后
  重新表征。

### 6.4 生成 LUT（需要 Spectre）

```bash
vlut-cli char <pdk> <corner> <温度> <并行数> <器件...>
vlut-cli char my_pdk180 tt 27 6 nch pch       # 写出 my_pdk180_nch_tt_27C.npz 等
vlut-cli char my_pdk180 tt 85 6 nch           # 85 °C 另存一个文件，不覆盖 27 °C 的表
```

Spectre 的临时文件写在 `$VLUT_WORK_DIR`（默认 `/tmp/$USER/vlut_work`），
跑完自动删除，只有成品表写进 `luts/`。

### 6.5 目录与环境变量

| 变量 | 默认值 | 内容 |
|---|---|---|
| `VLUT_PDK_DIR` | `<安装目录>/pdks` | PDK 定义（yaml） |
| `VLUT_LUT_DIR` | `<安装目录>/luts` | LUT |
| `VLUT_WORK_DIR` | `/tmp/$USER/vlut_work` | Spectre 临时目录（表征、网表设计、验证） |
| `VLUT_RUN_DIR` | `/tmp/$USER/vlut_runs` | ADE 插件 / `vlut-cli run` 的扫描结果（含 psf） |
| `VLUT_SPECTRE` | PATH 里的 `spectre` | Spectre 可执行文件 |
| `VLUT_INTERP` | `log` | 默认插值方式（`log` / `linear`） |

仿真产生的文件默认都在本机 `/tmp` 下，不会写进安装目录或主目录；`/tmp`
下的内容在没有 VLUT 进程运行时可以随时删除。要让插件用别的目录，需在启动
Virtuoso 的环境里设置 `VLUT_RUN_DIR`。

### 6.6 给 AI agent 用

- **Skill**：`skills/vlut/SKILL.md` 写明了 agent 的操作步骤。Claude Code：
  `ln -s <安装目录>/skills/vlut ~/.claude/skills/vlut`。其他 agent 读仓库根
  目录的 `AGENTS.md`。
- **MCP**：`vlut-mcp` 是 stdio 服务器，提供 `vlut_list`、`vlut_info`、
  `vlut_query`、`vlut_size`、`vlut_sweep` 五个工具，参数与命令行相同。
  例如 Claude Code：`claude mcp add vlut -- <安装目录>/venv/bin/vlut-mcp`。
- **Python**：`from gmid import api`，`api.query(...)`、`api.size(...)`、
  `api.sweep(...)`、`api.lut_info(...)`、`api.inventory()` 返回与 `--json`
  相同的字典。
- 只装命令行（不装 PyQt5 / matplotlib）：`./install.sh --cli-only`。

## 7. 疑难排查

| 现象 | 原因与对策 |
|------|-----------|
| “LUT not found” | 该器件×corner 还没表征 → 到"器件表征"页生成 |
| “no 27 degC LUT … tables exist for 85 degC” | 这个 corner 只有别的温度的表 → 工具栏 **LUT T** 或 `--temp` 选已有温度，或在该温度表征 |
| “… is outside the … LUT grid” / 退出码 4 | 请求超出表的范围；错误信息里有合法范围。L 的单位是米（`0.5u`） |
| `vlut` 提示需要 PyQt5 | 这是 `--cli-only` 安装；重跑 `./install.sh` 装上 GUI |
| 表征报 CMI-2215 | 网格的 L 小于模型 lmin → 改 yaml 网格 |
| Run OP 报 SFE-675 | 模型 include 的 section 不对 → 一般会自动重映射，看日志 `[remap]` |
| Run OP 报 “no components” | 没测试台的裸 cell 网表（无偏置） |
| 迭代不收敛 | 目标 gm/ID 在该偏置下不可达（电流源没饱和等）→ 看日志 ΔW 与 OP，放宽目标 |
| GUI 起不来 | 检查 X11/DISPLAY；SSH 用 `ssh -X` |
| Push to Virtuoso 失败 | 确认 virtuoso-bridge 已启动、Virtuoso 侧 CIW 已 `load(...)` |
| 插件表单 Browse 没反应 | 没装 `zenity`；手填路径或安装 zenity |
| 插件扫描后器件为空 | 弹框会提示；多半是表单里选的 PDK 与网表器件型号不匹配 |

## 8. 目录结构

```
pdks/*.yaml        PDK 定义（GUI 的 ＋Add PDK 或手写）
pdks/example.yaml.template  PDK 模板
gmid/              Python 包（分析引擎 + GUI）
  char_mos.py      LUT 表征（并行 Spectre）
  lut.py           LUT 插值 / 反查 / 定尺寸
  api.py           查询 API（返回字典；命令行和 MCP 共用）
  mcp_server.py    vlut-mcp（MCP stdio 服务器）
  pdk.py / pdkscan.py  PDK 定义读取 / 模型库扫描
  netlist.py       ADE 网表解析/编辑/OP deck 生成
  designer.py      gm/ID 迭代定尺寸（W + multiplier）
  topologies.py    内置拓扑设计
  verify.py        验证测试台生成
  passives.py      R/MIM/BJT 计算
  cli.py           vlut-cli（查询命令 + 插件用的无界面引擎）
  qtgui/           PyQt5 GUI（每页一个模块 + 新建 PDK 对话框）
virtuoso/vlut_ade.il      Virtuoso ADE 插件（SKILL）
virtuoso/install_plugin.sh  插件自启安装/卸载
skills/vlut/SKILL.md      给 AI agent 的使用说明
tests/             pytest 测试（合成器件模型，不需要 Spectre）
luts/              生成的 LUT（.npz，不入库）
/tmp/$USER/vlut_work, /tmp/$USER/vlut_runs   Spectre 临时目录、扫描结果（不在安装目录里）
```
