# 后端选择与 PCB 回读

只用用户指定且实际可用的后端。下文网关的地址、窗口字段和请求体仅适用于 Run API Gateway。身份核对、单位校准、超时恢复和验收原则适用于两种后端。

## EDA Agent

- 在嘉立创 EDA 所在机通过已配置的客户端或 CLI 获取状态。CLI 可先读 `easyeda --help`、`easyeda health --help` 与 `easyeda pcb --help`，按本机支持的参数和端口查实际连接。只查指定后端。不要把示例端口、UUID 或旧窗口写成默认值。
- 用健康检查返回的窗口和上下文核对工程与 PCB。按本机帮助用 `--project` 或 `--window` 选择目标，写操作再用 `--doc` 锁定 PCB。读操作也要核实前台文档。写入与保存前再次核对当前工程、文档和受影响对象。命令执行后检查退出状态、返回内容及其中的目标身份。桥接在线本身不能证明目标板正确。
- 用所装版本提供的读取、写入、检查和导出功能。区分 CLI 几何辅助检查与编辑器原生 DRC。下文的 `pcb_*` 名称属于编辑器扩展 API，仅在后端提供相应能力时使用。网关请求不能直接发给 Agent。缺少接口时按现有快照或制造文件完成可核部分。
- [写入超时与回滚](#写入超时与回滚)和[铺铜、飞线、DRC 和保存](#铺铜飞线drc-和保存)给出复验口径。协作编辑后用新基线重新计算差异。

本机 CLI 支持以下命令时，可按任务选用。接入其他客户端时用 `easyeda actions` 查离线操作目录，再确认在线能力和操作范围。工具名称、参数和单位按已安装版本的帮助核对。

| 命令 | 证据与边界 |
|---|---|
| `easyeda pcb dump --include-copper` | 抓实际线、弧、过孔及铜区。核对快照中的坐标约定、`partial`、`unsupported` 与各类别的可用状态。缺项不能当作空板。本机版本使用 mil、Y 向上。 |
| `easyeda pcb net-path` | 核查线段、弧和过孔组成的路径。通过铺铜的连接另查铜区。 |
| `easyeda pcb check` | 几何和可制造性辅助筛查，查具体问题再回到真实铜形。 |
| `easyeda pcb drc --json` | 在目标 PCB 处于前台时跑原生检查，同时查退出状态、`passed` 和 `nativeResult`。无结论或超时保留原始结果，核对前台和计算状态，避免循环重试。 |

### 从原理图生成 PCB

以下是嘉立创专业版 4.1.148 和 EasyEDA Agent 1.21 的实作经验。先查当前客户端支持的命令、当前文件所属的板及读写范围。只读任务跳过切换、转板、修改、重铺和保存。

1. 在对应图页和 PCB 分别取得网表。本次扩展 API 的 `sch_Netlist.getNetlist('JLCEDA')` 和 `pcb_Net.getNetlist('JLCEDA')` 返回 JSON 文本，可在本地按原样保存。先用独立引脚表验证多部件分组，避免把显示后缀写进基础位号。
2. 有转板授权时，先核对板与原理图的关联及目标 PCB 现状。用本机支持的“从原理图导入变更”流程。已布线的板先看差异，保留用户修改。回执不完整时，先查目标端的实际器件、引脚、焊盘和网络，不因 `verified=false` 或超时再次全量导入。
3. 对照原生网表和实体焊盘。若当前版本提供下列接口，可在核对过目标的 PCB 上读取编号焊盘。接入层负责校验工程及文档、等待加载完成和检查结果完整性。示例只读，不包含写入动作。

```js
const parts = eda.pcb_PrimitiveComponent
const pads = []
for (const part of await parts.getAll()) {
  const ref = part.getState_Designator()
  const list = await parts.getAllPinsByPrimitiveId(part.getState_PrimitiveId())
  if (!list) throw Error('未取得焊盘 ' + ref)
  for (const p of list) {
    const pin = p.getState_PadNumber()
    if (pin === '') continue
    if (pin == null) throw Error('焊盘编号字段缺失 ' + ref)
    pads.push({
      ref, pin: String(pin),
      id: p.getState_PrimitiveId(),
      net: p.getState_Net() ?? null
    })
  }
}
return pads
```

4. 分开查启用铜层、`pcb_Layer.getStackup()` 的物理表和正在生效的间距规则。读不到物理表时保留未知。若已授权改叠层，写入未生效时可在当前 PCB 的图层管理器里查看物理堆叠、重新选择已确认的预设，再独立回读。不要更改全局默认。保存重开后核对叠层、规则和几何，重算换层长度及受影响的差分与回流。

上述数据可在本地交给[转板与物理叠层检查](pcb-tools.md#转板与物理叠层)。若 API 对空网和读取失败返回相同值，先用另一种证据区分。无法区分时保留缺失项。

## Run API Gateway

### 绑定窗口和文档

1. 在运行嘉立创 EDA 的机器上按官方 `easyeda-api` 的安装和版本说明复用本机 Bridge，在 `49620–49629` 的 `/health` 响应里核对 `service: "easyeda-bridge"` 与 `edaConnected: true`。`GET /eda-windows` 提供已连接的窗口 ID。为每次 `POST /execute` 显式传 `windowId` 和 `code`。在同一个调用内，以 PCB UUID 和 `parentProjectUuid` 检查当前焦点文档，通过后才修改或保存。
2. 下面是只读探针。把端口和窗口 ID 换成实际值。检查外层 `success` 和 `windowId`，再检查 `result`。返回 `null` 时先选择目标 PCB 标签页，确认加载后再读。连接恢复、切页和新批次均重新检查目标。 [官方 `easyeda-api`](https://github.com/easyeda/easyeda-api-skill) · [Bridge 请求实现](https://github.com/easyeda/easyeda-api-skill/blob/main/scripts/bridge-server.mjs)

```bash
curl -fsS 'http://127.0.0.1:49620/execute' \
  -H 'Content-Type: application/json' --data-binary @- <<'JSON'
{"windowId":"WINDOW_ID","code":"const pcb = await eda.dmt_Pcb.getCurrentPcbInfo(); return pcb ? {uuid: pcb.uuid, name: pcb.name, projectUuid: pcb.parentProjectUuid} : null;"}
JSON
```

3. 记录编辑器版本与可用 API。官方 `easyeda-pro` CLI、社区 MCP 和其他 Bridge 各有自己的文档与协议。这份参考使用上面的 Run API Gateway 协议。调用 `await` 获取结果，把图元对象转成 ID、实际坐标和少量所需字段后 `return`。用官方 skill 的 `references/` 按本机版本核对签名。 [PCB 文档身份](https://prodocs.easyeda.com/en/api/reference/pro-api.dmt_pcb.getcurrentpcbinfo.html) · [官方 API 参考](https://prodocs.easyeda.com/en/api/reference/)

### 读什么和怎么写

| 工作 | API 或数据来源 |
|---|---|
| 实际层和规则 | 通过 `pcb_Layer.getAllLayers()` 确认已启用的层，`pcb_Layer.getStackup()` 按版本读取层叠。分别核对启用铜层数和物理叠层中的层序、铜厚与介质。支持时读取 `pcb_Drc.getNetRules()`、`getNetByNetRules()`、`getAllDifferentialPairs()` 和 `getAllEqualLengthNetGroups()`，用编辑器规则面板补足覆盖。 |
| 器件、焊盘和网 | `pcb_PrimitiveComponent.getAll()` 与 `getAllPinsByPrimitiveId(id)`，辅助 `pcb_Net.getNetlist()`。抽查实物包络、实际焊盘编号、正反面和原点。组件中心与实际焊盘端点分别记录。 |
| 已有铜 | `pcb_Net.getAllPrimitivesByNet(net)` 或对应 `pcb_PrimitiveLine`、`pcb_PrimitiveVia` 等读取接口。核对线、弧、过孔、同网铜区及各分支在真实层上的接触。 |
| 移件与写线 | `pcb_PrimitiveComponent.modify(id, {x, y, rotation})` 后重读焊盘。`pcb_PrimitiveLine.create(net, layer, startX, startY, endX, endY, lineWidth)` 写一段原生同网走线。`pcb_PrimitiveVia.create` 的孔径在外径前，类型与跨层按真实层叠核对。 |
| 看图和导出 | 支持时用 `dmt_EditorControl.getCurrentRenderedAreaImage(tabId)` 从正确视口取 `Blob`，再在 EDA 内按支持的方式序列化或导出。也可取已保存版本的实际铜层图。制造导出按版本用 `pcb_ManufactureData.getGerberFile()` 或编辑器，确保文件字节确实落地并可打开。 |

PCB API 数据坐标通常以 1 mil 为单位，1 mm 约为 39.37 mil。实际调用前查方法签名，用两个已知焊盘、板框尺寸或坐标转换 API 验证单位、原点和轴向。对旋转、底面镜像和孔径做回读抽查。 [官方技能的单位说明](https://github.com/easyeda/easyeda-api-skill/blob/main/SKILL.md) · [画布与数据原点](https://prodocs.easyeda.com/en/api/reference/pro-api.pcb_document.getcanvasorigin.html)

### 指定路径布线

Run API Gateway 在编辑器中执行扩展 API。根据实际焊盘、禁布区和参考层确定转折点，以 `pcb_PrimitiveLine.create()` 指定每段的网络、层、端点和线宽，以 `pcb_PrimitiveVia.create()` 指定信号换层孔、GND 孔的网络、位置和孔径。编辑器写入原生图元，路径可逐段控制。 [Run API Gateway](https://github.com/easyeda/eext-run-api-gateway) · [走线 API](https://prodocs.lceda.cn/cn/api/reference/pro-api.pcb_primitiveline.create.html) · [过孔 API](https://prodocs.lceda.cn/cn/api/reference/pro-api.pcb_primitivevia.create.html)

逐段写入时，由路径规划落实避障、差分宽距、等长和参考层要求，写入后按真实铜形和 DRC 复验。编辑器另有鼠标操作的交互式差分对布线。 [嘉立创差分对布线](https://prodocs.lceda.cn/cn/pcb/route-differential-pair-routing/)

换层后若同一点出现零长度飞线，读取飞线两端的图元、过孔实际中心与跨层范围。确认走线同网、端点落在焊环内且所用铜层接入孔筒后，可用 `pcb_PrimitiveLine.modify()` 将本批相接的线端重新写到过孔回读中心。分支落在同一过孔时逐层核对并保留各支路。重新读取受影响网的飞线和 DRC，确认同位置的断连消失，并复查正常长度的飞线。若孔径、跨层或铜形本身不吻合，先纠正实际几何。 [线段修改 API](https://prodocs.easyeda.com/en/api/reference/pro-api.pcb_primitiveline.modify.html)

在嘉立创 EDA 4.1.105 的四层 SATA SSD 工程中，六处新加的 NAND 信号换层孔已回读为通孔，两侧线端和孔心坐标重合，编辑器仍报告六条零长度飞线和十二项走线断连。按孔心重写相接线端后，相应飞线和走线断连均消失。另复验了一处同时接入 Top、L3、Bottom 的换层分支。

## 写入超时与回滚

写入前记录受影响的图元、铜形和端点。分批串行写入，可用客户端支持的命令组管理编辑历史。回读几何、接点和远端分支，把返回的图元 ID 作为定位线索。请求超时后先核实窗口、工程和 PCB UUID，再读取局部实铜，确认上次写入进度。

编辑器可能把同网、同层、同宽的相邻共线段合并，图元 ID 与端点顺序也可能变化。恢复直段时，按层、网名、线宽、无向端点和区间占用核对。一条覆盖计划全长的等价直段，或两条仅在接点相连且共同覆盖全长的计划段，都表示该处已完成。只补实际缺失的段。发现重叠、额外分支或几何不符时，先定位差异。命令组回滚只作用于本次明确拥有的组，回滚后再读实铜几何。 [文档操作和命令组](https://prodocs.easyeda.com/en/api/reference/pro-api.pcb_document.html)

## 铺铜、飞线、DRC 和保存

- **重铺铜。** 当前版本支持时优先用 `pcb_PrimitivePour.rebuildCopperRegionsByLayer(layer)` 处理受影响的层，含对应内电层。全板重铺可用 `rebuildAllCopperRegions()`。`rebuildCopperRegions(ids)` 只处理所关联的覆铜边框范围。按安装版本核对各方法范围；接口缺失时用编辑器铺铜管理器。核对真实重铺铜形、回流和接地覆盖；只读审查使用已有实铜资料。 [铺铜 API](https://prodocs.easyeda.com/en/api/reference/pro-api.pcb_primitivepour.html)
- **飞线。** v4.1.93 起可用 `pcb_Document.getRatlines({net, limit, cursor})`。`net` 可省略以检查全板，上一页的 `nextCursor` 作为下一次请求的 `cursor`，读完所有 `items`，直到 `hasMore` 为 `false`。按现版本确认飞线已经复算，核对受影响网和新增飞线；视图里隐藏飞线时，以实际检查结果为准。旧版用设计管理器的网络检查和未布线结果。 [飞线读取](https://prodocs.easyeda.com/en/api/reference/pro-api.pcb_document.getratlines.html) · [嘉立创 DRC 与网络检查](https://prodocs.lceda.cn/cn/pcb/design-check-drc/)
- **DRC。** 支持的 v4.1.93 起用 `pcb_Drc.checkDetailed()`，读取 `state`、`failedItems`、`totalCount` 和 `violations`，明确本轮检查范围。全板复验遇到桥接限时时，可将 DRC 和飞线分页拆成独立请求。前后比对规则、图元、层和位置，排除 `globalIndex` 一类结果序号。`INCOMPLETE_RESULT` 或规则执行失败时记录检查不完整。用 `pcb_Drc.check(true, false, true)` 时返回分组树，按叶子违规明细计数，顶层长度仅代表分组数。若只拿到布尔值或版本不支持明细，用编辑器的 **设计 → 检查 DRC** 获取范围和定位。 [DRC 返回结构](https://github.com/easyeda/easyeda-api-skill/blob/main/references/classes/PCB_Drc.md)
- **保存。** 检查受影响连接、DRC、保护对象和铺铜后，在目标 PCB 上调用 `pcb_Document.save()` 并检查返回值。用保存源、可确认的保存版本或安全重开的工程，核对改后特有的几何或状态。等几何试跑只能证明前后铜形一致，图元 ID 可能在重开后变化。导出应来自同一版本。 [保存接口](https://prodocs.easyeda.com/en/api/reference/pro-api.pcb_document.save.html)

EDA Agent 在嘉立创专业版 4.1.117 的一组 SATA SSD 回读中，保存重开后 F3D1 少了一条 0.1 mil 短段，归并后的同网铜形相同。同期 F0D2 的一处折线实际偏移且缩短约 0.14 mm。重开后按网、层、线宽归并铜形，再跟踪变更处相连的焊盘和过孔，按新几何复验长度、间距及参考铜。用全板飞线条数跟踪未接分组，并记录 DRC 未连接项的对象及数量。本例 10 条飞线对应 15 项 SMD 焊盘未连接和 5 项过孔未连接。

重连或多人先后修改时，先取当前板的铜线、孔、铺铜规则和完整飞线，按实际端点定位仍可应用的局部修改。同一 PCB UUID 也可能出现在“另存为”的工程中，写入前同时校验工程 UUID。若已有铺铜贴到刚改动的线，按当前规则重铺再查同一对象。原生 DRC 的 `failedItems` 可为 0 且 `totalCount` 仍有违规，应一起读取状态与明细。

对 EDA Agent 的 `dangling-end` 查末端实铜。四层 SSD 的去耦地网用短走线接回底层 GND 铜区后，辅助检查仍标出落进铺铜的线端。可用同版 Gerber 的铜形交叠和原生 GND 飞线验证该接点。若辅助扫描标出信号孔内的同网铜线重叠，定位重复线段，确认孔外铜形和每个负载的路径后再移除残段。

## 在副本上试跑局部改线

用 `dmt_Pcb.copyPcb(sourceUuid)` 取得独立 PCB UUID，按需要用 `modifyPcbName()` 命名，再按 UUID 打开。复制复杂工程时，桥接曾断线重连并发出新窗口 ID。遇到窗口失效，重新读 `/eda-windows`，再用副本和所属工程的 UUID 确认焦点后续做。副本可能保留源板的线段 ID，写前在同一调用内校验工程及副本 UUID，并核实将要修改的线段端点。保存后用副本的 `tabId` 关闭，确认焦点已切离，再按副本 UUID 重开并复验。 [复制 PCB](https://prodocs.easyeda.com/en/api/reference/pro-api.dmt_pcb.copypcb.html) · [文档开关 API](https://github.com/easyeda/easyeda-api-skill/blob/main/references/classes/DMT_EditorControl.md)

2026-11-23 在四层 Type-C 转 M.2 SATA 板副本上，成对调整 `SSRX1P/N` 的八段顶层铜线。以邻网信号孔的避空圆弧校准 L2 实铜坐标后，按不超过 0.5 mil 的步长抽查改动区线中心与两侧边缘的投影。落在 GND 铜外的点由 92/2424 变为 0/2466，两根铜线各由约 7.471 mm 变为 7.556 mm。副本重开后回读几何、端点、实铜和飞线。全板飞线为零，既有的 24 项 DRC 明细按规则、图元、层和位置对照一致。

### 十层泰山派 HDMI 写入恢复

2026-11-23 在立创·泰山派 3M V1.4 的十层副本 `PCB-SkillTrial-10L` 上，对 `HDMI_TX_D0N/P` 的 L3 S03 直段各做一次等几何分段试验。第一步缩短直段落板后，主动让调用端在收到回执前超时。首次按旧 ID 续写时遇到编辑器自动合并。回滚后实铜几何与基线一致，N 线的图元 ID 和端点顺序已变。第二次试验按实铜几何恢复，只补了 P 线的缺段，编辑器将其合回一条直段。重复执行恢复，写入数为 0。

副本保存重开后，24,119 条铜线、2,065 个过孔、76 段弧及 947 个器件的快照与基线一致，两条直段回到改前 ID。HDMI 端点、四个换层孔与局部参考铜回读一致。全板飞线为 0，4 项既有底层走线与过孔间距 DRC 的明细一致。源板铜线、弧、过孔、器件和差分对快照也一致。 [高速板回读记录](high-speed.md)
