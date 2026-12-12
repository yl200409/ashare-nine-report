"""Render a traceable text report."""

from __future__ import annotations

from pathlib import Path

from .analysis import AnalysisResult, REGION_LABELS
from .indicators import channel_state, percentile_rank, slope_pct


def _fmt(value: float | None, digits: int = 3) -> str:
    return "不可计算" if value is None else f"{value:.{digits}f}"


def _pct(value: float | None) -> str:
    return "不可计算" if value is None else f"{value:.2%}"


def _levels(items: list) -> str:
    if not items:
        return "无可用水平（数据不足）"
    return "\n".join(
        f"- {item.name}：{item.price:.3f}；依据：{item.basis}"
        for item in items
    )


def _bullets(items: list[str]) -> str:
    return "\n".join(f"- {item}" for item in items) if items else "- 暂无"


def _limit_up_price(close: float) -> float:
    return round(close * 1.10 + 1e-12, 2)


def build_report(result: AnalysisResult) -> str:
    latest = result.latest
    first = result.bars[0]
    last = result.bars[-1]
    weekly = result.weekly_latest
    close = latest.close
    warnings = result.quality.warnings
    issues = result.quality.issues
    data_state = "可用" if result.quality.is_usable else "存在阻断性错误"
    if warnings:
        data_state += f"（{len(warnings)} 条警告）"
    latest_week = weekly.date.isoformat() if weekly else "无完整周"
    channel_width = None
    if latest.short_high is not None and latest.short_low is not None and close:
        channel_width = (latest.short_high - latest.short_low) / close
    long_width = None
    if latest.long_high is not None and latest.long_low is not None and close:
        long_width = (latest.long_high - latest.long_low) / close
    vol_note = (
        f"5日均量/10日均量={_fmt(latest.volume_ratio, 2)}"
        if latest.volume_ratio is not None
        else "成交量均线数据不足"
    )
    vol_state = "放量" if (latest.volume_ratio or 0) > 1.2 else (
        "缩量" if (latest.volume_ratio or 0) < 0.8 else "量能平稳"
    )

    lines = [
        f"# {result.code} {result.name} A股趋势结构分析报告",
        "",
        f"> 数据截止：{last.date.isoformat()} 收盘；以下数值只使用该日及以前的有效 K 线。",
        "",
        "## 结论",
        f"- 交易方向：{result.action}",
        f"- 趋势区域：{REGION_LABELS.get(result.region, result.region)}；"
        f"四区趋势基准 {result.trend_base_pct}%，候选基础仓位 {result.region_base_pct}%，"
        f"结构/风控上限 {result.structure_cap_pct}%，"
        f"最终建议上限 {result.final_position_pct}%。",
        *(
            ["- 周线方向：数据不足，未给出周线趋势结论。"]
            if result.weekly_region == "insufficient_data"
            else [
                f"- 周线方向：{REGION_LABELS.get(result.weekly_region, result.weekly_region)}"
                f"（最近完整周 {latest_week}）。"
            ]
        ),
        *(
            ["- 数据状态：长线通道未完成 90 根预热，不输出方向性交易计划。"]
            if result.region == "insufficient_data"
            else []
        ),
        f"- 最强结论只基于价格和成交量规则；未验证资金流、基本面或公告。",
        "",
        "## 数据口径",
        f"- 代码/名称：{result.code} / {result.name}",
        f"- 最新有效行情日期：{last.date.isoformat()}",
        f"- 数据区间：{first.date.isoformat()} 至 {last.date.isoformat()}，"
        f"有效日线 {len(result.bars)} 根。",
        f"- 复权标注：{result.adjust}（来自命令行，不由 CSV 自动推断）。",
        f"- 数据完整性：{data_state}；重复日期 {len(result.quality.duplicate_dates)} 个，"
        f"零成交量行 {len(result.quality.suspended_rows)} 个，"
        f"候选工作日缺口 {len(result.quality.missing_weekdays)} 个。",
        f"- 文件口径：编码 {result.quality.encoding or '未知'}；"
        f"分隔符 {result.quality.delimiter or '未知'}；"
        f"成交量单位 {result.quality.volume_unit}。",
        *(
            [
                f"- 交易日历：已核验；缺失交易日 {len(result.quality.missing_trading_days)} 个，"
                f"休市日 {len(result.quality.calendar_closed_days)} 个；"
                f"缺失交易日只列为停牌或导出缺口候选，不直接认定为停牌。"
            ]
            if result.quality.calendar_verified
            else ["- 交易日历：未提供或未完整覆盖，未完成停牌确认。"]
        ),
        f"- 当前收盘：{close:.3f}；20日年化波动率参考："
        f"{_pct(latest.volatility20 * (252 ** 0.5)) if latest.volatility20 is not None else '不可计算'}。",
        "- 指标：EMA(H/L,25)、EMA(H/L,90)、EMA5/10/20/60、MACD(12,26,9)、"
        "成交量 MA5/MA10、20日收益率标准差、ATR14。",
        "",
        "## 趋势与通道",
        f"- 日线均线：{result.trend_text}",
        f"- 日线区域：{REGION_LABELS.get(result.region, result.region)}。",
        f"- 通道读数：{result.channel_text}",
        *(
            ["- 注意：长线通道尚未达到 90 根预热，不把当前读数当作长线确认。"]
            if result.region == "insufficient_data"
            else []
        ),
        f"- 通道宽度（短/长）：{_pct(channel_width)} / {_pct(long_width)}。",
        f"- 结构：{result.structure}",
        f"- 九转：{result.nine_turn}",
        f"- 成交量：{vol_note}，{vol_state}；仅用于确认突破质量，不单独产生买卖信号。",
        "",
        "## 支撑位与压力位",
        "支撑位按“通道线、近 60 日高低点、ATR 下沿”计算；压力位按同样来源筛选。"
        "这些是规则计算出的观察位，不是价格预测。",
        "",
        "### 支撑",
        _levels(result.supports),
        "",
        "### 压力",
        _levels(result.resistances),
        "",
        "## 交易计划",
        "### 已持仓",
        *(
            [
                "- 减仓条件：",
                _bullets(result.reduce_conditions),
                "- 风险退出条件：",
                _bullets(result.exit_conditions),
                "- 失效条件：",
                _bullets(result.invalidation),
            ]
            if result.region != "insufficient_data"
            else ["- 当前数据不足，不给出已持仓的操作指令；外部持仓按自身止损纪律处理。"]
        ),
        "",
        "### 未持仓",
        *(
            [
                "- 买入观察条件：",
                _bullets(result.observation_conditions),
            ]
            if result.region != "insufficient_data"
            else ["- 当前数据不足，不建立方向性仓位。"]
        ),
        "",
        *(
            [
                "## 三情景推演",
                "### 上涨情景",
                f"- 触发条件：收盘站上短线多 {_fmt(latest.short_high)} 并连续 2 个交易日不跌回。",
                f"- 对应操作：未持仓者最多按 {min(result.final_position_pct, 10)}% 试探；"
                "已持仓者不追高，等待回踩确认后再评估加仓。",
                "",
                "### 震荡情景",
                f"- 触发条件：收盘在短线空 {_fmt(latest.short_low)} 与短线多 {_fmt(latest.short_high)} 之间。",
                "- 对应操作：维持现有仓位上限，不新增仓位；以收盘价是否突破区间作为下一步依据。",
                "",
                "### 下跌情景",
                f"- 触发条件：收盘跌破短线空 {_fmt(latest.short_low)} 且次日不能收回。",
                f"- 对应操作：已持仓者先减仓；跌破长线空 {_fmt(latest.long_low)} 或亏损达到 3% 时退出。",
                "",
                "## 关键价位",
                f"- 涨停价参考：{_limit_up_price(close):.2f}（按主板 10% 上限计算，实际以交易所为准）",
                f"- 短线多：{_fmt(latest.short_high)}",
                f"- 短线空：{_fmt(latest.short_low)}",
                f"- 长线多：{_fmt(latest.long_high)}",
                f"- 长线空：{_fmt(latest.long_low)}",
                f"- 止损位：收盘跌破长线空 {_fmt(latest.long_low)}，或单笔亏损达到 3%，取最早触发。",
            ]
            if result.region != "insufficient_data"
            else [
                "## 三情景推演",
                "长线通道未完成 90 根预热，三情景与关键价位不输出方向性结论。",
            ]
        ),
        "",
        "## 仓位管理",
        f"- 四区趋势基准：{result.trend_base_pct}%。",
        f"- 计入结构候选后的基础仓位：{result.region_base_pct}%。",
        f"- 结构/风控上限：{result.structure_cap_pct}%。",
        f"- 仓位约束链：大盘上限 {result.position_components.get('market', 0)}% → "
        f"趋势基准 {result.position_components.get('trend', 0)}% → "
        f"结构上限 {result.position_components.get('structure', 0)}% → "
        f"基本面修正 {result.position_components.get('fundamental', 0)}% → "
        f"单股上限 {result.position_components.get('single_stock', 30)}% → "
        f"当前执行 {result.final_position_pct}%（约束项：{result.binding_constraint}）。",
        "- 单只个股不超过总仓位 30%；最终建议取四区、结构、单股上限的较小值。",
        f"- 当前建议仓位上限：{result.final_position_pct}%。"
        "这是上限，不是必须买入的比例；空仓也是有效决策。",
        *(
            [
                f"- 日线结构状态：{result.daily_structure.label}；"
                f"价格锚点 {result.daily_structure.price_anchor:.3f}，"
                f"DIF 锚点 {result.daily_structure.dif_anchor:.4f}；"
                f"{result.daily_structure.reason}。"
            ]
            if result.daily_structure
            and result.daily_structure.price_anchor is not None
            and result.daily_structure.dif_anchor is not None
            else []
        ),
        "",
        "### 分阶段仓位计划",
        "| 阶段 | 触发条件 | 目标仓位 | 依据 |",
        "|---|---|---|---|",
        *[
            f"| {step.stage} | {step.trigger} | {step.target} | {step.basis} |"
            for step in result.position_plan
        ],
        "",
        "- 上表是条件式计划；未满足触发条件时保持现有仓位或空仓。",
        "- 每次操作都必须有收盘确认、失效条件和最大亏损约束。",
        "- 加仓只允许在已有仓位盈利或趋势确认后进行，禁止向下摊低成本。",
        "",
        "## 风险与缺口",
        _bullets(result.risks),
        "",
        "## 数据质量明细",
    ]
    if not issues:
        lines.append("- 未发现数据质量问题。")
    else:
        for issue in issues:
            location = f"（第 {issue.row} 行）" if issue.row else ""
            date_note = f"（{issue.date_value}）" if issue.date_value else ""
            lines.append(
                f"- [{issue.severity}] {issue.code}{location}{date_note}：{issue.message}"
            )
    lines.extend(
        [
            "",
            "## 免责声明",
            "本报告是历史数据的规则化研究结果，不构成投资建议、收益承诺或交易指令。"
            "系统不连接券商、不自动下单。请自行核验数据、公告、流动性和个人风险承受能力。",
            "",
        ]
    )
    return "\n".join(lines)


def save_report(report: str, path: str | Path) -> Path:
    output = Path(path)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(report, encoding="utf-8-sig")
    return output
