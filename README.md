# EasyEDA PCB Layout

面向嘉立创 EDA 专业版的 PCB 布局、布线与审查 Skill。可以在有 EDA Agent 或 Run API Gateway 的客户端里检查工程，也可以只用本地数据离线分析。

## 案例 · 四层 SATA SSD

**飞线为 0，为什么主控下方仍有 3 块地铜未接通？** 这块 62 × 52 mm 的原型板经历了两轮复核。第一轮用两个地孔接回三块铜，第二轮清理了只接一端的支线，并将 F3DQS 连续缺少相邻地铜参考的最长线段从 10.93 mm 缩短到 5.42 mm。

[查看孔位选择、布线优化前后对比和待测项目](references/sata-ssd.md)

[![四层 SATA SSD 优化后的整板图，顶部为 SATA 接口，右侧为主控，下方为两颗 NAND](assets/sata-ssd/board.png)](references/sata-ssd.md)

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
```

Linux 和 macOS 可用以下命令。

```sh
python3 -m venv ../.venv-pcb-tools
../.venv-pcb-tools/bin/python -m pip install -r scripts/requirements.txt
../.venv-pcb-tools/bin/python scripts/return_path.py assets/return.json
../.venv-pcb-tools/bin/python tests/test_tools.py
```

示例中的 CLK 走线在第一参考层上跨过 2 mm 的开槽。查看输出中的 `longest_gap_mm`、`alternate_mm` 和 `transitions`，分别核对缺口长度、另一参考层覆盖以及换层接地孔。

## 七个计算工具

| 工具 | 检查内容 | 试用数据 |
|---|---|---|
| [器件碰撞](scripts/component_collision.py) | 本体、焊盘、板边、开槽和禁区 | [摆位](assets/placement.json) |
| [布局评分](scripts/layout_score.py) | 按项目目标比较引脚距离、间距和对齐 | [目标](assets/placement.json) |
| [差分阻抗](scripts/diff_impedance.py) | 微带线和带状线截面的二维准静态估算 | [截面](assets/impedance.json) |
| [高速回流](scripts/return_path.py) | 参考铜缺口、线宽覆盖和换层回流 | [铜面](assets/return.json) |
| [折角与尖峰](scripts/trace_corners.py) | 锐角、短台阶、尖峰和重叠 | [走线](assets/corners.json) |
| [方案比较](scripts/compare_routes.py) | 先核验端点和检查回执，再比较可行方案 | [候选](assets/routes.json) |
| [散热孔分布](scripts/via_distribution.py) | 偏心、孔间距和覆盖稀疏区 | [孔阵](assets/vias.json) |

输入格式、适用范围和结果解释见[工具手册](references/pcb-tools.md)。离线脚本只读取输入文件。将自己的数据用于分析时，请核对单位、版本、坐标轴和实际铺铜。几何筛查与阻抗估算还需结合原生 DRC、器件资料、板厂叠层和实测结果验收。

## 设计参考

- [摆位、电源与散热](references/layout-patterns.md)
- [高速接口、密集扇出与参考板案例](references/high-speed.md)
- [离线版图核查与证据范围](references/offline-layout-review.md)
