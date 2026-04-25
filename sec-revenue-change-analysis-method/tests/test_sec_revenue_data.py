import json
from pathlib import Path

import pytest

from scripts.sec_revenue_data import (
    PERIOD_SELECTION_LATEST_CONSECUTIVE_REVENUE,
    SECRevenueDataError,
    build_analysis_hints,
    build_metric_table,
    check_period_continuity,
    classify_margin_change,
    compute_changes,
    get_cik_for_ticker,
    prepare_analysis_payload,
)


FIXTURES = Path(__file__).parent / "fixtures"


def load_fixture(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def warning_types(warnings):
    return [warning["type"] for warning in warnings]


def test_ticker_to_cik_mapping_success():
    ticker_json = load_fixture("sample_company_tickers.json")
    assert get_cik_for_ticker("aapl", "test-agent", ticker_json=ticker_json) == "0000320193"


def test_ticker_not_found_raises_error():
    ticker_json = load_fixture("sample_company_tickers.json")
    with pytest.raises(SECRevenueDataError, match="Ticker not found"):
        get_cik_for_ticker("NOPE", "test-agent", ticker_json=ticker_json)


def test_extract_recent_two_quarters_revenue_and_duplicate_latest_filed():
    companyfacts = load_fixture("sample_companyfacts.json")
    table = build_metric_table(companyfacts)
    changes = compute_changes(table)

    assert changes["previous_period"] == "CY2023Q3"
    assert changes["current_period"] == "CY2023Q4"
    assert changes["period_selection_basis"] == "revenue_available_frames"
    assert changes["raw_metrics"]["revenue"]["previous"] == 90000000000
    assert changes["raw_metrics"]["revenue"]["current"] == 110000000000


def test_revenue_growth_calculation_correct():
    changes = compute_changes(build_metric_table(load_fixture("sample_companyfacts.json")))
    assert changes["raw_metrics"]["revenue"]["change"] == 20000000000
    assert changes["raw_metrics"]["revenue"]["change_pct"] == 0.2222


def test_margin_calculations_correct():
    changes = compute_changes(build_metric_table(load_fixture("sample_companyfacts.json")))
    assert changes["derived_metrics"]["gross_margin"]["previous"] == 0.4
    assert changes["derived_metrics"]["gross_margin"]["current"] == 0.4545
    assert changes["derived_metrics"]["gross_margin"]["change_pp"] == 5.45
    assert changes["derived_metrics"]["operating_margin"]["previous"] == 0.2
    assert changes["derived_metrics"]["operating_margin"]["current"] == 0.25
    assert changes["derived_metrics"]["operating_margin"]["change_pp"] == 5.0
    assert changes["derived_metrics"]["net_margin"]["previous"] == 0.16
    assert changes["derived_metrics"]["net_margin"]["current"] == 0.23
    assert changes["derived_metrics"]["net_margin"]["change_pp"] == 7.0


def test_period_continuity_consecutive_quarters():
    result = check_period_continuity("CY2025Q3", "CY2025Q4")

    assert result["period_relation"] == "consecutive_quarters"
    assert result["comparison_label"] == "quarter_over_quarter"
    assert result["missing_periods"] == []
    assert result["can_use_qoq_language"] is True


def test_period_continuity_non_consecutive_quarters():
    result = check_period_continuity("CY2025Q2", "CY2025Q4")

    assert result["period_relation"] == "non_consecutive_quarters"
    assert result["comparison_label"] == "available_period_to_available_period"
    assert result["missing_periods"] == ["CY2025Q3"]
    assert result["can_use_qoq_language"] is False


def make_changes(revenue_signal, gross_signal):
    return {
        "raw_metrics": {"revenue": {"previous": 100, "current": 110, "change": 10, "change_pct": 0.10}},
        "revenue_structure_scope": {"supported": False},
        "previous_period": "CY2025Q3",
        "current_period": "CY2025Q4",
        "period_continuity": check_period_continuity("CY2025Q3", "CY2025Q4"),
        "derived_metrics": {
            "gross_margin": {"previous": 0.4, "current": 0.43, "change_pp": 3.0},
            "operating_margin": {"previous": 0.2, "current": 0.2, "change_pp": 0.0},
            "net_margin": {"previous": 0.1, "current": 0.1, "change_pp": 0.0},
        },
        "seasonality_check": {"status": "unavailable", "comparison_period": "CY2022Q4"},
        "classification": {
            "revenue_change_signal": revenue_signal,
            "gross_margin_signal": gross_signal,
            "operating_margin_signal": "stable",
            "net_margin_signal": "stable",
        },
    }


def margin_hint_text(changes):
    return [h for h in build_analysis_hints(changes) if h["type"] == "margin_quality"][0][
        "allowed_interpretation"
    ]


def test_revenue_up_gross_margin_up_hint():
    text = margin_hint_text(make_changes("significant_increase", "improved"))
    assert "营收增长质量较好" in text
    assert "可能" in text or "一致" in text


def test_revenue_up_gross_margin_down_hint():
    text = margin_hint_text(make_changes("significant_increase", "declined"))
    assert "低毛利业务" in text
    assert "可能" in text


def test_revenue_down_gross_margin_down_hint():
    text = margin_hint_text(make_changes("significant_decrease", "declined"))
    assert "营收下降同时毛利率下降" in text
    assert "可能" in text


def test_revenue_stable_gross_margin_stable_hint():
    text = margin_hint_text(make_changes("stable", "stable"))
    assert "基本稳定" in text
    assert "暗示" in text


def test_non_consecutive_period_analysis_hints_include_caution():
    changes = make_changes("significant_increase", "stable")
    changes["previous_period"] = "CY2025Q2"
    changes["current_period"] = "CY2025Q4"
    changes["period_continuity"] = check_period_continuity("CY2025Q2", "CY2025Q4")

    hints = build_analysis_hints(changes)

    caution = [h for h in hints if h["type"] == "period_continuity_caution"]
    assert caution
    assert caution[0]["value_change"]["missing_periods"] == ["CY2025Q3"]
    assert "不能解释为标准 QoQ/环比" in caution[0]["allowed_interpretation"]


def test_non_consecutive_period_warning_is_typed():
    companyfacts = load_fixture("sample_companyfacts.json")
    revenue_rows = companyfacts["facts"]["us-gaap"]["Revenues"]["units"]["USD"]
    companyfacts["facts"]["us-gaap"]["Revenues"]["units"]["USD"] = [
        row for row in revenue_rows if row.get("frame") != "CY2023Q3"
    ]
    companyfacts["facts"]["us-gaap"]["Revenues"]["units"]["USD"].append(
        {"form": "10-Q", "frame": "CY2023Q1", "filed": "2023-05-01", "val": 70000000000}
    )

    changes = compute_changes(build_metric_table(companyfacts))

    assert changes["previous_period"] == "CY2023Q2"
    assert changes["current_period"] == "CY2023Q4"
    assert "non_consecutive_periods" in warning_types(changes["warnings"])
    warning = [item for item in changes["warnings"] if item["type"] == "non_consecutive_periods"][0]
    assert warning["missing_periods"] == ["CY2023Q3"]


def test_latest_consecutive_period_selection_mode_uses_available_consecutive_pair():
    companyfacts = load_fixture("sample_companyfacts.json")
    revenue_rows = companyfacts["facts"]["us-gaap"]["Revenues"]["units"]["USD"]
    companyfacts["facts"]["us-gaap"]["Revenues"]["units"]["USD"] = [
        row for row in revenue_rows if row.get("frame") != "CY2023Q3"
    ]
    companyfacts["facts"]["us-gaap"]["Revenues"]["units"]["USD"].append(
        {"form": "10-Q", "frame": "CY2023Q1", "filed": "2023-05-01", "val": 70000000000}
    )

    changes = compute_changes(
        build_metric_table(companyfacts),
        period_selection_mode=PERIOD_SELECTION_LATEST_CONSECUTIVE_REVENUE,
    )

    assert changes["previous_period"] == "CY2023Q1"
    assert changes["current_period"] == "CY2023Q2"
    assert changes["period_selection_basis"] == "latest_consecutive_revenue_available_frames"
    assert changes["period_continuity"]["period_relation"] == "consecutive_quarters"
    assert "non_consecutive_periods" not in warning_types(changes["warnings"])


def test_revenue_missing_raises_error():
    companyfacts = load_fixture("sample_companyfacts.json")
    del companyfacts["facts"]["us-gaap"]["Revenues"]
    with pytest.raises(SECRevenueDataError, match="Revenue metric is missing"):
        compute_changes(build_metric_table(companyfacts))


def test_revenue_from_contract_with_customer_tag_supported():
    companyfacts = load_fixture("sample_companyfacts.json")
    us_gaap = companyfacts["facts"]["us-gaap"]
    us_gaap["RevenueFromContractWithCustomerExcludingAssessedTax"] = us_gaap.pop("Revenues")
    table = build_metric_table(companyfacts)
    changes = compute_changes(table)
    assert changes["raw_metrics"]["revenue"]["sec_tag"] == (
        "RevenueFromContractWithCustomerExcludingAssessedTax"
    )
    assert changes["current_period"] == "CY2023Q4"


def test_revenue_structure_scope_is_not_supported():
    changes = compute_changes(build_metric_table(load_fixture("sample_companyfacts.json")))

    assert changes["revenue_structure_scope"]["supported"] is False
    assert "does not parse XBRL dimensions" in changes["revenue_structure_scope"]["reason"]
    assert "filing-specific XBRL instance parsing" in changes["revenue_structure_scope"][
        "required_for_structure_analysis"
    ]
    assert not any(
        warning["message"] == "Revenue component tags are unavailable for this company or period."
        for warning in changes["warnings"]
    )


def test_revenue_available_frame_selection_does_not_skip_missing_operating_income():
    companyfacts = load_fixture("sample_companyfacts.json")
    us_gaap = companyfacts["facts"]["us-gaap"]
    us_gaap["Revenues"]["units"]["USD"].extend(
        [
            {"form": "10-Q", "frame": "CY2025Q2", "filed": "2025-08-01", "val": 100},
            {"form": "10-Q", "frame": "CY2025Q3", "filed": "2025-11-01", "val": 110},
            {"form": "10-K", "frame": "CY2025Q4", "filed": "2026-02-01", "val": 140},
        ]
    )
    us_gaap["GrossProfit"]["units"]["USD"].extend(
        [
            {"form": "10-Q", "frame": "CY2025Q3", "filed": "2025-11-01", "val": 44},
            {"form": "10-K", "frame": "CY2025Q4", "filed": "2026-02-01", "val": 70},
        ]
    )
    us_gaap["OperatingIncomeLoss"]["units"]["USD"].extend(
        [
            {"form": "10-Q", "frame": "CY2025Q2", "filed": "2025-08-01", "val": 30},
            {"form": "10-K", "frame": "CY2025Q4", "filed": "2026-02-01", "val": 50},
        ]
    )
    us_gaap["NetIncomeLoss"]["units"]["USD"].extend(
        [
            {"form": "10-Q", "frame": "CY2025Q3", "filed": "2025-11-01", "val": 22},
            {"form": "10-K", "frame": "CY2025Q4", "filed": "2026-02-01", "val": 42},
        ]
    )

    changes = compute_changes(build_metric_table(companyfacts))

    assert changes["previous_period"] == "CY2025Q3"
    assert changes["current_period"] == "CY2025Q4"
    assert changes["period_selection_basis"] == "revenue_available_frames"
    assert changes["raw_metrics"]["operating_income"]["previous"] == "unavailable"
    assert changes["raw_metrics"]["operating_income"]["change"] == "unavailable"
    assert changes["derived_metrics"]["operating_margin"]["previous"] is None
    assert changes["derived_metrics"]["operating_margin"]["signal"] == "unavailable"
    assert "missing_supporting_metric" in warning_types(changes["warnings"])


def test_seasonality_check_finds_prior_year_same_quarter():
    changes = compute_changes(build_metric_table(load_fixture("sample_companyfacts.json")))

    assert changes["seasonality_check"]["status"] == "available"
    assert changes["seasonality_check"]["comparison_period"] == "CY2022Q4"
    assert changes["seasonality_check"]["comparison_revenue"] == 95000000000
    assert changes["seasonality_check"]["yoy_revenue_growth"] == 0.1579


def test_non_usd_unit_ignored():
    companyfacts = load_fixture("sample_companyfacts.json")
    table = build_metric_table(companyfacts)
    assert "CY2024Q1" not in table["revenue"]


def test_duplicate_frame_selects_latest_filed_date():
    table = build_metric_table(load_fixture("sample_companyfacts.json"))
    assert table["revenue"]["CY2023Q3"]["value"] == 90000000000
    assert table["revenue"]["CY2023Q3"]["filed"] == "2023-11-03"


def test_prepare_analysis_payload_json_serializable_and_no_final_report_fields():
    payload = prepare_analysis_payload(
        "AAPL",
        user_agent="test-agent",
        companyfacts_json=load_fixture("sample_companyfacts.json"),
        ticker_json=load_fixture("sample_company_tickers.json"),
    )
    json.dumps(payload, ensure_ascii=False)
    forbidden = {"final_report", "markdown", "report_text"}
    assert forbidden.isdisjoint(payload.keys())
    assert payload["analysis_scope"]["period_selection_basis"] == "revenue_available_frames"


def test_evidence_pack_exists_and_contains_concrete_values():
    payload = prepare_analysis_payload(
        "AAPL",
        user_agent="test-agent",
        companyfacts_json=load_fixture("sample_companyfacts.json"),
        ticker_json=load_fixture("sample_company_tickers.json"),
    )

    evidence = payload["evidence_pack"]
    assert evidence["primary_revenue_observation"]["current"] == 110000000000
    assert evidence["primary_revenue_observation"]["period_selection_basis"] == "revenue_available_frames"
    assert evidence["primary_revenue_observation"]["change_pct"] == 0.2222
    assert evidence["period_continuity_observation"]["period_relation"] == "consecutive_quarters"
    assert evidence["revenue_structure_observation"]["supported"] is False
    assert evidence["seasonality_observation"]["yoy_revenue_growth"] == 0.1579


def test_limitations_exist_and_include_not_investment_advice():
    payload = prepare_analysis_payload(
        "AAPL",
        user_agent="test-agent",
        companyfacts_json=load_fixture("sample_companyfacts.json"),
        ticker_json=load_fixture("sample_company_tickers.json"),
    )
    assert payload["limitations"]
    assert any("不是投资建议" in item for item in payload["limitations"])


def test_report_template_exists_and_contains_fixed_six_headings():
    template = Path(__file__).parents[1] / "templates" / "report_template.md"
    text = template.read_text(encoding="utf-8")
    headings = [
        "# 上市公司营收变化分析报告",
        "## 1. 分析对象与数据来源",
        "## 2. 营收变化结论",
        "## 3. 财务结构证据",
        "## 4. 营收变化的可能原因",
        "## 5. 结论",
        "## 6. 局限性",
        "### 4.1 总量变化",
        "### 4.2 收入结构变化",
        "### 4.3 盈利质量变化",
        "### 4.4 季节性与基数影响",
        "period_relation",
        "comparison_label",
        "如果 `period_relation` 为 `consecutive_quarters`",
        "如果 `period_relation` 为 `non_consecutive_quarters`",
        "禁止使用“环比”",
        "不解析 XBRL dimensions",
    ]
    for heading in headings:
        assert heading in text


def test_revenue_fallback_sales_revenue_net_supported():
    companyfacts = load_fixture("sample_companyfacts.json")
    us_gaap = companyfacts["facts"]["us-gaap"]
    us_gaap["SalesRevenueNet"] = us_gaap.pop("Revenues")
    table = build_metric_table(companyfacts)
    changes = compute_changes(table)
    assert changes["raw_metrics"]["revenue"]["sec_tag"] == "SalesRevenueNet"


def test_margin_change_classification_thresholds():
    assert classify_margin_change(2.01) == "improved"
    assert classify_margin_change(-2.01) == "declined"
    assert classify_margin_change(2.0) == "stable"
