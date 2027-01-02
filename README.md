# EasyEDA PCB Layout

面向嘉立创 EDA 专业版的 PCB 布局、布线与审查 Skill。可以在有 EDA Agent 或 Run API Gateway 的客户端里检查工程，也可以只用本地数据离线分析。建议搭配嘉立创eda agent这个插件使用。有什么问题和做的不好的地方欢迎大家提pr。

## 案例 · 四层 SATA SSD

**已打样，照片为未装配裸板。** 从成品对照布局图，查看 J1 的两组触点、主控 U1 的中央接地焊盘和两颗 NAND 的扇出。

| 元件面实拍 | 背面实拍 |
|:---:|:---:|
| [![SATA SSD 裸板元件面，顶部为接口，下方为两组 NAND 焊盘](assets/sata-ssd/prototype-front.jpg)](assets/sata-ssd/prototype-front.jpg) | [![SATA SSD 裸板背面，可见过孔和底层走线](assets/sata-ssd/prototype-back.jpg)](assets/sata-ssd/prototype-back.jpg) |

[布局与 418 个过孔的扩孔复核](references/sata-ssd.md) · [四层 3313 叠层](references/sata-ssd.md#叠层顺序) · [电源纹波、差分阻抗与 NAND 延时估算](references/sata-ssd-simulation.md)

## 案例 · 六层 RK3568-A1

**4 GB LPDDR4X 开发板，已完成设计复核，尚未实板验证。** 下图根据嘉立创 EDA 的铜层、阻焊、丝印和钻孔数据绘制。PCB 重新打开后复查为 0 飞线、0 项 PCB DRC。原理图另有 15 组供应商属性匹配警告。

| 正面预览 | 背面预览 |
|:---:|:---:|
| [![RK3568-A1 正面，主控居中，内存在右侧](assets/rk3568-a1/front.png)](assets/rk3568-a1/front.png) | [![RK3568-A1 翻板后的背面，展示去耦电容与底层布线](assets/rk3568-a1/back.png)](assets/rk3568-a1/back.png) |

[实作方法与排错步骤](references/rk3568-workflow.md) · [布局、供电与回流路径](references/rk3568-a1.md) · [开机与复位波形、353 组工况及供电估算](references/rk3568-a1-simulation.md)

## 开始使用

支持 Agent Skills 的客户端可将本仓库克隆到技能目录下，保留文件夹名 `easyeda-pcb-layout`。入口是 [SKILL.md](SKILL.md)。要操作已打开的 PCB，客户端还需要能调用本机的 EDA 后端。接入方式见 [EDA Agent 与网关](references/gateway.md) 和 [DeepSeek、GLM 等客户端](references/portable.md)。

可以先用这条指令做只读审查。

> 使用 easyeda-pcb-layout，检查当前 PCB 上的一组差分线。从两端焊盘沿实际走线核对换层、参考铜和回流，分开报告已验证的位置和缺少的证据。不要修改或保存工程。

## 先跑一个离线示例

示例使用合成数据，不需要连接嘉立创 EDA。进入仓库根目录，用 Python 3.10 或更新版本安装依赖并运行。Windows PowerShell 命令如下。

```powershell
python -m venv ../.venv-pcb-tools
$python = '..\.venv-pcb-tools\Scripts\python.exe'
& $python -m pip install -r scripts/requirements.txt
& $python scripts/return_path.py assets/return.json
& $python tests/test_tools.py
& $python tests/test_board_preflight.py
```

Linux 和 macOS 可用以下命令。

```sh
python3 -m venv ../.venv-pcb-tools
../.venv-pcb-tools/bin/python -m pip install -r scripts/requirements.txt
../.venv-pcb-tools/bin/python scripts/return_path.py assets/return.json
../.venv-pcb-tools/bin/python tests/test_tools.py
../.venv-pcb-tools/bin/python tests/test_board_preflight.py
```

示例中的 CLK 走线在第一参考层上跨过 2 mm 的开槽。查看输出中的 `longest_gap_mm`、`alternate_mm` 和 `transitions`，分别核对缺口长度、另一参考层覆盖以及换层接地孔。

只检查原理图转板与物理叠层时，可以直接用 Python 标准库运行合成案例。

```sh
python scripts/board_preflight.py assets/board-preflight.json
```

样例有 5 个逻辑引脚和 6 个实体焊盘。J1 的两个外壳脚共用 SH 编号。工具同时返回物理铜层顺序和层中心高度。自己的板如何取数，见[预检输入说明](references/pcb-tools.md#转板与物理叠层)。

## 八个计算工具

| 工具 | 检查内容 | 试用数据 |
|---|---|---|
| [转板预检](scripts/board_preflight.py) | 网表、共号焊盘、启用铜层与物理叠层 | [六层示例](assets/board-preflight.json) |
| [器件碰撞](scripts/component_collision.py) | 本体、焊盘、板边、开槽和禁区 | [摆位](assets/placement.json) |
| [布局评分](scripts/layout_score.py) | 按项目目标比较引脚距离、间距和对齐 | [目标](assets/placement.json) |
| [差分阻抗](scripts/diff_impedance.py) | 微带线和带状线截面的二维准静态估算 | [截面](assets/impedance.json) |
| [高速回流](scripts/return_path.py) | 参考铜缺口、线宽覆盖和换层回流 | [铜面](assets/return.json) · [线边缺口](assets/return-edge.json) |
| [折角与尖峰](scripts/trace_corners.py) | 锐角、短台阶、尖峰和重叠 | [走线](assets/corners.json) |
| [方案比较](scripts/compare_routes.py) | 先核验端点和检查回执，再比较可行方案 | [候选](assets/routes.json) |
| [散热孔分布](scripts/via_distribution.py) | 偏心、孔间距和覆盖稀疏区 | [孔阵](assets/vias.json) |

输入格式、适用范围和结果解释见[工具手册](references/pcb-tools.md)。离线脚本只读取输入文件。将自己的数据用于分析时，请核对单位、版本、坐标轴和实际铺铜。几何筛查与阻抗估算还需结合原生 DRC、器件资料、板厂叠层和实测结果验收。

## 设计参考

- [摆位、电源与散热](references/layout-patterns.md)
- [高速接口、密集扇出与参考板案例](references/high-speed.md)
- [离线版图核查与证据范围](references/offline-layout-review.md)
