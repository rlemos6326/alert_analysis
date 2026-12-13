# Alert analysis spec: ML scope, recommendations, charts and outputs

Detailed spec for sections 9 to 12. `CLAUDE.md` is the entry point. Section numbers are global across `CLAUDE.md` and the files in `docs/`, so "section 5" or "8.2" always means the same thing.

## 9. Where ML is (and is not) used

Data is small: tens to hundreds of alerts across a handful of periods. Prefer simple, explainable statistics. Every ML output needs a non-ML fallback and a plain-language explanation.

1. **Alert families**: cluster descriptions with TF-IDF (word and character n-grams), then agglomerative or KMeans, with k chosen by silhouette within configured bounds and `random_state=42`. Only when there are at least 30 distinct alerts; otherwise use keyword families from `config/families.yaml`. Write `alert_families.csv` for human review and allow overrides. Use families to roll up counts, MTTA, MTTR and trends (for example "disk-space alerts are 22% of volume and rising").
2. **Multivariate anomaly detection**: IsolationForest, see 8.5.
3. **Forecast (stretch)**: only with at least 8 periods. Next-period count for the total and top alerts. Compare naive last value, moving average and Theil-Sen trend with time-ordered validation (rolling origin or `TimeSeriesSplit`, never a random split). If nothing beats the naive baseline, report the naive forecast. Show an interval and label it indicative.
4. **Priority score** (not ML, fully transparent): composite of rank-normalized burden, HIGH volume, persistence and trend, with weights in config. Always show each component so the reader sees why an alert ranks where it does.

No deep learning, no external APIs or LLMs, no black-box models.

## 10. Recommendations engine

Rule-based and deterministic. Each recommendation contains: the alert or family, the pattern detected, the evidence (numbers), suggested actions, the what-if impact and a confidence level (High, Medium or Low, based on sample size and number of periods). Use wording like "suggests" and "is consistent with". Never assert a cause.

| Pattern | Suggested actions |
|---|---|
| Frequent, fast ack, fast fix (noise) | Tune thresholds or duration, add hysteresis, dedupe or group, rate-limit, suppress during maintenance, auto-remediate, downgrade HIGH to LOW or route to a ticket instead of a page |
| Frequent and slow | Root-cause analysis and a permanent fix, automation, capacity work |
| High MTTA | Review paging and escalation policy, on-call coverage and time zones, notification channel, routing to the right owner, alert fatigue, auto-acknowledge where safe, make severity match urgency |
| High MTTR | Write or improve the runbook, enrich the alert payload (dashboards, logs, recent changes), self-healing, access and permissions, document dependencies, post-incident review |
| Mixed severity | Standardize severity definitions for that alert |
| Rising trend | Check recent deploys and changes; compare with interventions |
| New alert | Confirm ownership and a runbook exist |
| Chronic offender | Escalate to problem management; stop re-tuning |
| Long tail of single-occurrence alerts | Review whether they are needed; consolidate or remove |

**What-if** figures are arithmetic, not predictions, for example: "if the top 5 alerts by volume fell by 50%, total volume would drop by X% (Y alerts per 30 days)" and "if the top burden alerts' MTTR matched the median, weighted MTTR would fall from A to B minutes".

## 11. Visualizations

matplotlib, PNG at 150 dpi in `<out>/charts/`, also embedded in the HTML report.

**Standards**
- The title states the finding ("Five alerts cause 62% of volume"). Subtitle or caption gives N and the period range.
- Axis labels carry units (minutes, alerts per 30 days).
- Sort bars; use horizontal bars for long alert names, truncate labels to 50 characters (full text goes in tables).
- Chronological period order, always.
- Colorblind-safe palette; the same color for the same alert across charts; fixed colors for HIGH and LOW.
- Direct labels where possible; log scale for heavy-tailed data; no pie charts, no 3D.
- Mark low-sample points (hatching or marker).
- If a chart cannot be drawn (too few periods), skip it and say why in the report. No empty charts.

**Latest-period charts**
1. Pareto of alert counts
2. Top-N bar: frequency
3. Top-N bar: MTTA (mean)
4. Top-N bar: MTTR (mean)
5. Stacked horizontal bar: burden of the top N, split into acknowledge (MTTA) and repair (MTTR) parts; the full bar is the end-to-end burden
6. Scatter: frequency versus MTTR, bubble size = burden, quadrant lines
7. Scatter: MTTA versus MTTR
8. Stacked bar: HIGH versus LOW for the top N alerts
9. Histogram: HIGH share across alerts

**Cross-period charts**
10. KPI trend lines: total alerts per 30 days (HIGH and LOW stacked), weighted MTTA and MTTR stacked (the stack is end-to-end time)
11. Heatmap: alert (top 20) by period, color = `count_per_30d`
12. Small multiples for the top 6 alerts: count, MTTA, MTTR
13. Rank (bump) chart for the top 10
14. Waterfall: count change decomposition
15. Bars: rate effect versus mix effect for MTTA and MTTR
16. Anomaly chart: series with flagged points and a median plus or minus k MAD band
17. Severity share over time
18. Diverging bar: wins versus regressions
19. Optional: forecast

## 12. Outputs

```bash
python -m alert_analysis run --input "$ALERT_DATA" --out "$ALERT_OUT/<run_name>"
```

Produces in `<out>/<run_name>/` (outside the project folder, section 20):
- `summary.md`: the written insights (order below)
- `report.html`: self-contained (images embedded as base64, inline CSS, no external scripts, fonts, stylesheets or images), same content with charts
- `results.xlsx`: one sheet per table (rankings, scoreboard, movement, trends, anomalies, recommendations, data quality); bold headers, frozen panes, auto column width, sensible number formats
- `panel.csv`, `charts/*.png`, `run_log.txt`, `config_used.yaml` (so any run can be reproduced)
- `run_log.txt` must follow the privacy rules in 19.3: no alert text or cell values. `inspect`, `diagnose` and `selftest` are specified in section 19.

**`summary.md` order**
1. Headline (at most 5 bullets): KPI changes, biggest win, biggest regression, top priority
2. Scoreboard table
3. What improved and what got worse
4. Most frequent alerts
5. Highest MTTA
6. Highest MTTR and longest end-to-end time
7. Burden and Pareto: where effort pays off
8. HIGH and LOW analysis
9. Trends and patterns
10. Anomalies and events
11. Prioritized recommendations (top 10, each with its evidence)
12. Data quality and caveats

**Insight format**: one-sentence claim, the numbers, the "so what", and confidence. Every number in the narrative must come from a computed table via f-strings, never typed by hand. No causal claims.

## 12.1 Two-period comparison dashboard

`python -m alert_analysis compare --input <dir> --a <label> --b <label> --out <dir>` compares two non-overlapping periods and writes `dashboard.html` (self-contained, same rules as `report.html`), `dashboard.pdf`, `dashboard.xlsx` and `charts/`. It reuses scoreboard, movement, decomposition and priority; counts are per 30 days; every narrative number comes from a computed table; no causal claims. Same privacy rules as section 20.
