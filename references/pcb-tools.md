# PCB 离线计算工具

所有工具读取本地数据，输出 JSON，不连接编辑器。调用前确认工程、版次、单位和分析范围。不要把未经核实的字段填成零或直接采用样例验收结果。

## 运行

当前电脑可在 `easyeda-pcb-layout` 根目录用同级虚拟环境。以下示例只读随包数据。

```powershell
$python = '..\.venv-pcb-tools\Scripts\python.exe'
& $python -B scripts/board_preflight.py assets/board-preflight.json
& $python -B scripts/component_collision.py assets/placement.json
& $python -B scripts/layout_score.py assets/placement.json
& $python -B scripts/diff_impedance.py assets/impedance.json
& $python -B scripts/return_path.py assets/return.json
& $python -B scripts/trace_corners.py assets/corners.json
& $python -B scripts/compare_routes.py assets/routes.json
& $python -B scripts/via_distribution.py assets/vias.json
& $python -B tests/test_tools.py
& $python -B tests/test_board_preflight.py
```

新电脑使用 Python 3.10 或更新版本。在技能目录运行 `python -m venv ../.venv-pcb-tools`，再用该环境的 Python 执行 `-m pip install -r scripts/requirements.txt`。Windows 解释器见上例，Linux 和 macOS 通常用 `../.venv-pcb-tools/bin/python`。依赖为 [NumPy 与 Shapely](../scripts/requirements.txt)。转板预检和散热孔分布只需 Python 标准库。

每个脚本可把文件名改成 `-` 从标准输入读 UTF-8 JSON。解析成功退出码为 0，仍需检查报告。带 `status` 的工具按下表解释。

| 返回值 | 含义 |
|---|---|
| `ok` | 指定范围的检查完成，或计算结果可供比较。不能据此证明整板合格。 |
| `review` | 有待核实的几何或数值现象。逐项看 `alerts`、`findings` 与 `missing`。 |
| `fail` | 命中了明确限制或确认的碰撞。 |
| `unknown` | 证据不全或可比较方案不足。 |
| `error` | 输入、依赖或计算异常。修正数据再运行，通常退出码 2。 |

`input_sha256` 标识本次展开后的 JSON 输入。外部实铜另有 `plane_sha256`。原有孔位脚本直接返回几何指标。所有输出均需核实分析范围，遇到 `missing` 先保留该项未知。实际检查记录与模拟案例分开保存。

## 数据准备

- 从 [EDA Agent 或网关](gateway.md) 获取本轮快照。可用统一 JSON，也可让配置文件的 `source` 指向已有快照 JSON。路径相对主输入文件，标准输入时相对工作目录。仅使用可信本地文件。工程字段因版本而异，先核对并转换下述字段，原始导出缺少数据时标明。供不同工具共用的是同一版本、同一坐标系和同一选择范围。
- 尺寸默认跟随显式 `unit`（`mm` 或 `mil`）。旧数据无单位时可追加 `--unit mil` 或 `--unit mm`。带 `_mm`、`_mm2` 后缀的量固定用毫米或平方毫米。旋转为逆时针度数。统一轴向和镜像，旋转后的焊盘中心用板上绝对坐标。
- `lines` 每段包含 `net, layer, a, b, width`，坐标形如 `[x,y]`。也支持同网同层同宽的 `points` 折线或 `tracks` 列表。`vias` 用 `net,x,y,diameter,hole,layers`，其中 `layers` 列举实际可接入层 ID。各层实铜接触另验。几何扫描可用 `nets` 数组或 `--nets TX0_P TX0_N` 选网。涉及圆弧时先按已知公差处理，原弧接点用切线复核。折线逼近产生的角点不能直接当作实际拐角。
- `parts` 或 `components` 每项含 `ref`（或 `designator`）、`layer`、`center`（或 `x,y`）。`pins` 或 `pads` 的每项用 `n,net,x,y,layer,rot,shape`。`shape` 可为 `["RECT",宽,高,0]`、`["ELLIPSE",宽,高]`、`["OVAL",宽,高]`。异形焊盘可传绝对坐标的 `polygon`。多边形支持点列，或带 `outer` 和 `holes` 的对象。圆边计算为多边形近似，接近公差时复核原生几何。

## 转板与物理叠层

[board_preflight.py](../scripts/board_preflight.py) · [六层合成样例](../assets/board-preflight.json) · [RK3568-A1 实作方法](rk3568-workflow.md)

使用 Python 标准库。适用于从原理图生成 PCB 前后、换层或换封装后，以及保存重开时。它只比较输入记录。不能验证铜是否真正导通、实际坐标、阻抗、NC 标记或生产资格。

```sh
python scripts/board_preflight.py assets/board-preflight.json
```

样例中两个元件共有 5 个逻辑引脚、6 个实体焊盘。J1 不进 BOM 但仍然上板，两个 SH 焊盘都应接 GND。把其中一个实体焊盘改成 LINK，预期出现 `pad_net_mismatch`。把中间四层铜删掉，保留启用层清单，预期出现 `copper_set_mismatch`。在临时副本上试验。

### 接入自己的数据

可只查转板或只查叠层。下面是带外部文件的输入举例，文件路径相对输入 JSON 所在目录。将其保存成 `job.json`，把文件名、层号和同号焊盘数量换成当前板的实际数据，再运行 `python scripts/board_preflight.py job.json`。

```json
{
  "revision": "demo-r1",
  "schematic": "schematic.net",
  "pcb": "board.net",
  "pads": "numbered-pads.json",
  "pad_counts": {"J1": {"SH": 2}},
  "active_copper": [1, 2, 15, 16, 17, 18],
  "stackup": "stackup.json"
}
```

`schematic`、`pcb`、`intent`、`pads` 和 `stackup` 可内嵌 JSON，或用字符串指向可信本地 UTF-8 JSON 文件（.json 或 .net）。文件中的实际内容必须是 JSON。标准输入用 `-`，相对路径基于当前工作目录。对接模型时由本地适配器读取获准文件并内嵌数据，避免让远端选择本机路径。

- **转板前**提供 `schematic` 和完整的 `intent`。例如 `{"U1":{"A1":"DQ0","B2":""}}` 在此仅说明格式。用独立核实过的全量位号、引脚和网名表，不要从被测网表复制答案。
- **转板后**同时给 `schematic` 与 `pcb`，可继续给 `intent`。两侧使用同一工程、同一板的 JLCEDA JSON 网表。按 `components[唯一ID].props` 与 `pinInfoMap[引脚号]` 读取。逐一比较唯一 ID、位号、器件、封装、名称、供应商及制造商编号、BOM 和上板标记，以及各脚网名。只有原理图里明确标记 `Convert to PCB=no` 的元件跳过。板上独有的零件需事先核清设计范围，不能因报告有差异就删除。空字符串是显式未分配，缺失或 null 不能代替它。
- **两份网表也可能一起错。** 缺少独立清单时，如果两个以上带数字子序号的位号有共同前缀、相同器件和封装、引脚号集合互不重叠，工具提示 `possible_split_device`。按实际部件关系核对。合法带点位号也可能出现，勿自动合并。
- **实体焊盘**另给 `pads` 完整数组。每项为 `{"ref":"J1","pin":"SH","id":"left","net":"GND"}`，引脚号用字符串，ID 在单器件内唯一。来自实际焊盘，不能从去重后的网表反推。默认每个引脚应有一个带号焊盘，用 `pad_counts` 声明封装明确要求的其他数量。无号的机械孔、开窗另查。
- **叠层**提供实际启用的 `active_copper` 层 ID 集合与物理回读 `stackup`。按 `layers[].zIndex` 排序，`kind` 区分 copper、dielectric 和外部辅助层，铜层用 `layerId`，铜厚和介质厚用 `thickness`。明确 `unit` 为 mm 或 mil。相邻介质子层会累加。可用 `expected_order` 检查目标顺序；要校验介质厚度，同时给 `expected_gaps_mm` 和项目允许的绝对偏差 `gap_tolerance_mm`。不提供目标时只报告实得层序、介质间距、以首层铜中心为零点的 `centres_mm` 和铜加介质厚度。阻焊、材料、Dk 与生效规则另查。

### 读报告

看顶层 `status`、`missing`，再看 `checks.transfer`、`checks.pads` 和 `checks.stackup` 的独立结果。`not_checked` 列出未请求项。可疑分组为 `review`，缺证据为 `unknown`，存在明确差异为 `fail`，格式错误为 `error`。退出码 0 表示完成计算。标记为 `partial` 或 `staleRisk` 的数据不能用于验收。各来源没有版本信息时，工具不能确认同版，需自己在导出时核对。

每项分别统计 `finding_counts`、`alert_count` 和 `missing_count`，默认各展示前 20 条明细。要保留全部，传 `"detail_limit": null`。外部文件内容按解析后的 JSON 计算 `evidence_sha256`，要与主输入摘要一起保存。

## 器件碰撞

[component_collision.py](../scripts/component_collision.py) · [输入示例](../assets/placement.json)

- `body:[宽,高]` 绕中心按 `rot` 或 `rotation` 旋转。本体偏心或不规则时用已经变换到板上的 `body_polygon`。`bbox` 仅作为库外框估计。没有真实本体时给出未知和候选，不将代理轮廓判为真实碰撞。
- `scope` 可选 `body`、`pad` 或默认 `both`。检查不同器件的本体互碰和焊盘互碰。`1/top` 与 `2/bottom` 分面，`12/both` 两面检查。面间高度、贴装空间、本体跨压其他焊盘和同器件内部间距另验。
- 按本板给 `body_gap, pad_gap, edge_gap`，省略时仅筛查接触和重叠。有 `outline` 时查板外与开槽。`keepouts` 每项用 `id,layer,polygon`。连接器特许外伸和不同电气规则分组处理。看 `issues` 中的对象、要求值、实际间距和 `proxy`。

## 布局评分

[layout_score.py](../scripts/layout_score.py) · [带目标的试摆](../assets/placement.json)

先执行碰撞检查，按同一份 `goals` 比较候选。指标由项目需求决定。`pin_distance` 用两只 `pins` 的中心直线距离，`hpwl` 用单个 `net` 的各焊盘中心包围盒宽高之和，`align_x/align_y` 用 `refs` 中心在相应轴的跨度，`gap` 用两个 `refs` 的本体最短距离。前四项越小越好，最后一项越大越好。

每个目标给正数 `target`、可选 `weight`（默认 1）和可选硬界限 `limit`。满足目标得 100 分，未满足时按目标与实测中较小值除以较大值折算，再按权重取均值。缺关键数据或违反硬条件时 `score` 为空，`soft_score` 仅供诊断。没有目标时保留可计算的 HPWL。间距和距离指标不能替代实际走通、供电、时序和热验证。

## 差分阻抗

[diff_impedance.py](../scripts/diff_impedance.py) · [微带示例](../assets/impedance.json)

输入实际截面。`width` 为每根线的宽度，`gap` 为铜边净距，`height` 为线底到下参考面距离，`thickness` 为铜厚，`er` 为相对介电常数。`model=microstrip` 上方为空气，可提供 `mask` 和 `mask_er` 模拟填满间隙并高出铜顶指定厚度的平坦阻焊。`model=stripline` 用均匀介质，另给线顶到上参考面的 `top_height`。`target_ohm` 与 `tolerance_pct` 来自项目。只给目标时报告偏差，不自行设公差。

用非均匀网格求解二维静电场，按对称奇模计算介质和真空电容，差分阻抗取奇模阻抗的两倍。`resolution` 从 8 到 40，默认 32。`refinement_delta_ohm` 是两种网格的差值，不是误差上限。近容差边界或网格变化明显时提高分辨率并用板厂模型复验。假设等宽矩形铜、连续参考面和均匀截面，未建模共面侧铜、粗糙度、频散、过孔和连接器。只输出截面估计。方法见[二维场求解](https://hforsten.com/field_solver.html)及 [Ansys 奇模与差分阻抗](https://optics.ansys.com/hc/en-us/articles/360042050934-Coupled-microstrip-transmission-line)。薄铜回归采用 [Steer 教材 5.6 例 1](https://eng.libretexts.org/Bookshelves/Electrical_Engineering/Electronics/Microwave_and_RF_Design_II_-_Transmission_Lines_%28Steer%29/05%3A_Coupled_Lines_and_Applications/5.06%3A_Formulas_for_Impedance_of_Coupled_Microstrip_Lines)。

## 高速回流

读 `uncovered_mm` 时也要看 `uncovered_band_mm2`。前者为零时仍可能有线边缺口。`band_gaps` 按未覆盖面积从大到小列出各连通区域，`edge_only` 表示该区域没有可计长度的中心线缺口。`bounds_mm` 给出 xmin、ymin、xmax、ymax，`sample_mm` 给出区域内的定位点，`alternate_mm2` 是备选层覆盖这块缺口的面积。只列面积大于 10⁻⁸ mm² 的区域，合计字段保留全部面积。缺线宽时列表为 null，有线宽且未发现超出数值容差的缺口时为 []。

[return_path.py](../scripts/return_path.py) · [跨层与参考铜开槽示例](../assets/return.json) · [中心连续但两侧缺铜](../assets/return-edge.json)

用 `python scripts/return_path.py assets/return-edge.json` 检查第二个合成样例。两处矩形避空刚好压在线边，单处缺口面积为 0.12 × (0.11 / 2 − 0.03) = 0.003 mm²。预期 `uncovered_mm=0`，`uncovered_band_mm2` 约为 0.006，两个区域均为 `edge_only=true`，结论仍为 `review`。这组简化图形只用来验证算法。

- 用 `layer_order` 提供从上到下的铜层。`references` 将信号层 ID 映射到要检查的参考层 ID，`alternate` 可指定另一层单独比较。按物理层序和网络确定映射，内层线的两侧参考可分别检查。
- `planes` 按层提供 `net` 和实际填充的 `polygons`，也可用 `wkb_mm` 指向单位为毫米、已对齐的 WKB 面文件。保留避空和洞。只提供已核实连回目标网的区域时才标 `connected:true`。只有铺铜边框时不能声称实际覆盖。
- 逐网逐层报告去重后的中心线总长、缺口总长、最长连续缺口、端点和线宽投影面积。备选层的覆盖单列。长度不跨分支或换层合并。完整线宽投影使用圆端线段。不同参考网之间的回流须另查去耦与电源阻抗。
- 仅当孔心与两层同网线重合、且孔的实际可接入层清单同时覆盖这两层时推断换层。缺孔跨、未触达或同轴多段盲孔不能当作一枚通孔。复杂分支显式提供完整的 `transitions`，每项用 `net,at,from,to`。检查每个换层位置，不能只核对全网层号集合。显式声明须先验证孔、通孔脚或铜形，字段 `signal_basis` 区分声明与孔层推断。线中偏心接入、盘内接触和无出线的孔需另核实。列表之外的层间接触没有自动证明。在已知孔跨层范围内查同网地孔焊环是否在两个参考面上都接触实铜，并报告最近孔心距。项目要求可给 `max_stitch_distance`。结果只证明给定投影与局部接触，不能证明高频回流电流大小或 EMI 达标。参考 [TI 高速布局](https://www.ti.com/lit/an/slla414a/slla414a.pdf)。

- 批量分析同一块板时，把相关信号网放在一次调用的 `nets` 中。工具只在本次计算内复用同一焊环与同层参考铜的相交结果。重铺、移孔或换板后重新导出，重新调用。供换层判断的填充铜应能独立证明接地，避免把待查过孔自身的孤立孔环当作参考铜。
- 多分支信号孔要核对各层实际接入的线段。需要逐对检查时，显式列出同一孔上不同接入层的组合。组合数与独立钻孔数分开记录。

## 折角与尖峰

[trace_corners.py](../scripts/trace_corners.py) · [反例](../assets/corners.json)

按网和层合并中心线，在交点处分支。仅在双臂接点量内角。分支、落铜内的接点、接入层未知的过孔和重叠中心线分别见 `junctions`、`on_terminal`、`possible_terminal`、`overlap`。未提供焊盘和过孔时按裸露线段初筛。`preferred_deg` 默认 120°，`jog_span_mm` 默认 0.6 mm，`snap_mm` 默认 0.000001 mm，均为筛查参数。`acute` 为锐角，`near_right` 覆盖直角至 100°，其余低于偏好的角另列。短距离内偏离再返回原方向且共线的走线记作 `spike`，连续短程平移记作 `short_step`。检查是否有避障、差分补偿或时序用途后再决定修改。

## 方案比较

[compare_routes.py](../scripts/compare_routes.py) · [三个候选](../assets/routes.json)

- 顶层给相同 `nets`、单位和 `candidates`。每版含唯一 `name`、`revision`、本版几何或 `source`、`vias` 和该版 `checks`。回执字段为 `revision,drc,failed_items,violations,ratlines,connected`。应用从真实工具回读填入。只有同版本、原生 DRC 完整通过（`passed`）、未执行项和违规及飞线均为 0、连通已确认的方案参加排序。已知历史违规需另作差异审查，仍可查看各版指标。
- 另查同网实铜连通和端点一致性。优先用实际焊盘编号，缺焊盘的单层路径退回比较端点坐标。此模型仅含给定走线、过孔和焊盘，经过铺铜的连通须另证。`pairs` 可指定无分支的差分对。长度只计平面中心线。比较回流时在顶层给 `references`，每个候选独立提供对应 `planes`。
- `limits` 是各指标的可选上限，`objectives` 是需最小化的指标名数组，默认比较所有已算指标。可选 `length_mm`、`vias`、`acute`、`near_right`、`below_preference`、`spikes`、`short_steps`、`overlap_mm`。提供线对时有 `max_planar_skew_mm`，提供参考铜时有 `uncovered_mm`、`longest_gap_mm`、`uncovered_band_mm2` 和 `return_alerts`。看每版 `metrics`、`failed`、`missing` 及 `eligible`。仅一个方案合格时不强行比较。至少两个方案合格时，`pareto` 保留没有其他合格方案在所有目标上均不差且至少一项更好的方案。有取舍时按项目优先级解释。审查局部指标后仍须看邻网、全板约束和实际保存版本。

## 散热孔分布

[via_distribution.py](../scripts/via_distribution.py) · [孔阵示例](../assets/vias.json) · [孔组筛选与指标解释](layout-patterns.md#可复算的分布检查)。孔组须按用途和实际坐标筛选。
