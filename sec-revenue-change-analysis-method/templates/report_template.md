# 上市公司营收变化分析报告

## 1. 分析对象与数据来源
- 公司 ticker：`{{ company.ticker }}`
- CIK：`{{ company.cik }}`
- 数据来源：SEC XBRL companyfacts API
- 分析期间：最近两个季度（`{{ analysis_scope.previous_period }}` 至 `{{ analysis_scope.current_period }}`）
- 期间选择依据：`{{ analysis_scope.period_selection_basis }}`
- 期间关系：`{{ analysis_scope.period_relation }}`
- 比较标签：`{{ analysis_scope.comparison_label }}`
- 缺失期间：`{{ analysis_scope.missing_periods }}`

Agent 必须根据 `period_relation` 决定是否使用“环比”：
- 如果 `period_relation` 为 `consecutive_quarters`，`comparison_label` 应为 `quarter_over_quarter`，报告可以使用“环比”。
- 如果 `period_relation` 为 `non_consecutive_quarters`，`comparison_label` 应为 `available_period_to_available_period`，报告禁止使用“环比”，必须说明该变化不能解释为标准 QoQ。

Agent 必须说明期间选择以 revenue 可用季度 frame 为锚点，不得因为 `gross_profit`、`operating_income` 或 `net_income` 缺失而改变 `previous_period` / `current_period`。

## 2. 营收变化结论
- 当前季度营收：`{{ raw_metrics.revenue.current }}`
- 上一季度营收：`{{ raw_metrics.revenue.previous }}`
- 环比变化金额：`{{ raw_metrics.revenue.change }}`
- 环比变化百分比：`{{ raw_metrics.revenue.change_pct }}`
- 营收变化信号：明显增长 / 明显下降 / 基本稳定

如果 `period_relation` 为 `non_consecutive_quarters`，本节不得使用“环比变化金额”或“环比变化百分比”的表述，应改为“可用期间变化金额”和“可用期间变化百分比”，并说明缺失期间。

## 3. 财务结构证据
必须包含下列表格，并基于脚本 JSON 中间结果填入数值。

| 指标 | 上一季度 | 当前季度 | 变化 |
|---|---:|---:|---:|
| revenue | `{{ raw_metrics.revenue.previous }}` | `{{ raw_metrics.revenue.current }}` | `{{ raw_metrics.revenue.change_pct }}` |
| gross_margin | `{{ derived_metrics.gross_margin.previous }}` | `{{ derived_metrics.gross_margin.current }}` | `{{ derived_metrics.gross_margin.change_pp }} pp` |
| operating_margin | `{{ derived_metrics.operating_margin.previous }}` | `{{ derived_metrics.operating_margin.current }}` | `{{ derived_metrics.operating_margin.change_pp }} pp` |
| net_margin | `{{ derived_metrics.net_margin.previous }}` | `{{ derived_metrics.net_margin.current }}` | `{{ derived_metrics.net_margin.change_pp }} pp` |

## 4. 营收变化的可能原因
只能基于 `evidence_pack` 和 `analysis_hints` 撰写。

必须使用“可能”“暗示”“与……一致”等非确定性措辞。不得声称识别了真实业务原因，不得加入业务线、地区、销量、价格、MD&A、新闻或管理层解释。

### 4.1 总量变化
基于 `evidence_pack.primary_revenue_observation` 撰写，必须包含营收上一季度、当前季度、变化金额、变化百分比和营收变化信号。

如果 `evidence_pack.period_continuity_observation.period_relation` 为 `non_consecutive_quarters`，必须明确说明：
- previous_period 与 current_period 不是连续季度
- `missing_periods`
- 该变化不能解释为标准 QoQ
- 报告禁止使用“环比”

### 4.2 收入结构变化
当前 skill 使用 SEC companyfacts 中的标准 us-gaap fact，不解析 XBRL dimensions。因此，本报告不对产品/服务、地区或业务线收入贡献进行拆解。若需要判断营收变化来自产品、服务或地区结构，需要进一步解析具体 filing 的 XBRL dimension 或 MD&A/附注披露。

### 4.3 盈利质量变化
基于 `gross_margin`、`operating_margin`、`net_margin` 和 `evidence_pack.margin_quality_observation`、`evidence_pack.operating_efficiency_observation` 撰写。

如果 `operating_income` 缺失，必须明确：
- 本期经营利润率不可用
- 不得推断经营费用效率
- 可以只分析毛利率和净利率

如果任一 supporting metric 在选定期间缺失，必须将该指标写为 unavailable，并引用 `warnings` 中 `missing_supporting_metric` 类型的 warning。

### 4.4 季节性与基数影响
基于 `evidence_pack.seasonality_observation` 撰写。

如果去年同季度可用，可以说明 `yoy_revenue_growth` 作为季节性和基数影响提示。必须明确这只是季节性提示，不是完整同比分析。

## 5. 结论
用 3 到 5 句话总结：
- 营收变化方向
- 毛利率信号
- 经营利润率信号
- 对营收变化原因的谨慎解释

## 6. 局限性
- 仅基于 SEC XBRL 财务指标。
- 不包含业务线、地区、销量、价格、MD&A、新闻或管理层解释。
- 不能确认真实业务原因。
- 不是投资建议。
