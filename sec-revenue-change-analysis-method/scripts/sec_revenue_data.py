#!/usr/bin/env python3
"""SEC XBRL revenue change analysis helpers.

This module fetches SEC companyfacts data and returns deterministic JSON-ready
intermediate results for an Agent to use when writing a Markdown report.
It does not generate final reports.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime
from typing import Any

import requests


DEFAULT_USER_AGENT = "SECRevenueChangeAnalysisMethod contact@example.com"
TICKER_URL = "https://www.sec.gov/files/company_tickers.json"
COMPANYFACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"
TIMEOUT_SECONDS = 20
QUARTER_RE = re.compile(r"^CY\d{4}Q[1-4]$")

METRIC_TAGS = {
    "revenue": ["RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues", "SalesRevenueNet"],
    "gross_profit": ["GrossProfit"],
    "operating_income": ["OperatingIncomeLoss"],
    "net_income": ["NetIncomeLoss"],
}

BASE_METRICS = ["revenue", "gross_profit", "operating_income", "net_income"]
PERIOD_SELECTION_LATEST_REVENUE = "revenue_available_frames"
PERIOD_SELECTION_LATEST_CONSECUTIVE_REVENUE = "latest_consecutive_revenue_available_frames"

REVENUE_STRUCTURE_SCOPE = {
    "supported": False,
    "reason": "This MVP uses SEC companyfacts standard facts only and does not parse XBRL dimensions.",
    "required_for_structure_analysis": [
        "filing-specific XBRL instance parsing",
        "axis/member dimension parsing",
        "MD&A or note disclosure parsing",
    ],
}

LIMITATIONS = [
    "该分析仅基于 SEC XBRL 财务指标。",
    "该分析不包含业务线、地区、销量、价格、MD&A、新闻或管理层解释。",
    "该分析不能确认真实业务原因，只能提供财务结构上的原因推断。",
    "该 skill 不解析 XBRL dimensions，因此不提供产品/服务、地区或业务线收入结构拆解。",
    "该分析不是投资建议。",
]


class SECRevenueDataError(ValueError):
    """Raised when SEC revenue analysis inputs are unavailable or invalid."""


def _headers(user_agent: str) -> dict[str, str]:
    if not user_agent or not user_agent.strip():
        raise SECRevenueDataError("SEC requests require a non-empty User-Agent.")
    return {"User-Agent": user_agent.strip(), "Accept-Encoding": "gzip, deflate"}


def _get_json(url: str, user_agent: str) -> dict[str, Any]:
    try:
        response = requests.get(url, headers=_headers(user_agent), timeout=TIMEOUT_SECONDS)
        response.raise_for_status()
    except requests.Timeout as exc:
        raise SECRevenueDataError(f"SEC request timed out: {url}") from exc
    except requests.HTTPError as exc:
        status = exc.response.status_code if exc.response is not None else "unknown"
        raise SECRevenueDataError(f"SEC request failed with HTTP {status}: {url}") from exc
    except requests.RequestException as exc:
        raise SECRevenueDataError(f"SEC request failed: {url}") from exc
    try:
        return response.json()
    except ValueError as exc:
        raise SECRevenueDataError(f"SEC response was not valid JSON: {url}") from exc


def _normalize_cik(cik: int | str) -> str:
    return str(cik).strip().zfill(10)


def get_cik_for_ticker(
    ticker: str, user_agent: str, ticker_json: dict[str, Any] | None = None
) -> str:
    """Return a zero-padded 10 digit CIK for a ticker."""
    if not ticker or not ticker.strip():
        raise SECRevenueDataError("Ticker is required.")
    ticker_data = ticker_json if ticker_json is not None else _get_json(TICKER_URL, user_agent)
    target = ticker.strip().upper()

    for entry in ticker_data.values():
        if str(entry.get("ticker", "")).upper() == target:
            cik = entry.get("cik_str")
            if cik is None:
                raise SECRevenueDataError(f"Ticker {target} exists but CIK is missing.")
            return _normalize_cik(cik)

    raise SECRevenueDataError(f"Ticker not found in SEC company_tickers.json: {target}")


def fetch_companyfacts(cik: str, user_agent: str) -> dict[str, Any]:
    """Fetch SEC companyfacts JSON for a zero-padded CIK."""
    normalized_cik = _normalize_cik(cik)
    return _get_json(COMPANYFACTS_URL.format(cik=normalized_cik), user_agent)


def _parse_filed(value: str | None) -> datetime:
    if not value:
        return datetime.min
    try:
        return datetime.strptime(value, "%Y-%m-%d")
    except ValueError:
        return datetime.min


def extract_quarterly_metric(companyfacts: dict[str, Any], metric_name: str) -> dict[str, Any]:
    """Extract quarterly USD facts for one supported metric.

    For duplicate metric + frame rows, the latest filed date wins.
    """
    if metric_name not in METRIC_TAGS:
        raise SECRevenueDataError(f"Unsupported metric: {metric_name}")

    us_gaap = companyfacts.get("facts", {}).get("us-gaap", {})
    by_frame: dict[str, dict[str, Any]] = {}

    for tag in METRIC_TAGS[metric_name]:
        fact = us_gaap.get(tag)
        units = fact.get("units", {}) if isinstance(fact, dict) else {}
        usd_rows = units.get("USD", [])
        if not usd_rows:
            continue

        for row in usd_rows:
            frame = row.get("frame")
            form = row.get("form")
            if not frame or not QUARTER_RE.match(frame):
                continue
            if form not in {"10-Q", "10-K"}:
                continue
            if "val" not in row:
                continue

            candidate = {
                "frame": frame,
                "value": row["val"],
                "filed": row.get("filed"),
                "form": form,
                "sec_tag": tag,
            }
            current = by_frame.get(frame)
            if current is None or _parse_filed(candidate["filed"]) > _parse_filed(current["filed"]):
                by_frame[frame] = candidate

        if by_frame:
            return by_frame

    return by_frame


def build_metric_table(companyfacts: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Build a metric table keyed by supported metric name."""
    return {
        metric_name: extract_quarterly_metric(companyfacts, metric_name)
        for metric_name in METRIC_TAGS
    }


def _sortable_frame(frame: str) -> tuple[int, int]:
    match = re.match(r"^CY(\d{4})Q([1-4])$", frame)
    if not match:
        raise SECRevenueDataError(f"Invalid quarter frame: {frame}")
    return int(match.group(1)), int(match.group(2))


def _frame_from_sort_key(year: int, quarter: int) -> str:
    return f"CY{year}Q{quarter}"


def _next_quarter(year: int, quarter: int) -> tuple[int, int]:
    if quarter == 4:
        return year + 1, 1
    return year, quarter + 1


def check_period_continuity(previous_period: str, current_period: str) -> dict[str, Any]:
    """Return whether two CY####Q# frames are consecutive quarters."""
    previous_year, previous_quarter = _sortable_frame(previous_period)
    current_year, current_quarter = _sortable_frame(current_period)
    expected_current = _next_quarter(previous_year, previous_quarter)

    if expected_current == (current_year, current_quarter):
        return {
            "period_relation": "consecutive_quarters",
            "comparison_label": "quarter_over_quarter",
            "missing_periods": [],
            "can_use_qoq_language": True,
            "caution": None,
        }

    missing_periods: list[str] = []
    probe_year, probe_quarter = expected_current
    while (probe_year, probe_quarter) < (current_year, current_quarter):
        missing_periods.append(_frame_from_sort_key(probe_year, probe_quarter))
        probe_year, probe_quarter = _next_quarter(probe_year, probe_quarter)

    return {
        "period_relation": "non_consecutive_quarters",
        "comparison_label": "available_period_to_available_period",
        "missing_periods": missing_periods,
        "can_use_qoq_language": False,
        "caution": "Selected periods are not consecutive quarters; report must not describe the change as standard QoQ/环比.",
    }


def _safe_ratio(numerator: float | int | None, denominator: float | int | None) -> float | None:
    if numerator is None or denominator in (None, 0):
        return None
    return numerator / denominator


def _numeric_or_none(value: Any) -> float | int | None:
    return value if isinstance(value, (int, float)) else None


def _warning(warning_type: str, message: str, **details: Any) -> dict[str, Any]:
    return {"type": warning_type, "message": message, **details}


def _round4(value: float | None) -> float | None:
    return None if value is None else round(value, 4)


def _pct_points(previous: float | None, current: float | None) -> float | None:
    if previous is None or current is None:
        return None
    return round((current - previous) * 100, 2)


def _select_periods(sorted_frames: list[str], period_selection_mode: str) -> tuple[str, str, str]:
    if period_selection_mode == PERIOD_SELECTION_LATEST_REVENUE:
        return sorted_frames[-2], sorted_frames[-1], PERIOD_SELECTION_LATEST_REVENUE

    if period_selection_mode == PERIOD_SELECTION_LATEST_CONSECUTIVE_REVENUE:
        for index in range(len(sorted_frames) - 1, 0, -1):
            previous_period = sorted_frames[index - 1]
            current_period = sorted_frames[index]
            if check_period_continuity(previous_period, current_period)["period_relation"] == "consecutive_quarters":
                return previous_period, current_period, PERIOD_SELECTION_LATEST_CONSECUTIVE_REVENUE
        raise SECRevenueDataError("No consecutive revenue quarterly frames are available.")

    raise SECRevenueDataError(f"Unsupported period selection mode: {period_selection_mode}")


def compute_changes(
    metric_table: dict[str, dict[str, Any]],
    period_selection_mode: str = PERIOD_SELECTION_LATEST_REVENUE,
) -> dict[str, Any]:
    """Compute raw and derived metric changes for the latest two revenue quarters."""
    revenue_rows = metric_table.get("revenue", {})
    if not revenue_rows:
        raise SECRevenueDataError("Revenue metric is missing; cannot analyze revenue change.")

    sorted_frames = sorted(revenue_rows.keys(), key=_sortable_frame)
    if len(sorted_frames) < 2:
        raise SECRevenueDataError("At least two sortable quarterly revenue frames are required.")

    previous_period, current_period, period_selection_basis = _select_periods(
        sorted_frames, period_selection_mode
    )
    period_continuity = check_period_continuity(previous_period, current_period)
    warnings: list[dict[str, Any]] = []
    if period_continuity["period_relation"] == "non_consecutive_quarters":
        warnings.append(
            _warning(
                "non_consecutive_periods",
                "Selected revenue periods are not consecutive quarters; comparison is available-period-to-available-period, not standard QoQ.",
                previous_period=previous_period,
                current_period=current_period,
                missing_periods=period_continuity["missing_periods"],
            )
        )
    raw_metrics: dict[str, Any] = {}

    for metric_name in METRIC_TAGS:
        previous_row = metric_table.get(metric_name, {}).get(previous_period)
        current_row = metric_table.get(metric_name, {}).get(current_period)
        if metric_name == "revenue" and (previous_row is None or current_row is None):
            warnings.append(
                _warning(
                    "missing_revenue_period",
                    f"Revenue is missing for required periods {previous_period} and/or {current_period}.",
                    metric=metric_name,
                    previous_period=previous_period,
                    current_period=current_period,
                )
            )
            raise SECRevenueDataError(
                f"Revenue is missing for required periods {previous_period} and/or {current_period}."
            )
        if previous_row is None or current_row is None:
            warnings.append(
                _warning(
                    "missing_supporting_metric",
                    f"{metric_name} is missing for {previous_period} and/or {current_period}; related calculations may be unavailable.",
                    metric=metric_name,
                    previous_period=previous_period,
                    current_period=current_period,
                )
            )
            raw_metrics[metric_name] = {
                "previous": previous_row["value"] if previous_row else "unavailable",
                "current": current_row["value"] if current_row else "unavailable",
                "change": "unavailable",
                "change_pct": "unavailable",
                "sec_tag": (current_row or previous_row or {}).get("sec_tag"),
                "status": "unavailable",
            }
            continue

        previous = previous_row["value"]
        current = current_row["value"]
        change = current - previous
        raw_metrics[metric_name] = {
            "previous": previous,
            "current": current,
            "change": change,
            "change_pct": _round4(_safe_ratio(change, previous)),
            "sec_tag": current_row["sec_tag"],
            "status": "available",
        }

    previous_revenue = raw_metrics["revenue"]["previous"]
    current_revenue = raw_metrics["revenue"]["current"]

    derived_metrics: dict[str, Any] = {}
    for name, metric_name in [
        ("gross_margin", "gross_profit"),
        ("operating_margin", "operating_income"),
        ("net_margin", "net_income"),
    ]:
        previous_value = _numeric_or_none(raw_metrics[metric_name]["previous"])
        current_value = _numeric_or_none(raw_metrics[metric_name]["current"])
        previous_margin = _safe_ratio(previous_value, previous_revenue)
        current_margin = _safe_ratio(current_value, current_revenue)
        change_pp = _pct_points(previous_margin, current_margin)
        derived_metrics[name] = {
            "previous": _round4(previous_margin),
            "current": _round4(current_margin),
            "change_pp": change_pp,
            "signal": classify_margin_change(change_pp) if change_pp is not None else "unavailable",
        }

    revenue_growth = raw_metrics["revenue"]["change_pct"]
    seasonality_check = _compute_seasonality_check(
        revenue_rows, current_period, raw_metrics["revenue"]["current"]
    )
    return {
        "previous_period": previous_period,
        "current_period": current_period,
        "period_selection_basis": period_selection_basis,
        "period_continuity": period_continuity,
        "raw_metrics": raw_metrics,
        "revenue_structure_scope": REVENUE_STRUCTURE_SCOPE,
        "derived_metrics": derived_metrics,
        "seasonality_check": seasonality_check,
        "classification": {
            "revenue_change_signal": classify_revenue_change(revenue_growth),
            "gross_margin_signal": derived_metrics["gross_margin"]["signal"],
            "operating_margin_signal": derived_metrics["operating_margin"]["signal"],
            "net_margin_signal": derived_metrics["net_margin"]["signal"],
        },
        "warnings": warnings,
    }


def _compute_seasonality_check(
    revenue_rows: dict[str, dict[str, Any]], current_period: str, current_revenue: float | int
) -> dict[str, Any]:
    year, quarter = _sortable_frame(current_period)
    prior_year_period = f"CY{year - 1}Q{quarter}"
    prior_year_row = revenue_rows.get(prior_year_period)
    if not prior_year_row:
        return {
            "status": "unavailable",
            "comparison_period": prior_year_period,
            "current_period": current_period,
            "current_revenue": current_revenue,
            "comparison_revenue": None,
            "yoy_revenue_growth": None,
        }

    comparison_revenue = prior_year_row["value"]
    return {
        "status": "available",
        "comparison_period": prior_year_period,
        "current_period": current_period,
        "current_revenue": current_revenue,
        "comparison_revenue": comparison_revenue,
        "yoy_revenue_growth": _round4(_safe_ratio(current_revenue - comparison_revenue, comparison_revenue)),
        "sec_tag": prior_year_row["sec_tag"],
    }


def classify_revenue_change(revenue_growth: float | None) -> str:
    if revenue_growth is None:
        return "unavailable"
    if revenue_growth > 0.05:
        return "significant_increase"
    if revenue_growth < -0.05:
        return "significant_decrease"
    return "stable"


def classify_margin_change(change_pp: float | None) -> str:
    if change_pp is None:
        return "unavailable"
    if change_pp > 2.0:
        return "improved"
    if change_pp < -2.0:
        return "declined"
    return "stable"


def _format_signed_pct(value: float | None) -> str:
    if value is None:
        return "unavailable"
    return f"{value * 100:+.2f}%"


def _format_signed_pp(value: float | None) -> str:
    if value is None:
        return "unavailable"
    return f"{value:+.2f} percentage points"


def build_analysis_hints(changes: dict[str, Any]) -> list[dict[str, Any]]:
    """Build deterministic, evidence-bound, non-final-report interpretation hints."""
    classification = changes["classification"]
    revenue_signal = classification["revenue_change_signal"]
    gross_signal = classification["gross_margin_signal"]
    operating_signal = classification["operating_margin_signal"]
    net_signal = classification["net_margin_signal"]

    revenue_growth = changes["raw_metrics"]["revenue"]["change_pct"]
    gross_pp = changes["derived_metrics"]["gross_margin"]["change_pp"]
    operating_pp = changes["derived_metrics"]["operating_margin"]["change_pp"]
    net_pp = changes["derived_metrics"]["net_margin"]["change_pp"]

    comparison_label = changes.get("period_continuity", {}).get(
        "comparison_label", "quarter_over_quarter"
    )
    comparison_text = "QoQ" if comparison_label == "quarter_over_quarter" else "available-period-to-available-period"

    hints = [
        {
            "type": "scale_change",
            "metric_name": "revenue",
            "value_change": {
                "previous": changes["raw_metrics"]["revenue"]["previous"],
                "current": changes["raw_metrics"]["revenue"]["current"],
                "change": changes["raw_metrics"]["revenue"]["change"],
                "change_pct": revenue_growth,
            },
            "evidence": f"Revenue changed by {_format_signed_pct(revenue_growth)} {comparison_text}.",
            "allowed_interpretation": {
                "significant_increase": "营收明显增长，暗示公司整体收入规模扩大。",
                "significant_decrease": "营收明显下降，暗示公司整体收入规模收缩。",
                "stable": "营收基本稳定，暗示公司整体收入规模未发生明显变化。",
            }[revenue_signal],
            "limitation": "该证据只说明整体营收规模变化，不能确认具体业务原因。",
        }
    ]

    period_continuity = changes.get("period_continuity", {})
    if period_continuity.get("period_relation") == "non_consecutive_quarters":
        hints.append(
            {
                "type": "period_continuity_caution",
                "metric_name": "revenue",
                "value_change": {
                    "previous_period": changes.get("previous_period"),
                    "current_period": changes.get("current_period"),
                    "period_relation": period_continuity.get("period_relation"),
                    "comparison_label": period_continuity.get("comparison_label"),
                    "missing_periods": period_continuity.get("missing_periods", []),
                },
                "evidence": (
                    f"Selected periods {changes.get('previous_period')} and {changes.get('current_period')} "
                    f"are not consecutive; missing periods: {period_continuity.get('missing_periods', [])}."
                ),
                "allowed_interpretation": "该变化只能解释为可用期间之间的变化，不能解释为标准 QoQ/环比。",
                "limitation": "报告禁止使用“环比”描述该变化，必须说明所选期间不连续。",
            }
        )

    hints.append(
        {
            "type": "revenue_structure_scope",
            "metric_name": "revenue",
            "value_change": changes.get("revenue_structure_scope", REVENUE_STRUCTURE_SCOPE),
            "evidence": "Revenue structure analysis is not supported by this MVP because it does not parse XBRL dimensions.",
            "allowed_interpretation": "本报告不对产品/服务、地区或业务线收入贡献进行拆解。",
            "limitation": "判断收入结构需要解析具体 filing 的 XBRL dimensions 或 MD&A/附注披露。",
        }
    )

    gross_interpretations = {
        ("significant_increase", "improved"): "营收增长质量较好，可能与高毛利产品占比提升、定价能力增强或成本改善一致。",
        ("significant_increase", "declined"): "营收增长可能来自低毛利业务、促销折扣、价格压力或成本压力。",
        ("significant_increase", "stable"): "营收变化可能主要体现为规模扩张，毛利结构未明显变化。",
        ("significant_decrease", "improved"): "营收下降但毛利率改善，可能与低毛利收入收缩、收入结构优化或成本改善一致。",
        ("significant_decrease", "declined"): "营收下降同时毛利率下降，可能同时存在需求压力、价格压力或成本压力。",
        ("significant_decrease", "stable"): "营收变化可能主要体现为规模收缩，毛利结构未明显恶化。",
        ("stable", "improved"): "营收基本稳定，但毛利率改善，可能与收入结构或成本改善一致。",
        ("stable", "declined"): "营收基本稳定，但毛利率承压，可能存在成本上升或价格压力。",
        ("stable", "stable"): "营收基本稳定，毛利率也基本稳定，暗示毛利结构未显示明显变化。",
    }
    if gross_signal != "unavailable":
        hints.append(
            {
                "type": "margin_quality",
                "metric_name": "gross_margin",
                "value_change": {
                    "previous": changes["derived_metrics"]["gross_margin"]["previous"],
                    "current": changes["derived_metrics"]["gross_margin"]["current"],
                    "change_pp": gross_pp,
                    "signal": gross_signal,
                },
                "evidence": f"Gross margin changed by {_format_signed_pp(gross_pp)}.",
                "allowed_interpretation": gross_interpretations[(revenue_signal, gross_signal)],
                "limitation": "毛利率变化只能提示毛利结构或成本压力方向，不能确认产品、价格或成本的真实驱动因素。",
            }
        )

    operating_interpretations = {
        "improved": "经营利润率改善，可能与费用效率提升或经营杠杆改善一致。",
        "declined": "经营利润率下降，可能与费用率上升或经营效率下降一致。",
        "stable": "经营利润率基本稳定，暗示费用结构未显示明显变化。",
    }
    if operating_signal != "unavailable":
        hints.append(
            {
                "type": "operating_efficiency",
                "metric_name": "operating_margin",
                "value_change": {
                    "previous": changes["derived_metrics"]["operating_margin"]["previous"],
                    "current": changes["derived_metrics"]["operating_margin"]["current"],
                    "change_pp": operating_pp,
                    "signal": operating_signal,
                },
                "evidence": f"Operating margin changed by {_format_signed_pp(operating_pp)}.",
                "allowed_interpretation": operating_interpretations[operating_signal],
                "limitation": "经营利润率变化只能提示费用效率或经营杠杆方向，不能确认费用项目的真实原因。",
            }
        )
    else:
        hints.append(
            {
                "type": "operating_efficiency",
                "metric_name": "operating_margin",
                "value_change": changes["derived_metrics"]["operating_margin"],
                "evidence": "Operating margin is unavailable for the selected current period.",
                "allowed_interpretation": "本期经营利润率不可用，不得推断经营费用效率；可以只分析毛利率和净利率。",
                "limitation": "缺少 operating_income 时，不能从该 payload 推断经营费用效率。",
            }
        )

    net_interpretations = {
        "improved": "最终利润质量可能改善。",
        "declined": "最终利润质量可能下降。",
        "stable": "最终净利表现基本稳定，暗示最终利润质量未显示明显变化。",
    }
    if net_signal != "unavailable":
        hints.append(
            {
                "type": "net_profit_quality",
                "metric_name": "net_margin",
                "value_change": {
                    "previous": changes["derived_metrics"]["net_margin"]["previous"],
                    "current": changes["derived_metrics"]["net_margin"]["current"],
                    "change_pp": net_pp,
                    "signal": net_signal,
                },
                "evidence": f"Net margin changed by {_format_signed_pp(net_pp)}.",
                "allowed_interpretation": net_interpretations[net_signal],
                "limitation": "净利率变化包含经营外因素影响，不能单独证明经营效率变化。",
            }
        )

    seasonality = changes.get("seasonality_check", {})
    hints.append(
        {
            "type": "seasonality_check",
            "metric_name": "revenue",
            "value_change": {
                "current_period": seasonality.get("current_period"),
                "comparison_period": seasonality.get("comparison_period"),
                "current_revenue": seasonality.get("current_revenue"),
                "comparison_revenue": seasonality.get("comparison_revenue"),
                "yoy_revenue_growth": seasonality.get("yoy_revenue_growth"),
                "status": seasonality.get("status"),
            },
            "evidence": (
                f"Current period revenue compared with {seasonality.get('comparison_period')} "
                f"is {_format_signed_pct(seasonality.get('yoy_revenue_growth'))}."
                if seasonality.get("status") == "available"
                else f"Prior-year same-quarter revenue for {seasonality.get('comparison_period')} is unavailable."
            ),
            "allowed_interpretation": (
                "去年同季度数据可作为季节性和基数影响提示，但这不是完整同比分析。"
                if seasonality.get("status") == "available"
                else "缺少去年同季度数据，季节性和基数影响提示不可用。"
            ),
            "limitation": "seasonality_check 仅提供季节性提示，不构成完整同比分析。",
        }
    )

    return hints


def build_evidence_pack(changes: dict[str, Any]) -> dict[str, Any]:
    """Build structured evidence for Agent-authored Markdown reports."""
    raw = changes["raw_metrics"]
    derived = changes["derived_metrics"]
    classification = changes["classification"]
    seasonality = changes["seasonality_check"]

    return {
        "primary_revenue_observation": {
            "metric_name": "revenue",
            "previous_period": changes["previous_period"],
            "current_period": changes["current_period"],
            "period_selection_basis": changes["period_selection_basis"],
            "previous": raw["revenue"]["previous"],
            "current": raw["revenue"]["current"],
            "change": raw["revenue"]["change"],
            "change_pct": raw["revenue"]["change_pct"],
            "signal": classification["revenue_change_signal"],
            "period_relation": changes["period_continuity"]["period_relation"],
            "comparison_label": changes["period_continuity"]["comparison_label"],
            "missing_periods": changes["period_continuity"]["missing_periods"],
            "interpretation_boundary": "只能说明整体营收规模变化，不能确认真实业务原因。",
        },
        "period_continuity_observation": changes["period_continuity"],
        "revenue_structure_observation": changes["revenue_structure_scope"],
        "margin_quality_observation": {
            "metric_name": "gross_margin",
            "previous": derived["gross_margin"]["previous"],
            "current": derived["gross_margin"]["current"],
            "change_pp": derived["gross_margin"]["change_pp"],
            "signal": classification["gross_margin_signal"],
            "interpretation_boundary": "毛利率只能提示毛利结构或成本压力方向，不能确认真实原因。",
        },
        "operating_efficiency_observation": {
            "metric_name": "operating_margin",
            "previous": derived["operating_margin"]["previous"],
            "current": derived["operating_margin"]["current"],
            "change_pp": derived["operating_margin"]["change_pp"],
            "signal": classification["operating_margin_signal"],
            "is_available": classification["operating_margin_signal"] != "unavailable",
            "required_report_note": (
                "本期经营利润率不可用；不得推断经营费用效率；可以只分析毛利率和净利率。"
                if classification["operating_margin_signal"] == "unavailable"
                else None
            ),
            "interpretation_boundary": "经营利润率只提示费用效率或经营杠杆方向，不能确认费用项目真实原因。",
        },
        "seasonality_observation": {
            **seasonality,
            "interpretation_boundary": "这只是季节性提示，不是完整同比分析。",
        },
    }


def prepare_analysis_payload(
    ticker: str,
    user_agent: str = DEFAULT_USER_AGENT,
    companyfacts_json: dict[str, Any] | None = None,
    ticker_json: dict[str, Any] | None = None,
    period_selection_mode: str = PERIOD_SELECTION_LATEST_REVENUE,
) -> dict[str, Any]:
    """Return a JSON-serializable dict for Agent-written Markdown analysis."""
    cik = get_cik_for_ticker(ticker, user_agent, ticker_json=ticker_json)
    companyfacts = companyfacts_json if companyfacts_json is not None else fetch_companyfacts(cik, user_agent)
    metric_table = build_metric_table(companyfacts)
    changes = compute_changes(metric_table, period_selection_mode=period_selection_mode)

    return {
        "company": {"ticker": ticker.strip().upper(), "cik": cik},
        "analysis_scope": {
            "type": "quarter_over_quarter_revenue_change_method_input",
            "source": "SEC XBRL companyfacts",
            "previous_period": changes["previous_period"],
            "current_period": changes["current_period"],
            "period_selection_basis": changes["period_selection_basis"],
            "period_relation": changes["period_continuity"]["period_relation"],
            "comparison_label": changes["period_continuity"]["comparison_label"],
            "missing_periods": changes["period_continuity"]["missing_periods"],
        },
        "raw_metrics": changes["raw_metrics"],
        "revenue_structure_scope": changes["revenue_structure_scope"],
        "derived_metrics": changes["derived_metrics"],
        "seasonality_check": changes["seasonality_check"],
        "classification": changes["classification"],
        "evidence_pack": build_evidence_pack(changes),
        "analysis_hints": build_analysis_hints(changes),
        "warnings": changes["warnings"],
        "limitations": LIMITATIONS,
    }


def _load_json_file(path: str) -> dict[str, Any]:
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")

    parser = argparse.ArgumentParser(description="Prepare SEC revenue change analysis JSON.")
    parser.add_argument("--ticker", required=True, help="SEC company ticker, e.g. AAPL")
    parser.add_argument("--user-agent", default=DEFAULT_USER_AGENT, help="SEC-compliant User-Agent header")
    parser.add_argument("--companyfacts-json", help="Optional local companyfacts JSON for offline use")
    parser.add_argument("--ticker-json", help="Optional local company_tickers JSON for offline use")
    parser.add_argument(
        "--period-selection-mode",
        choices=[PERIOD_SELECTION_LATEST_REVENUE, PERIOD_SELECTION_LATEST_CONSECUTIVE_REVENUE],
        default=PERIOD_SELECTION_LATEST_REVENUE,
        help="Select latest revenue frames or latest consecutive revenue frames.",
    )
    args = parser.parse_args(argv)

    try:
        payload = prepare_analysis_payload(
            args.ticker,
            user_agent=args.user_agent,
            companyfacts_json=_load_json_file(args.companyfacts_json) if args.companyfacts_json else None,
            ticker_json=_load_json_file(args.ticker_json) if args.ticker_json else None,
            period_selection_mode=args.period_selection_mode,
        )
    except SECRevenueDataError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
