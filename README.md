# A股九段报告 · ashare-nine-report

[![Tests](https://github.com/yl200409/ashare-nine-report/actions/workflows/tests.yml/badge.svg)](https://github.com/yl200409/ashare-nine-report/actions/workflows/tests.yml)

一个面向 A 股多周期研究的开源报告工具：用本地 CSV 做数据校验，计算 DKTD 四线、
MACD、九转、完整分段钝化和锁死度，按固定九段模板输出 Markdown 研究报告。

> 本项目只做研究、复盘和报告生成，不连接券商、不自动下单、不修改持仓记录。所有输出都不构成投资建议。

## 为什么做这个项目

很多 A 股分析工具要么只给一个“买卖点”，要么把数据、指标、仓位和结论混在一起，无法复核。这个项目反过来做：

- 先校验数据，缺数据就写“未完成核验”，不估算、不补造。
- 每个指标都给出计算口径，报告里的数字可以追溯到 CSV。
- 报告固定九段，方便横向比较、复盘和纠错。
- 核心只依赖 Python 标准库，离线可用。

## 当前版本能做什么

| 能力 | 状态 |
|---|---|
| 通达信/通用日线 CSV 读取与质量校验 | 已实现 |
| 复权、成交量单位、重复日期、停牌候选披露 | 已实现 |
| DKTD 四线 EMA(H/L, 25/90) | 已实现 |
| MACD(12,26,9)、九转、ATR、均线、量能 | 已实现 |
| 日线四区、趋势基准、结构/风控上限 | 已实现 |
| 简化版日线结构状态机（兼容旧接口） | 已实现 |
| 完整金叉/死叉分段、CH/CL、DIF 峰谷、四条件钝化、锁死度 | 已实现 |
| 固定九段 Markdown 报告 | 已实现 |
| 60/90/120 分钟结构 | 已实现；提供 30 分钟 CSV 自动合成，也支持官方分钟 CSV |
| 大盘四线约束并入个股最终仓位 | 已实现；未提供指数时仍明确披露未核验 |
| 东财五日资金流 | 提供可选 CLI；九段报告未自动合并时写“未完成核验” |
| ROE/行业排名/基本面排雷 | 预留接口，当前报告写“未完成核验” |
| 回测（手续费、印花税、滑点、T+1、涨跌停） | 已实现 |

> `structure.py` 的 20 根回看状态机保留用于旧接口兼容；九段报告已经改用
> `divergence.py` 的完整“金叉/死叉分段 + CH/CL + DIF 峰谷 + 四条件 + 锁死度”引擎。
> 两个模块不会互相替代，报告会按周期独立判定，不跨周期比较 DIF 绝对值。

## 快速开始

要求：Python 3.10+。核心功能只用标准库。

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e .
# 可选：需要试用东财资金流命令时安装
# python -m pip install -e ".[fund-flow]"
```

安装后可直接运行 `ashare-nine-report --help`；也可以继续使用下面的 `python -m ashare_analyzer.cli` 形式。

校验示例数据：

```powershell
python -m ashare_analyzer.cli validate `
  --csv data\samples\demo_tdx.csv `
  --volume-unit hand --adjust qfq
```

生成九段报告：

```powershell
python -m ashare_analyzer.cli nine-report `
  --csv examples\demo_tdx.csv `
  --code 600000 --name 示例股份 `
  --volume-unit hand --adjust qfq `
  --market-csv data\tdx_export\sh000001.csv `
  --minute-csv data\tdx_export\600000_30m.csv `
  --output examples\demo_report.md
```

打开 `examples/demo_report.md` 查看输出。

上面的大盘和分钟路径请替换成你自己的导出文件；不提供时，对应段落会明确写
“未完成核验”，不会用估算值补齐。

分钟周期也可以分别传入官方文件；显式文件优先于 30 分钟合成：

```powershell
python -m ashare_analyzer.cli nine-report `
  --csv data\tdx_export\600000.csv `
  --code 600000 --name 示例股份 `
  --volume-unit hand --adjust qfq `
  --60m-csv data\tdx_export\600000_60m.csv `
  --90m-csv data\tdx_export\600000_90m.csv `
  --120m-csv data\tdx_export\600000_120m.csv
```

30 分钟 CSV 必须带时间列，标准时间戳为
`10:00/10:30/11:00/11:30/13:30/14:00/14:30/15:00`。系统按固定交易时段切分，
不会用“每 3 根跨午休连切”的错误方式合成 90 分钟。

> `examples/demo_tdx.csv` 与 `examples/demo_report.md` 均为合成演示数据，不对应任何真实证券。

生成传统单股报告和 SVG 图：

```powershell
python -m ashare_analyzer.cli analyze `
  --csv examples\demo_tdx.csv `
  --code 600000 --name 示例股份 `
  --volume-unit hand --adjust qfq `
  --output reports\600000_示例股份_分析报告.txt `
  --chart charts\600000_示例股份_日线.svg
```

回测：

```powershell
python -m ashare_analyzer.cli backtest `
  --csv examples\demo_tdx.csv `
  --code 600000 --name 示例股份 `
  --volume-unit hand --adjust qfq `
  --output backtests\600000_示例股份_回测摘要.txt
```

## 九段报告包含什么

1. 一、大盘仓位：上证指数四线与四区；未提供指数 CSV 时明确写“未完成核验”。
2. 二、今日行情：收盘、涨跌幅、最高/最低、成交额、换手率。
3. 二·补 盈利能力指标：ROE、ROA、毛利率、营业净利率、行业排名、样本数。
4. 三、DKTD 通道线：红/绿/粉/蓝四线、当前区域、趋势基准、仓位切换路径。
5. 四、资金面：近 5 日主力净额、净占比、大单/超大单拆分与加减校验。
6. 五、多周期结构：60/90/120 分钟与日线的 DIF/DEA/柱、分段锚点、四条件状态、锁死度。
7. 六、操作建议：已持仓/未持仓两栏，带触发条件、止损和失效条件。
8. 七、三情景推演：上涨/震荡/下跌，带数字。
9. 八、关键价位：涨停/跌停参考、前高前低、四线位置、止损位。
10. 九、总结：结论 + 完整仓位推导链。

完整骨架见 [templates/nine-section-report.md](templates/nine-section-report.md)。

## 数据格式

CSV 必需列：

```text
日期,开盘,最高,最低,收盘,成交量
```

可选列：`成交额`、`股票代码`、`股票名称`。

通达信默认布局：

```text
日期,开盘,最高,最低,收盘,成交量
```

腾讯无表头布局是 `日期,开盘,收盘,最高,最低,成交量`，必须显式指定 `--layout ochl`，系统不会根据数值猜列顺序。

支持 UTF-8、GB18030、UTF-16 编码，以及逗号、Tab 等分隔符。复权方式必须显式声明为 `qfq`、`hfq` 或 `none`；成交量单位必须声明为 `hand` 或 `share`。CSV 本身不能证明这些口径，未声明时系统会保留 `unknown` 并披露。

详细数据契约见 [docs/data-contract.md](docs/data-contract.md)。

## 项目结构

```text
ashare-nine-report/
  ashare_analyzer/    数据读取、校验、指标、分段钝化、报告、回测、图表
  config/             可执行规则配置
  data/samples/       最小示例 CSV
  docs/               数据契约与方法摘要
  examples/           合成演示 CSV 与九段报告样例
  templates/          固定九段报告模板
  tests/              标准库 unittest
```

## 测试

```powershell
python -m unittest discover -s tests -v
```

测试覆盖数据校验、指标、完整分段钝化、会话切分分钟周期、大盘仓位、报告、
回测和 CLI 契约。回测强制 T+1、涨跌停不可成交、停牌不成交，并做未来函数检查。

## 自动化边界

这个项目刻意把“能自动算的”和“必须人工核验的”分开：

- 能自动算：CSV 质量、EMA/MACD/九转/ATR、日线四区、完整分段钝化、锁死度、
  60/90/120 分钟结构、大盘约束下的仓位上限、报告骨架。
- 必须人工核验：未提供的大盘指数数据、东财资金流、ROE/行业排名、公告与基本面排雷。
- 未提供的数据不会用历史值、估算值或别的字段替代，统一写“未完成核验”。

## 免责声明

本项目是历史数据的规则化研究工具，不构成投资建议、收益承诺或交易指令。数据来自第三方公开接口时，仅限个人研究使用；商业使用请自行取得持牌数据供应商授权。完整声明见 [DISCLAIMER.md](DISCLAIMER.md)。

## 许可证

[MIT](LICENSE)。

## 方法论说明

本项目的趋势、结构、仓位和报告结构参考了公开的 A 股趋势/结构交易体系讨论，但代码是独立实现，不包含任何课程、书籍或付费资料的原文，也不代表任何个人或机构的认可。方法论摘要见 [docs/methodology.md](docs/methodology.md)。

## 路线图

- 接入东财五日资金流并做“大单 + 超大单”加减校验。
- 接入 ROE/ROA/毛利率/营业净利率与行业排名。
- 增加 HTML 单文件报告与图表。
- 增加更多分钟数据源适配与字段级数据质量报告。
