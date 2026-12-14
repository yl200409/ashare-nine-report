"""Command line entry point."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

from .analysis import (
    analyze,
    analyze_timeframe,
    attach_market_constraint,
)
from .backtest import (
    BacktestConfig,
    load_point_in_time_universe,
    render_backtest,
    run_backtest,
)
from .chart import save_svg
from .csv_loader import (
    CsvFormatError,
    build_quality_summary,
    read_csv,
    read_intraday_csv,
    write_clean_csv,
)
from .fund_flow import (
    EfinanceUnavailableError,
    FundFlowDataError,
    fetch_fund_flow,
    format_fund_flow_table,
)
from .report import build_report, save_report
from .nine_section import build_nine_section_report, save_nine_section_report
from .timeframes import (
    aggregate_30m_to_60m,
    aggregate_30m_to_90m,
    aggregate_30m_to_120m,
    validate_30m_session,
)
from .tdx2db_bridge import (
    Tdx2dbBridgeError,
    export_daily_csv,
    inspect_database,
)


def _slug(value: str) -> str:
    cleaned = "".join(char for char in value if char.isalnum() or char in "-_")
    return cleaned or "stock"


def _configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        if getattr(stream, "isatty", lambda: False)():
            reconfigure(errors="replace")
        else:
            reconfigure(encoding="utf-8", errors="replace")


def _load(args: argparse.Namespace):
    bars, quality = read_csv(
        args.csv,
        layout=args.layout,
        strict=args.strict,
        min_rows=args.min_rows,
        calendar_path=args.calendar,
        volume_unit=args.volume_unit,
        adjust=args.adjust,
    )
    if args.clean_csv:
        write_clean_csv(bars, args.clean_csv)
    return bars, quality


def _print_quality(quality) -> None:
    print(f"数据源：{quality.source}")
    print(
        f"有效行：{quality.valid_rows}/{quality.total_rows}；"
        f"区间：{quality.first_date} 至 {quality.last_date}；"
        f"可用：{'是' if quality.is_usable else '否'}"
    )
    print(
        f"编码：{quality.encoding or '未知'}；分隔符：{quality.delimiter or '未知'}；"
        f"复权：{quality.adjust}；成交量单位：{quality.volume_unit}"
    )
    if quality.duplicate_dates:
        print(f"重复日期：{', '.join(quality.duplicate_dates)}")
    if quality.suspended_rows:
        print(f"零成交量：{', '.join(quality.suspended_rows)}")
    if quality.calendar_verified:
        print(
            f"交易日历：已核验；缺失交易日 {len(quality.missing_trading_days)} 个；"
            f"休市日 {len(quality.calendar_closed_days)} 个"
        )
    if quality.missing_trading_days:
        print(f"停牌/导出缺口候选：{', '.join(quality.missing_trading_days)}")
    if quality.missing_weekdays:
        print(f"候选工作日缺口：{len(quality.missing_weekdays)} 个")
    for issue in quality.issues:
        location = f" row={issue.row}" if issue.row else ""
        date_note = f" date={issue.date_value}" if issue.date_value else ""
        print(f"[{issue.severity}] {issue.code}{location}{date_note}: {issue.message}")


def cmd_validate(args: argparse.Namespace) -> int:
    bars, quality = _load(args)
    _print_quality(quality)
    if args.json:
        print(
            json.dumps(
                build_quality_summary(quality, bars),
                ensure_ascii=False,
                indent=2,
            )
        )
    return 0 if quality.is_usable else 2


def cmd_analyze(args: argparse.Namespace) -> int:
    bars, quality = _load(args)
    if not quality.is_usable:
        _print_quality(quality)
        print("数据存在阻断性错误，未生成分析。")
        return 2
    result = analyze(bars, quality, args.code, args.name, quality.adjust)
    report = build_report(result)
    if args.output:
        output = Path(args.output)
    else:
        stamp = datetime.now().strftime("%Y%m%d")
        output = Path("reports") / f"{args.code}_{_slug(args.name)}_分析报告_{stamp}.txt"
    save_report(report, output)
    if args.chart:
        chart_path = Path(args.chart)
    else:
        chart_path = Path("charts") / f"{args.code}_{_slug(args.name)}_日线.svg"
    save_svg(result, chart_path)
    print(f"报告：{output.resolve()}")
    print(f"图表：{chart_path.resolve()}")
    print(
        f"最新日期 {result.latest.date}；区域 {result.region}；"
        f"建议上限 {result.final_position_pct}%；动作：{result.action}"
    )
    return 0


def cmd_nine_report(args: argparse.Namespace) -> int:
    bars, quality = _load(args)
    if not quality.is_usable:
        _print_quality(quality)
        print("数据存在阻断性错误，未生成九段报告。")
        return 2

    market = None
    market_cap_pct = None
    market_zone = None
    market_basis = ""
    market_verified = False
    if args.market_csv:
        market_bars, market_quality = read_csv(
            args.market_csv,
            layout=args.layout,
            strict=args.strict,
            min_rows=args.min_rows,
            calendar_path=None,
            volume_unit=args.volume_unit,
            adjust=args.adjust,
        )
        if market_quality.is_usable:
            market = analyze(
                market_bars,
                market_quality,
                "000001",
                "上证指数",
                market_quality.adjust,
            )
            market_constraint = attach_market_constraint(market)
            market_cap_pct = market_constraint.cap_pct
            market_zone = market_constraint.zone
            market_basis = market_constraint.basis
            market_verified = market_constraint.zone != "insufficient_data"
        else:
            _print_quality(market_quality)
            print("大盘 CSV 存在阻断性错误，大盘段按“未完成核验”输出。")

    result = analyze(
        bars,
        quality,
        args.code,
        args.name,
        quality.adjust,
        market_cap_pct=market_cap_pct,
        market_zone=market_zone,
        market_basis=market_basis,
        market_verified=market_verified,
    )
    result.timeframe_results = _load_timeframes(args)
    report = build_nine_section_report(result, market=market)
    output = (
        Path(args.output)
        if args.output
        else Path("reports")
        / f"{args.code}_{_slug(args.name)}_九段报告_{datetime.now():%Y%m%d}.md"
    )
    save_nine_section_report(report, str(output))
    print(f"九段报告：{output.resolve()}")
    print(
        f"最新日期 {result.latest.date}；区域 {result.region}；"
        f"建议上限 {result.final_position_pct}%"
    )
    if result.timeframe_results:
        summary = "；".join(
            f"{name} {len(item.bars)} 根"
            for name, item in result.timeframe_results.items()
        )
        print(f"分钟周期：{summary}")
    return 0


def _load_intraday(
    path: str,
    name: str,
    minimum_bars: int,
    args: argparse.Namespace,
):
    bars, quality = read_intraday_csv(
        path,
        layout=args.layout,
        strict=args.strict,
        min_rows=1,
        volume_unit=args.volume_unit,
        adjust=args.adjust,
    )
    if not quality.is_usable:
        _print_quality(quality)
        print(f"{name} CSV 存在阻断性错误，该周期按“未完成核验”输出。")
        return None
    for warning in validate_30m_session(bars) if name == "30 分钟" else []:
        print(f"[分钟数据警告] {warning}")
    try:
        return analyze_timeframe(
            bars,
            name=name,
            source=str(Path(path)),
            minimum_bars=minimum_bars,
        )
    except ValueError as exc:
        print(f"{name} 无法计算：{exc}")
        return None


def _load_timeframes(args: argparse.Namespace):
    """Load explicit minute files first, then use 30m aggregation fallback."""

    result = {}
    minute_bars = None
    if args.minute_csv:
        loaded = _load_intraday(
            args.minute_csv,
            "30 分钟",
            minimum_bars=640,
            args=args,
        )
        if loaded is not None:
            minute_bars = loaded.bars

    explicit = (
        ("60 分钟", args.minute_60_csv, 400),
        ("90 分钟", args.minute_90_csv, 200),
        ("120 分钟", args.minute_120_csv, 400),
    )
    for name, path, minimum in explicit:
        if path:
            loaded = _load_intraday(path, name, minimum_bars=minimum, args=args)
            if loaded is not None:
                result[name] = loaded

    if minute_bars:
        fallbacks = (
            ("60 分钟", aggregate_30m_to_60m, 400),
            ("90 分钟", aggregate_30m_to_90m, 200),
            ("120 分钟", aggregate_30m_to_120m, 400),
        )
        for name, aggregator, minimum in fallbacks:
            if name in result:
                continue
            try:
                bars = aggregator(minute_bars)
            except ValueError as exc:
                print(f"{name} 合成失败：{exc}")
                continue
            if not bars:
                print(f"{name} 没有完整聚合组，未接入。")
                continue
            try:
                result[name] = analyze_timeframe(
                    bars,
                    name=name,
                    source="30 分钟 CSV 会话切分合成",
                    minimum_bars=minimum,
                )
            except ValueError as exc:
                print(f"{name} 合成后无法计算：{exc}")
    return result


def cmd_backtest(args: argparse.Namespace) -> int:
    bars, quality = _load(args)
    if not quality.is_usable:
        _print_quality(quality)
        print("数据存在阻断性错误，未执行回测。")
        return 2
    config = BacktestConfig(
        initial_cash=args.initial_cash,
        commission_rate=args.commission,
        stamp_duty_rate=args.stamp_duty,
        slippage_rate=args.slippage,
        max_position_pct=args.max_position,
        board=args.board,
        warmup_bars=args.warmup,
        stop_loss_pct=args.stop_loss,
        t_plus_one=not args.no_t_plus_one,
    )
    universe = (
        load_point_in_time_universe(args.universe) if args.universe else None
    )
    result = run_backtest(bars, config, universe=universe, code=args.code)
    output = (
        Path(args.output)
        if args.output
        else Path("backtests") / f"{args.code}_{_slug(args.name)}_回测摘要.txt"
    )
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(render_backtest(result, args.code, args.name), encoding="utf-8-sig")
    print(f"回测：{output.resolve()}")
    print(
        f"收益 {result.total_return_pct:.2%}；最大回撤 {result.max_drawdown_pct:.2%}；"
        f"胜率 {result.win_rate_pct:.2f}%；交易 {result.trade_count} 次；"
        f"持仓时间占比 {result.exposure_ratio:.2%}；未成交 {result.skipped_orders} 次"
    )
    print(
        f"审计：未来函数 {'通过' if result.lookahead_check else '未通过'}；"
        f"T+1 {'通过' if result.t_plus_one_verified else '未通过'}；"
        f"时点股票池 {'已验证' if result.universe_verified else '未验证'}"
    )
    return 0


def cmd_chart(args: argparse.Namespace) -> int:
    bars, quality = _load(args)
    if not quality.is_usable:
        _print_quality(quality)
        print("数据存在阻断性错误，未生成图表。")
        return 2
    result = analyze(bars, quality, args.code, args.name, quality.adjust)
    output = (
        Path(args.output)
        if args.output
        else Path("charts") / f"{args.code}_{_slug(args.name)}_日线.svg"
    )
    save_svg(result, output, args.max_bars)
    print(f"图表：{output.resolve()}")
    return 0


def cmd_fund_flow(args: argparse.Namespace) -> int:
    result = fetch_fund_flow(args.code, days=args.days)
    table = format_fund_flow_table(result)
    if args.output:
        output = Path(args.output)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(table + "\n", encoding="utf-8-sig")
        print(f"资金流：{output.resolve()}")
    print(table)
    return 0


def cmd_import_tdx2db(args: argparse.Namespace) -> int:
    output = (
        Path(args.output)
        if args.output
        else Path("data") / "clean" / f"{args.code[-6:]}_tdx2db_daily.csv"
    )
    audit_output = (
        Path(args.audit_json)
        if args.audit_json
        else output.with_suffix(".audit.json")
    )
    audit = export_daily_csv(
        args.database,
        args.code,
        output,
        start_date=args.start_date,
        end_date=args.end_date,
        audit_json=audit_output,
    )
    print(f"CSV：{output.resolve()}")
    print(f"审计：{audit_output.resolve()}")
    print(
        f"导出 {audit.exported_rows} 行；区间 {audit.first_date} 至 {audit.last_date}；"
        "复权 none；成交量单位 hand"
    )
    if not audit.usable:
        print("数据存在阻断性问题，未通过可用性审计。")
        return 2
    return 0


def cmd_tdx2db_status(args: argparse.Namespace) -> int:
    print(json.dumps(inspect_database(args.database), ensure_ascii=False, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="本地 A 股 CSV 趋势/结构分析工具（不联网、不下单）"
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    def common(sub: argparse.ArgumentParser) -> None:
        sub.add_argument("--csv", required=True, help="日线 CSV 路径")
        sub.add_argument("--layout", choices=("tdx", "ochl"), default="tdx")
        sub.add_argument("--strict", action="store_true", help="遇到坏行立即失败")
        sub.add_argument("--min-rows", type=int, default=1)
        sub.add_argument("--clean-csv", help="同时写出校验通过的标准 CSV")
        sub.add_argument(
            "--calendar",
            help="交易日历 CSV；提供后才能把缺失交易日列为停牌候选",
        )
        sub.add_argument(
            "--volume-unit",
            choices=("auto", "hand", "share", "unknown"),
            default="auto",
            help="成交量单位；auto 优先读取表头",
        )
        sub.add_argument(
            "--adjust",
            choices=("unknown", "qfq", "hfq", "none"),
            default="unknown",
            help="复权口径；CSV 无法自动证明，必须人工确认",
        )

    validate = subparsers.add_parser("validate", help="校验 CSV 数据质量")
    common(validate)
    validate.add_argument("--json", action="store_true")
    validate.set_defaults(func=cmd_validate)

    for name, handler in (
        ("analyze", cmd_analyze),
        ("chart", cmd_chart),
    ):
        sub = subparsers.add_parser(name)
        common(sub)
        sub.add_argument("--code", required=True)
        sub.add_argument("--name", required=True)
        sub.add_argument("--output")
        if name == "analyze":
            sub.add_argument("--chart")
        else:
            sub.add_argument("--max-bars", type=int, default=180)
        sub.set_defaults(func=handler)

    nine = subparsers.add_parser(
        "nine-report",
        help="生成固定九段 Markdown 报告（日线；可选上证指数 CSV）",
    )
    common(nine)
    nine.add_argument("--code", required=True)
    nine.add_argument("--name", required=True)
    nine.add_argument("--output")
    nine.add_argument(
        "--market-csv",
        help="可选：上证指数日线 CSV；不提供时大盘段写“未完成核验”",
    )
    nine.add_argument(
        "--minute-csv",
        help="可选：30 分钟 CSV；按固定交易时段合成 60/90/120 分钟",
    )
    nine.add_argument(
        "--60m-csv",
        dest="minute_60_csv",
        help="可选：官方 60 分钟 CSV，优先于 30 分钟合成",
    )
    nine.add_argument(
        "--90m-csv",
        dest="minute_90_csv",
        help="可选：官方 90 分钟 CSV，优先于 30 分钟合成",
    )
    nine.add_argument(
        "--120m-csv",
        dest="minute_120_csv",
        help="可选：官方 120 分钟 CSV，优先于 30 分钟合成",
    )
    nine.set_defaults(func=cmd_nine_report)

    backtest = subparsers.add_parser("backtest", help="历史回测")
    common(backtest)
    backtest.add_argument("--code", required=True)
    backtest.add_argument("--name", required=True)
    backtest.add_argument("--output")
    backtest.add_argument("--initial-cash", type=float, default=100_000)
    backtest.add_argument("--commission", type=float, default=0.0003)
    backtest.add_argument("--stamp-duty", type=float, default=0.0005)
    backtest.add_argument("--slippage", type=float, default=0.0005)
    backtest.add_argument("--max-position", type=float, default=0.30)
    backtest.add_argument(
        "--board", choices=("main", "chinext", "star", "st"), default="main"
    )
    backtest.add_argument("--warmup", type=int, default=90)
    backtest.add_argument(
        "--universe",
        help="时点股票池 CSV（时点日期,代码,是否纳入）",
    )
    backtest.add_argument(
        "--no-t-plus-one",
        action="store_true",
        help="禁止使用；保留该参数只为明确拒绝违反 A 股 T+1 的配置",
    )
    backtest.add_argument(
        "--stop-loss",
        type=float,
        default=0.03,
        help="收盘止损阈值，例如 0.03 表示 3%%",
    )
    backtest.set_defaults(func=cmd_backtest)

    fund_flow = subparsers.add_parser(
        "fund-flow",
        help="通过 efinance 获取东方财富四档资金流",
    )
    fund_flow.add_argument("--code", required=True)
    fund_flow.add_argument("--days", type=int, default=5)
    fund_flow.add_argument("--output")
    fund_flow.set_defaults(func=cmd_fund_flow)

    tdx2db = subparsers.add_parser(
        "import-tdx2db",
        help="从 tdx2db SQLite 导出单只股票的标准日线 CSV",
    )
    tdx2db.add_argument("--database", required=True, help="tdx_data.db 路径")
    tdx2db.add_argument("--code", required=True)
    tdx2db.add_argument("--output")
    tdx2db.add_argument("--audit-json")
    tdx2db.add_argument("--start-date")
    tdx2db.add_argument("--end-date")
    tdx2db.set_defaults(func=cmd_import_tdx2db)

    tdx2db_status = subparsers.add_parser(
        "tdx2db-status",
        help="只读查看 tdx2db SQLite 的 daily_data 覆盖范围",
    )
    tdx2db_status.add_argument("--database", required=True)
    tdx2db_status.set_defaults(func=cmd_tdx2db_status)
    return parser


def main(argv: list[str] | None = None) -> int:
    _configure_stdio()
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except (
        CsvFormatError,
        FileNotFoundError,
        ValueError,
        EfinanceUnavailableError,
        FundFlowDataError,
        Tdx2dbBridgeError,
    ) as exc:
        parser.error(str(exc))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
