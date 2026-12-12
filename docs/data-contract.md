# 数据契约

本文件定义 `ashare-nine-report` 0.1.0 的输入、校验和缺失数据处理规则。数据契约先于计算逻辑，任何指标或信号都不得使用未经校验的数据。

## 1. 权威输入

CSV 是权威行情输入，网络接口是可选补充。系统不得因为网络不可用而编造行情，也不得把实时快照当作已收盘数据。

个股日线建议至少提供 700 根，指数 `sh000001` 建议至少提供 600 根。少于 90 根有效日线时，系统不输出长线趋势结论；少于 150 根时，长线 EMA 的预热状态必须明确标注。

## 2. 必需列

```text
日期,开盘,最高,最低,收盘,成交量
```

可选列：

```text
成交额,股票代码,股票名称
```

通达信默认布局：

```text
日期,开盘,最高,最低,收盘,成交量,成交额
```

腾讯无表头布局必须显式指定 `--layout ochl`：

```text
日期,开盘,收盘,最高,最低,成交量
```

系统不得根据数值大小猜测 O/C/H/L 顺序。列顺序错误会直接改变通道线、结构锚点和止损位。

## 3. 文件与编码

- 支持 `.csv`、`.txt` 和文本型 `.xls`。
- 支持 UTF-8、UTF-8 BOM、GB18030、UTF-16。
- 支持逗号、Tab、分号、竖线分隔。
- 可跳过通达信标题行、空行和 `#数据来源:通达信` 脚注。
- 二进制 `.xls/.xlsx` 必须先另存为 CSV，系统不得静默解析或伪造数据。

## 4. 校验规则

每一行必须满足：

```text
日期可解析
open > 0, high > 0, low > 0, close > 0
high >= max(open, close, low)
low <= min(open, close, high)
volume >= 0
amount >= 0（若提供）
```

日期必须严格递增，输入顺序必须与文件顺序一致。系统不得静默排序；重复日期属于阻断性错误，不得静默保留任意一行。

零成交量行标记为“停牌候选”，从指标输入中剔除，并在报告中披露。仅凭零成交量不能确认停牌；有交易日历时才能区分节假日、停牌和导出缺口。

相邻有效收盘价变动超过 25% 时发出异常价格警告，必须人工核对复权、除权和数据错误。

交易日历覆盖区间内：

- 日历标记为交易日的缺失日期进入 `missing_trading_days` 和 `suspension_candidates`，只表示“停牌或导出缺口候选”。
- 日历标记为休市的日期进入 `calendar_closed_days`，不得当作行情缺失。
- 只有日历完整覆盖首末行情日期时，`calendar_verified` 才为 `true`。
- 未提供日历时，只能输出周一至周五候选缺口 `missing_weekdays`，不得确认停牌。

## 5. 必须声明的口径

CSV 本身不能证明复权方式和成交量单位，调用方必须声明：

- 复权方式：`qfq`、`hfq` 或 `none`。
- 成交量单位：`手` 或 `股`。
- 数据截止日期和时点。
- 行情来源和导出文件。

未声明复权方式时，报告必须写“复权口径未完成核验”，不得把不同复权口径的价格混用。

命令行对应参数：

```text
--adjust qfq|hfq|none|unknown
--volume-unit auto|hand|share|unknown
--calendar data/calendar/trading_calendar.csv
```

`--volume-unit auto` 只读取表头中的“成交量(手)”或“成交量(股)”；普通“成交量”视为未知并产生 `volume_unit_unknown` 警告。表头单位与显式参数冲突时直接拒绝读取。

## 6. 辅助数据

### 交易日历

```text
data/calendar/trading_calendar.csv
日期,是否交易日,交易所
2026-01-05,1,SSE
2026-01-06,1,SSE
2026-01-07,0,SSE
```

用途：区分节假日、停牌和导出缺口。没有该文件时，只能把工作日缺口列为“候选缺口”，不得直接判定为停牌。

“是否交易日”接受 `1/0`、`true/false`、`是/否` 等明确值。日期重复、值无法识别或缺少必需列时，整份日历拒绝加载。

### 标的清单

```text
data/instruments/instruments.csv
代码,名称,板块,是否ST,上市日期,退市日期
```

用途：涨跌停幅度、ST 风险、上市不足 60 个交易日提示和幸存者偏差披露。

### 时点股票池

```text
data/universe/universe.csv
时点日期,代码,是否纳入
```

用途：历史回测按每个时点实际可交易股票池选股，避免只用今天仍存活的股票造成幸存者偏差。

### 上证指数

```text
data/tdx_export/sh000001.csv
```

用途：计算大盘四区和总仓位上限。缺少指数数据时，个股指标可以计算，但最终仓位必须标记为“不可执行：大盘约束未完成核验”。

## 7. 目录约定

```text
data/tdx_export/   通达信原始导出，只读
data/clean/        去重、排序后的标准 UTF-8 CSV
data/calendar/     交易日历
data/instruments/  标的静态信息
data/universe/     时点股票池
reports/           文本报告
charts/            SVG 图表
backtests/         回测摘要和交易明细
```

原始导出不得被覆盖。清洗结果必须保留来源文件名、复权标注和校验摘要。

## 8. 质量摘要

`validate --json` 输出 UTF-8 JSON，数据契约版本为 `1.0`。至少包含：

```text
data_contract_version, source, encoding, delimiter, adjust, volume_unit
total_rows, valid_rows, first_date, last_date, latest_date
missing_weekdays, missing_trading_days, calendar_closed_days
suspended_rows, suspension_candidates, is_usable, issues
```

摘要用于归档和复核，不能替代原始 CSV；任何下游指标必须基于同一份已校验数据。
