"""Render the fixed nine-section A-share research report.

The renderer is deliberately conservative.  It fills only values that the
engine can compute from the supplied daily CSV.  Sections that require
external data (index CSV, fund flow, fundamentals, 60/90/120-minute bars)
are rendered as "未完成核验" instead of being estimated.
"""

from __future__ import annotations

from typing import Any, Sequence

from .analysis import AnalysisResult, REGION_LABELS


DISCLAIMER = (
    "以上分析基于公开数据的技术推演，不构成投资建议。\n"
    "以上信息源自第三方数据整理，仅供参考。金融数据查询工具仅提供客观数据，"
    "调用本工具后生成的内容，不构成投资建议。"
)


def _fmt(value: float | None, digits: int = 3) -> str:
    return "不可计算" if value is None else f"{value:.{digits}f}"


def _pct(value: float | None, digits: int = 2) -> str:
    return "不可计算" if value is None else f"{value:.{digits}%}"


def _pct_points(value: float | None, digits: int = 1) -> str:
    return "不可计算" if value is None else f"{value:.{digits}f}%"


def _region(result: AnalysisResult) -> str:
    return REGION_LABELS.get(result.region, result.region)


def _prev_close(result: AnalysisResult) -> float | None:
    if len(result.bars) < 2:
        return None
    return result.bars[-2].close


def _change_pct(result: AnalysisResult) -> float | None:
    previous = _prev_close(result)
    if previous is None or previous == 0:
        return None
    return result.latest.close / previous - 1.0


def _last_high_low(
    result: AnalysisResult, window: int = 60
) -> tuple[float | None, float | None]:
    bars = result.bars[-window:]
    if not bars:
        return None, None
    return max(bar.high for bar in bars), min(bar.low for bar in bars)


def _limit_pct(code: str, name: str) -> float:
    code = str(code)
    upper_name = str(name).upper()
    if "ST" in upper_name:
        return 0.05
    if code.startswith(("300", "301", "688", "689")):
        return 0.20
    if code.startswith(("4", "8")):
        return 0.30
    return 0.10


def _limit_prices(close: float, pct: float) -> tuple[float, float]:
    return round(close * (1.0 + pct), 2), round(close * (1.0 - pct), 2)


def _zero_axis(value: float | None) -> str:
    if value is None:
        return "不可计算"
    if value > 0:
        return "零轴上方"
    if value < 0:
        return "零轴下方"
    return "零轴"


def _table(headers: Sequence[str], rows: Sequence[Sequence[Any]]) -> str:
    lines = [
        "| " + " | ".join(headers) + " |",
        "|" + "|".join(["---"] * len(headers)) + "|",
    ]
    for row in rows:
        lines.append("| " + " | ".join(str(cell) for cell in row) + " |")
    return "\n".join(lines)


def _bullets(items: Sequence[str], fallback: str = "暂无") -> str:
    return "\n".join(f"- {item}" for item in items) if items else f"- {fallback}"


def _market_section(market: AnalysisResult | None) -> str:
    if market is None:
        return (
            "未提供上证指数 CSV，本节未完成核验。\n\n"
            "| 项目 | 数值 |\n"
            "|---|---:|\n"
            "| 上证指数收盘 | 未提供 |\n"
            "| EMA_H25 | 未提供 |\n"
            "| EMA_L25 | 未提供 |\n"
            "| EMA_H90 | 未提供 |\n"
            "| EMA_L90 | 未提供 |\n"
            "| 四区 | 未提供 |\n"
            "| 大盘仓位上限 | 未完成核验 |\n\n"
            "结论：大盘仓位上限未核验。个股最终执行不得超过已核验的大盘约束；"
            "本报告不把未核验的大盘上限当作 100%。"
        )

    latest = market.latest
    return (
        "| 项目 | 数值 |\n"
        "|---|---:|\n"
        f"| 上证指数收盘 | {_fmt(latest.close, 2)} |\n"
        f"| EMA_H25 | {_fmt(latest.short_high)} |\n"
        f"| EMA_L25 | {_fmt(latest.short_low)} |\n"
        f"| EMA_H90 | {_fmt(latest.long_high)} |\n"
        f"| EMA_L90 | {_fmt(latest.long_low)} |\n"
        f"| 四区 | {_region(market)} |\n"
        f"| 四区趋势基准 | {market.trend_base_pct}% |\n"
        f"| 结构/风控上限 | {market.structure_cap_pct}% |\n\n"
        f"结论：上证指数收盘 {_fmt(latest.close, 2)}，位于{_region(market)}，"
        f"四区趋势基准 {market.trend_base_pct}%，结构/风控上限 "
        f"{market.structure_cap_pct}%。大盘上限需再叠加已核验的市场结构；"
        "本报告未把单股 30% 上限误写为大盘上限。"
    )


def _fund_flow_section(rows: Sequence[dict[str, Any]] | None) -> str:
    if not rows:
        return (
            "未提供资金流数据，本节未完成核验。\n\n"
            "| 日期 | 收盘 | 涨跌幅 | 主力净额 | 净占比 | 超大单 | 大单 | 中单 | 小单 | 信号 |\n"
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|---|\n"
            "| 未提供 | 未提供 | 未提供 | 未提供 | 未提供 | 未提供 | 未提供 | 未提供 | 未提供 | 未完成核验 |\n\n"
            "主力口径必须为“大单 + 超大单”，并做加减校验；未取得东财数据时"
            "不得用新浪或其他字段替代。"
        )

    body: list[list[Any]] = []
    for row in rows:
        body.append(
            [
                row.get("date", "未提供"),
                row.get("close", "未提供"),
                row.get("change_pct", "未提供"),
                row.get("main_net", "未提供"),
                row.get("main_pct", "未提供"),
                row.get("super_large", "未提供"),
                row.get("large", "未提供"),
                row.get("medium", "未提供"),
                row.get("small", "未提供"),
                row.get("signal", "未提供"),
            ]
        )
    return (
        _table(
            ["日期", "收盘", "涨跌幅", "主力净额", "净占比", "超大单", "大单", "中单", "小单", "信号"],
            body,
        )
        + "\n\n主力 = 大单 + 超大单；使用前必须逐日做加减校验。"
    )


def _structure_section(result: AnalysisResult) -> str:
    daily = result.daily_structure
    daily_label = daily.label if daily else "未计算"
    daily_reason = daily.reason if daily else "当前引擎未返回日线结构结果。"
    daily_executable = (
        "是" if daily and daily.is_executable else "否" if daily else "不可计算"
    )
    daily_price_anchor = _fmt(daily.price_anchor) if daily else "未计算"
    daily_dif_anchor = _fmt(daily.dif_anchor, 4) if daily else "未计算"
    daily_confirm_price = _fmt(daily.confirmation_price) if daily else "未计算"
    daily_confirm_dif = _fmt(daily.confirmation_dif, 4) if daily else "未计算"

    rows = [
        [
            "日线",
            _fmt(result.latest.dif, 4),
            _fmt(result.latest.dea, 4),
            _fmt(result.latest.macd_hist, 4),
            _zero_axis(result.latest.dif),
            "未计算",
            "未计算",
            "未计算",
            "未计算",
            daily_label,
            "未计算",
            daily_reason,
        ],
        ["60 分钟", "未接入", "未接入", "未接入", "未接入", "未接入", "未接入", "未接入", "未接入", "未完成核验", "未计算", "需额外输入 30 分钟 CSV"],
        ["90 分钟", "未接入", "未接入", "未接入", "未接入", "未接入", "未接入", "未接入", "未接入", "未完成核验", "未计算", "需额外输入 30 分钟 CSV"],
        ["120 分钟", "未接入", "未接入", "未接入", "未接入", "未接入", "未接入", "未接入", "未接入", "未完成核验", "未计算", "需额外输入官方 120 分钟 CSV"],
    ]
    table = _table(
        [
            "周期",
            "DIF",
            "DEA",
            "柱",
            "零轴",
            "最近金/死叉",
            "CH1·CH2（或 CL1·CL2）",
            "DIF vs 前峰",
            "柱连续",
            "钝化状态",
            "锁死度",
            "读数",
        ],
        rows,
    )
    return (
        table
        + "\n\n"
        + "**三问**\n\n"
        + f"1. 哪些周期亮了钝化、哪些待亮：日线为“{daily_label}”；"
        + "60/90/120 分钟未接入，未完成核验。\n"
        + f"2. 有没有形成结构：日线“{daily_label}”，可执行确认={daily_executable}；"
        + f"价格锚点 {daily_price_anchor}，DIF 锚点 {daily_dif_anchor}，"
        + f"确认价 {daily_confirm_price}，确认 DIF {daily_confirm_dif}。\n"
        + "3. 锁死度多少、结局倾向：当前引擎未实现完整金叉/死叉分段与 DIF 峰谷，"
        + "锁死度未计算；不得据此写“结构成立”或加仓。\n\n"
        + "> 结构口径说明：当前 `structure.py` 是 20 根回看的简化状态机，"
        + "不是知识库 2.2 的完整四条件分段法。完整分段法是下一阶段目标，"
        + "在实现前不得把本表日线读数当作完整九段结构结论。"
    )


def _operation_section(result: AnalysisResult) -> str:
    return (
        "### 已持仓\n\n"
        f"- 当前动作：{result.action}\n"
        f"- 结构状态：{result.structure}\n"
        "- 减仓条件：\n"
        f"{_bullets(result.reduce_conditions)}\n"
        "- 风险退出条件：\n"
        f"{_bullets(result.exit_conditions)}\n"
        "- 失效条件：\n"
        f"{_bullets(result.invalidation)}\n\n"
        "### 未持仓\n\n"
        "- 买入观察条件：\n"
        f"{_bullets(result.observation_conditions)}\n"
        f"- 当前建议上限：{result.final_position_pct}%（未叠加已核验大盘约束，"
        "不得超过后续核验的大盘上限）。"
    )


def _scenario_section(result: AnalysisResult) -> str:
    latest = result.latest
    return (
        "### 上涨\n\n"
        f"- 触发：收盘站上短线多 {_fmt(latest.short_high)}，并连续 2 个交易日不跌回。\n"
        f"- 操作：未持仓者最多按 {min(result.final_position_pct, 10)}% 试探；"
        "已持仓者不追高，等待回踩确认。\n"
        f"- 目标：短线多 {_fmt(latest.short_high)} / 长线多 {_fmt(latest.long_high)}。\n"
        f"- 止损：收盘跌破短线空 {_fmt(latest.short_low)}。\n\n"
        "### 震荡\n\n"
        f"- 触发：收盘在短线空 {_fmt(latest.short_low)} 与短线多 "
        f"{_fmt(latest.short_high)} 之间。\n"
        "- 操作：维持现有仓位上限，不新增仓位；以收盘价是否突破区间为下一步依据。\n"
        "- 失效：收盘突破区间且次日不收回。\n\n"
        "### 下跌\n\n"
        f"- 触发：收盘跌破短线空 {_fmt(latest.short_low)}，且次日不能收回。\n"
        f"- 操作：已持仓者先减仓；跌破长线空 {_fmt(latest.long_low)} 或亏损达到 3% 时退出。\n"
        f"- 下方观察：长线空 {_fmt(latest.long_low)} / 近 60 日低点 "
        f"{_fmt(_last_high_low(result)[1])}。\n"
    )


def _key_levels_section(result: AnalysisResult) -> str:
    latest = result.latest
    close = latest.close
    limit_up, limit_down = _limit_prices(close, _limit_pct(result.code, result.name))
    high60, low60 = _last_high_low(result)
    return _table(
        ["价位类型", "数值", "用途"],
        [
            ["涨停价参考", f"{limit_up:.2f}", "交易边界（按板块规则，实际以交易所为准）"],
            ["跌停价参考", f"{limit_down:.2f}", "交易边界（按板块规则，实际以交易所为准）"],
            ["前高（近 60 日）", _fmt(high60), "压力"],
            ["前低（近 60 日）", _fmt(low60), "支撑"],
            ["EMA_H25", _fmt(latest.short_high), "动态压力/支撑"],
            ["EMA_L25", _fmt(latest.short_low), "动态防守"],
            ["EMA_H90", _fmt(latest.long_high), "中期压力/支撑"],
            ["EMA_L90", _fmt(latest.long_low), "长期防守"],
            ["止损位", f"收盘跌破 {_fmt(latest.long_low)} 或单笔亏损 3%", "风险控制"],
        ],
    )


def build_nine_section_report(
    result: AnalysisResult,
    market: AnalysisResult | None = None,
    fund_flow_rows: Sequence[dict[str, Any]] | None = None,
) -> str:
    """Build the fixed nine-section report.

    Args:
        result: Single-stock analysis result.
        market: Optional Shanghai Composite analysis result.  When omitted,
            section one is explicitly marked as unverified.
        fund_flow_rows: Optional pre-fetched Eastmoney-style rows.  When
            omitted, section four is explicitly marked as unverified.
    """

    latest = result.latest
    first = result.bars[0]
    last = result.bars[-1]
    change = _change_pct(result)
    high60, low60 = _last_high_low(result)
    amount = last.amount
    limit_up, limit_down = _limit_prices(
        latest.close, _limit_pct(result.code, result.name)
    )
    components = result.position_components

    lines = [
        f"# {result.code} {result.name} A股九段分析报告",
        "",
        f"> 数据截止：{last.date.isoformat()} 收盘；以下数值只使用该日及以前的有效 K 线。",
        "",
        "## 报告头",
        "",
        "```text",
        f"标的：{result.name}",
        f"代码：{result.code}",
        f"数据截止：{last.date.isoformat()}",
        "时区：Asia/Shanghai",
        f"行情来源：{result.quality.source}",
        f"复权方式：{result.adjust}",
        "分析周期：日线；60/90/120 分钟需额外输入分钟 CSV",
        "指标参数：EMA(H/L,25/90)，MACD(12,26,9)，自算",
        "结构阈值版本：简化版 20 根回看；完整四条件分段待接入",
        "资金口径：未提供则为未完成核验；主口径为东财大单+超大单",
        "基本面报告期：未提供则为未完成核验",
        "输出格式：Markdown",
        "```",
        "",
        "> 核验边界：本报告只自动填充日线 CSV 能证明的字段。大盘、资金流、"
        "基本面、60/90/120 分钟结构未提供时，一律写“未完成核验”，不估算、不补造。",
        "",
        "## 一、大盘仓位",
        "",
        _market_section(market),
        "",
        "## 二、今日行情",
        "",
        _table(
            ["项目", "数值"],
            [
                ["收盘", _fmt(latest.close, 2)],
                ["涨跌幅", _pct(change)],
                ["最高", _fmt(last.high, 2)],
                ["最低", _fmt(last.low, 2)],
                ["成交额", _fmt(amount, 0) if amount is not None else "未提供"],
                ["换手率", "未提供"],
            ],
        ),
        "",
        "数据状态：按 CSV 最后一根 K 线的收盘口径；盘中数据不作收盘确认。",
        "",
        "## 二·补 盈利能力指标",
        "",
        "未提供基本面数据，本节未完成核验。",
        "",
        _table(
            ["指标", "数值", "行业排名", "报告期"],
            [
                ["净资产收益率 ROE", "未提供", "未提供", "未提供"],
                ["总资产净利率 ROA", "未提供", "未提供", "未提供"],
                ["毛利率", "未提供", "未提供", "未提供"],
                ["营业净利率", "未提供", "未提供", "未提供"],
            ],
        ),
        "",
        "盈利评级：未完成核验；行业分类：未提供；样本数量：未提供。",
        "",
        "## 三、DKTD 通道线",
        "",
        _table(
            ["项目", "数值"],
            [
                ["收盘", _fmt(latest.close, 2)],
                ["EMA_H25", _fmt(latest.short_high)],
                ["EMA_L25", _fmt(latest.short_low)],
                ["EMA_H90", _fmt(latest.long_high)],
                ["EMA_L90", _fmt(latest.long_low)],
                ["当前区域", _region(result)],
                ["四区趋势基准", f"{result.trend_base_pct}%"],
                ["结构/风控上限", f"{result.structure_cap_pct}%"],
                ["当前建议上限", f"{result.final_position_pct}%"],
            ],
        ),
        "",
        "### 仓位切换路径",
        "",
        _table(
            ["切换", "触发条件", "是否触发", "对应价位"],
            [
                [
                    "0 成 → 4 成",
                    "收盘站上红线",
                    "是" if latest.short_high is not None and latest.close > latest.short_high else "否",
                    _fmt(latest.short_high),
                ],
                [
                    "4 成 → 10 成",
                    "收盘站上粉线",
                    "是" if latest.long_high is not None and latest.close > latest.long_high else "否",
                    _fmt(latest.long_high),
                ],
                [
                    "10 成 → 6 成",
                    "收盘跌破绿线且守住粉线",
                    "是" if latest.short_low is not None and latest.close < latest.short_low else "否",
                    _fmt(latest.short_low),
                ],
                [
                    "6 成 → 0 成",
                    "收盘跌破蓝线",
                    "是" if latest.long_low is not None and latest.close < latest.long_low else "否",
                    _fmt(latest.long_low),
                ],
            ],
        ),
        "",
        f"当前区域：{_region(result)}；趋势基准 {result.trend_base_pct}%；"
        f"结构/风控上限 {result.structure_cap_pct}%；当前建议上限 "
        f"{result.final_position_pct}%。",
        "",
        "## 四、资金面",
        "",
        _fund_flow_section(fund_flow_rows),
        "",
        "## 五、多周期结构",
        "",
        _structure_section(result),
        "",
        "## 六、操作建议",
        "",
        _operation_section(result),
        "",
        "## 七、三情景推演",
        "",
        _scenario_section(result),
        "",
        "## 八、关键价位",
        "",
        _key_levels_section(result),
        "",
        f"补充：涨停价参考 {limit_up:.2f}，跌停价参考 {limit_down:.2f}；"
        "主板 10%、创业板/科创板 20%、北交所 30%、ST 5%，实际以交易所为准。",
        "",
        "## 九、总结",
        "",
        f"{result.code} {result.name}：当前位于{_region(result)}，"
        f"趋势基准 {result.trend_base_pct}%，结构/风控上限 "
        f"{result.structure_cap_pct}%，当前建议上限 {result.final_position_pct}%。"
        f"日线结构读数：{result.structure}。"
        "大盘、资金流、基本面和分钟级结构未提供时，相关结论均未完成核验。",
        "",
        "仓位推导链：",
        "",
        "```text",
        f"大盘上限：未完成核验（未提供上证指数 CSV）" if market is None else
        f"大盘趋势基准：{market.trend_base_pct}%",
        f"四区趋势基准：{result.trend_base_pct}%",
        f"结构阶段上限：{result.structure_cap_pct}%",
        f"基本面修正：未完成核验（未提供基本面数据）",
        f"单股规则上限：{components.get('single_stock', 30)}%",
        f"当前执行：min(已核验约束) = {result.final_position_pct}%",
        "```",
        "",
        "> 以上“当前执行”只叠加了本报告已核验的约束；大盘、资金流、基本面"
        "未核验时，不得把它当作最终实盘仓位。",
        "",
        "---",
        "",
        DISCLAIMER,
        "",
    ]
    return "\n".join(lines)


def save_nine_section_report(report: str, path: str) -> None:
    from pathlib import Path

    output = Path(path)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(report, encoding="utf-8")
