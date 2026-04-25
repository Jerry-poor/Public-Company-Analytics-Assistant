# sec-revenue-change-analysis-method

[中文](#中文) | [English](#english)

## 中文

用于准备确定性 SEC XBRL 中间数据的 Anthropic Skill。它回答一个受限问题：给定一个美国 SEC 披露公司的 ticker，最近两个 revenue 可用季度之间的营收发生了什么变化，以及哪些财务结构证据可以作为谨慎解释的依据。

该 skill 不直接生成最终报告。它只提供 SEC 数据获取、指标标准化、派生计算、收入结构证据、季节性检查、typed warnings、`evidence_pack` 和受边界约束的 `analysis_hints`。最终 Markdown 报告必须由 Agent 基于 `templates/report_template.md` 撰写。

### 安装依赖

```bash
pip install -r requirements.txt
```

### 输入示例

```bash
python scripts/sec_revenue_data.py --ticker AAPL --user-agent "YourApp your_email@example.com"
```

SEC 要求请求带有描述性的 User-Agent。默认值为：

```text
SECRevenueChangeAnalysisMethod contact@example.com
```

不要把真实私人邮箱硬编码到 skill 中。可在运行时通过 `--user-agent` 传入合适的联系信息。

### JSON 中间结果示例

```json
{
  "company": {
    "ticker": "AAPL",
    "cik": "0000320193"
  },
  "analysis_scope": {
    "type": "quarter_over_quarter_revenue_change_method_input",
    "source": "SEC XBRL companyfacts",
    "previous_period": "CY2023Q3",
    "current_period": "CY2023Q4",
    "period_selection_basis": "revenue_available_frames",
    "period_relation": "consecutive_quarters",
    "comparison_label": "quarter_over_quarter",
    "missing_periods": []
  },
  "raw_metrics": {
    "revenue": {
      "previous": 90000000000,
      "current": 110000000000,
      "change": 20000000000,
      "change_pct": 0.2222,
      "sec_tag": "Revenues",
      "status": "available"
    }
  },
  "evidence_pack": {
    "primary_revenue_observation": {
      "metric_name": "revenue",
      "previous": 90000000000,
      "current": 110000000000,
      "change": 20000000000,
      "change_pct": 0.2222,
      "signal": "significant_increase"
    },
    "period_continuity_observation": {
      "period_relation": "consecutive_quarters",
      "comparison_label": "quarter_over_quarter",
      "missing_periods": [],
      "can_use_qoq_language": true
    }
  },
  "warnings": [],
  "limitations": [
    "该分析不是投资建议。"
  ]
}
```

实际 payload 会尽可能包含四个核心原始指标、可选产品/服务收入指标、三个利润率指标、`period_selection_basis`、`period_continuity`、`seasonality_check`、`evidence_pack` 和绑定具体证据的 `analysis_hints`。

### 期间选择规则

- 脚本先从 revenue facts 中选择最近两个可排序季度 frame。
- `previous_period` 和 `current_period` 的选择依据固定为 `revenue_available_frames`。
- `gross_profit`、`operating_income`、`net_income` 缺失时，不得改变已选定的 revenue 期间。
- supporting metrics 只在已选定的两个期间中查找。
- supporting metrics 缺失时，对应字段输出 `unavailable`，并产生 typed warning。
- 如需基于最近的连续 revenue 可用期间分析，可使用 `--period-selection-mode latest_consecutive_revenue_available_frames`。

### Warning 类型

- `missing_revenue_period`
- `missing_supporting_metric`
- `non_consecutive_periods`

### 期间连续性规则

- `CY2025Q3 -> CY2025Q4` 这类连续季度输出 `period_relation: consecutive_quarters` 和 `comparison_label: quarter_over_quarter`，报告可以使用“环比”。
- `CY2025Q2 -> CY2025Q4` 这类非连续季度输出 `period_relation: non_consecutive_quarters`、`comparison_label: available_period_to_available_period` 和 `missing_periods: ["CY2025Q3"]`。
- 非连续期间时，报告不得使用“环比”，必须说明该变化不能解释为标准 QoQ。

### Revenue tag 白名单

按顺序识别：

- `RevenueFromContractWithCustomerExcludingAssessedTax`
- `Revenues`
- `SalesRevenueNet`

### 收入结构范围

当前 MVP 使用 SEC companyfacts 中的标准 us-gaap facts，不解析 XBRL dimensions，因此不输出 `product_revenue` / `service_revenue`，也不对产品/服务、地区或业务线收入结构做拆解。

payload 会输出：

```json
"revenue_structure_scope": {
  "supported": false,
  "reason": "This MVP uses SEC companyfacts standard facts only and does not parse XBRL dimensions.",
  "required_for_structure_analysis": [
    "filing-specific XBRL instance parsing",
    "axis/member dimension parsing",
    "MD&A or note disclosure parsing"
  ]
}
```

### Markdown 报告模板

使用 `templates/report_template.md` 撰写最终 Markdown 报告。脚本不得输出最终报告，Agent 必须把 JSON 中间结果转写为固定六节 Markdown 文档。

第 4 节必须包含：

- `4.1 总量变化`
- `4.2 收入结构变化`
- `4.3 盈利质量变化`
- `4.4 季节性与基数影响`

如果 `operating_income` 缺失，报告必须说明当前经营利润率不可用，不得推断经营费用效率，可以只分析毛利率和净利率。

Agent 必须在撰写第 2 节和第 4.1 节前检查 `analysis_scope.period_relation` 或 `evidence_pack.period_continuity_observation`。如果 `period_relation` 是 `non_consecutive_quarters`，必须使用“可用期间变化”，不得使用“环比”。

### 运行测试

```bash
python -m pytest -q
```

### 运行 CLI

```bash
python scripts/sec_revenue_data.py --ticker AAPL --user-agent "YourApp your_email@example.com"
```

基于最近连续 revenue 可用期间运行：

```bash
python scripts/sec_revenue_data.py --ticker AAPL --user-agent "YourApp your_email@example.com" --period-selection-mode latest_consecutive_revenue_available_frames
```

离线 fixture 运行：

```bash
python scripts/sec_revenue_data.py --ticker AAPL --user-agent "test-agent" --ticker-json tests/fixtures/sample_company_tickers.json --companyfacts-json tests/fixtures/sample_companyfacts.json
```

### 明确限制

- skill 不直接生成最终报告。
- skill 只提供数据、`evidence_pack` 和分析提示。
- 最终 Markdown 报告由 Agent 撰写。
- 只使用 SEC 官方公开 API。
- 不解析 PDF 或 HTML。
- 不调用 OpenAI、Claude 或任何 LLM API。
- 不确认真实业务原因，只做财务结构原因推断。
- `seasonality_check` 只是季节性/基数提示，不是完整同比分析。
- 不是投资建议。

## English

Anthropic Skill for preparing deterministic SEC XBRL intermediate data. It answers one bounded question: given the ticker of a US SEC-reporting company, how did revenue change between the latest two revenue-available quarterly frames, and what financial-structure evidence can support a cautious interpretation?

This skill does not directly generate the final report. It provides SEC data retrieval, standardized metrics, derived calculations, optional revenue mix evidence, seasonality check, typed warnings, limitations, `evidence_pack`, and bounded `analysis_hints`. The final Markdown report is written by the Agent using `templates/report_template.md`.

### Install Dependencies

```bash
pip install -r requirements.txt
```

### Input Example

```bash
python scripts/sec_revenue_data.py --ticker AAPL --user-agent "YourApp your_email@example.com"
```

SEC requires a descriptive User-Agent. The default is:

```text
SECRevenueChangeAnalysisMethod contact@example.com
```

Do not hardcode a real private email into the skill. Pass an appropriate User-Agent at runtime when available.

### JSON Intermediate Result Example

```json
{
  "company": {
    "ticker": "AAPL",
    "cik": "0000320193"
  },
  "analysis_scope": {
    "type": "quarter_over_quarter_revenue_change_method_input",
    "source": "SEC XBRL companyfacts",
    "previous_period": "CY2023Q3",
    "current_period": "CY2023Q4",
    "period_selection_basis": "revenue_available_frames",
    "period_relation": "consecutive_quarters",
    "comparison_label": "quarter_over_quarter",
    "missing_periods": []
  },
  "raw_metrics": {
    "revenue": {
      "previous": 90000000000,
      "current": 110000000000,
      "change": 20000000000,
      "change_pct": 0.2222,
      "sec_tag": "Revenues",
      "status": "available"
    }
  },
  "evidence_pack": {
    "primary_revenue_observation": {
      "metric_name": "revenue",
      "previous": 90000000000,
      "current": 110000000000,
      "change": 20000000000,
      "change_pct": 0.2222,
      "signal": "significant_increase"
    },
    "period_continuity_observation": {
      "period_relation": "consecutive_quarters",
      "comparison_label": "quarter_over_quarter",
      "missing_periods": [],
      "can_use_qoq_language": true
    }
  },
  "warnings": [],
  "limitations": [
    "该分析不是投资建议。"
  ]
}
```

The actual payload includes all available core raw metrics, optional product/service revenue metrics, margin metrics, `period_selection_basis`, `period_continuity`, `seasonality_check`, `evidence_pack`, and evidence-bound `analysis_hints`.

### Period Selection

- The script first selects the latest two sortable quarterly revenue frames.
- `previous_period` and `current_period` are always selected on `revenue_available_frames`.
- Missing `gross_profit`, `operating_income`, or `net_income` must not change the selected revenue periods.
- Supporting metrics are looked up only in the selected periods.
- Missing supporting metrics are returned as `unavailable` with typed warnings.
- To analyze the latest consecutive revenue-available periods, use `--period-selection-mode latest_consecutive_revenue_available_frames`.

### Warning Types

- `missing_revenue_period`
- `missing_supporting_metric`
- `non_consecutive_periods`

### Period Continuity

- Consecutive frames such as `CY2025Q3 -> CY2025Q4` produce `period_relation: consecutive_quarters` and `comparison_label: quarter_over_quarter`; the Agent may use “QoQ” or “环比”.
- Non-consecutive frames such as `CY2025Q2 -> CY2025Q4` produce `period_relation: non_consecutive_quarters`, `comparison_label: available_period_to_available_period`, and `missing_periods: ["CY2025Q3"]`.
- When periods are non-consecutive, the report must not use “QoQ/环比” and must state that the change cannot be interpreted as standard QoQ.

### Revenue Tag Whitelist

Recognized in order:

- `RevenueFromContractWithCustomerExcludingAssessedTax`
- `Revenues`
- `SalesRevenueNet`

### Revenue Structure Scope

This MVP uses SEC companyfacts standard us-gaap facts only and does not parse XBRL dimensions. It therefore does not output `product_revenue` / `service_revenue` and does not decompose revenue by product/service, region, or business line.

The payload includes:

```json
"revenue_structure_scope": {
  "supported": false,
  "reason": "This MVP uses SEC companyfacts standard facts only and does not parse XBRL dimensions.",
  "required_for_structure_analysis": [
    "filing-specific XBRL instance parsing",
    "axis/member dimension parsing",
    "MD&A or note disclosure parsing"
  ]
}
```

### Markdown Report Template

Use `templates/report_template.md` to write the final Markdown report. The script must not produce the final report. The Agent must transform the JSON intermediate result into the fixed six-section Markdown report.

Section 4 must contain:

- `4.1 总量变化`
- `4.2 收入结构变化`
- `4.3 盈利质量变化`
- `4.4 季节性与基数影响`

If `operating_income` is missing, the report must state that current operating margin is unavailable, must not infer operating expense efficiency, and may analyze only gross margin and net margin.

The Agent must inspect `analysis_scope.period_relation` or `evidence_pack.period_continuity_observation` before writing sections 2 and 4.1. If `period_relation` is `non_consecutive_quarters`, use “available-period change” instead of “QoQ/环比”.

### Run Tests

```bash
python -m pytest -q
```

### Run CLI

```bash
python scripts/sec_revenue_data.py --ticker AAPL --user-agent "YourApp your_email@example.com"
```

Run with the latest consecutive revenue-available periods:

```bash
python scripts/sec_revenue_data.py --ticker AAPL --user-agent "YourApp your_email@example.com" --period-selection-mode latest_consecutive_revenue_available_frames
```

Offline fixture run:

```bash
python scripts/sec_revenue_data.py --ticker AAPL --user-agent "test-agent" --ticker-json tests/fixtures/sample_company_tickers.json --companyfacts-json tests/fixtures/sample_companyfacts.json
```

### Explicit Limits

- The skill does not directly generate the final report.
- The skill only provides data, `evidence_pack`, and analysis hints.
- The final Markdown report is written by the Agent.
- The skill uses only official SEC public APIs.
- The skill does not parse PDF or HTML.
- The skill does not call OpenAI, Claude, or any LLM API.
- The skill does not confirm true business causes; it only provides cautious financial-structure inference.
- `seasonality_check` is only a seasonality/base-effect prompt, not full year-over-year analysis.
- The skill is not investment advice.
