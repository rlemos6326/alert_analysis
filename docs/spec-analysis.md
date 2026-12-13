# Alert analysis spec: analysis

Detailed spec for sections 6, 7 and 8. `CLAUDE.md` is the entry point. Section numbers are global across `CLAUDE.md` and the files in `docs/`, so "section 5" or "8.2" always means the same thing.

## 6. Analysis: "Alert Frequency & Response"

### 6.1 Definitions
- **Weighted MTTA** for a period = `sum(count * mtta) / sum(count)` over alerts with non-null MTTA. Same for MTTR. Never use the plain average of per-alert means for portfolio-level figures. If shown, label it "unweighted mean of alert means".
- **Burden (alert-minutes)** = `count * mean_time`. Because mean times count equals total time, this is the total minutes spent waiting for acknowledgement (`burden_mtta_min`) or repairing (`burden_mttr_min`). `burden_total_min` is their sum.
- **Pareto**: sort descending, compute cumulative share, report how many alerts account for 50% and 80% of total alerts and of burden.
- **End-to-end time to resolve** = `mttr` (confirmed: MTTR already includes MTTA), measured from alert creation to resolution. Repair-only time = `mttr - mtta`. The weighted portfolio value is the weighted MTTR.
- **Acknowledgement share** = `mtta / mttr`: the fraction of an alert's lifecycle spent waiting for a human to pick it up.

### 6.2 Required rankings
Top N (default 10, configurable). MTTA and MTTR rankings require `count >= min_count_for_ranking` (default 3) so single incidents do not dominate. Low-sample alerts go in an appendix table.
- Most frequently recurring alerts: count, share of total, cumulative share.
- Highest MTTA, by mean and by burden.
- Highest MTTR, by mean and by burden.
- Longest end-to-end time to resolve (= MTTR), by mean and by burden.
- Explain the difference in the report: mean time says how bad each occurrence is; burden says how much the alert costs overall. Fix priority usually follows burden.

### 6.3 Classification
Quadrants on frequency versus MTTR (cut at the median or a configured percentile of alerts above the min count):

| Quadrant | Reading | Typical direction |
|---|---|---|
| Frequent and slow | Top priority | Root cause, permanent fix, automation |
| Frequent and fast | Noise candidate | Tune, dedupe, suppress, auto-remediate |
| Rare and slow | Needs preparation | Runbook, ownership, better diagnostics |
| Rare and fast | Leave alone | None |

Response profile (MTTA versus MTTR):
- High MTTA, low MTTR: the gap is between detection and a human (routing, paging, ownership, alert fatigue).
- Low MTTA, high MTTR: repair is complex (runbooks, tooling, access, automation).
- Both high: unclear ownership or severity, or under-resourced.
- Read the profile quickly with the acknowledgement share: a high share means most of the lifecycle is waiting for a human (focus on paging, routing, ownership); a low share means most of it is repair work (focus on runbooks, tooling, automation).

### 6.4 Other statistics
Total alerts and distinct alerts; top-10 share; concentration (HHI or Gini); long-tail size (alerts with count <= 2); weighted MTTA/MTTR; p50/p90/p95 of per-alert means (label clearly as "distribution of alert means, not incident times"); alerts exceeding targets (when configured).

**Limitation to state in every report:** only means are available. Medians and percentiles of incident times cannot be computed, and a few long incidents can inflate a mean.

## 7. Analysis: "Alert Breakdown"

- Totals for HIGH, LOW and Total, plus HIGH share.
- Top N alerts by HIGH and by LOW, each with a Pareto.
- Severity mix per alert: `high_only`, `low_only`, `mixed`. Flag mixed alerts where the minority severity is at least `severity_mix_min_share` (default 20%) and the count is at least the min count. Frame as a hypothesis: possibly inconsistent severity assignment.
- Frequent HIGH alerts are the most costly noise, because they page people. Call them out.
- Reconcile with Sheet 1 (section 5) and join the two for combined views, for example whether HIGH-heavy alerts are acknowledged faster (Spearman rank correlation, reported as an observation with caveats).

## 8. Cross-period analysis (the most important part)

With a single period, skip this section and state "needs at least N periods" in the report. Do not fabricate trends.

### 8.1 Scoreboard
KPIs per period: total alerts (and per 30 days), HIGH, LOW, HIGH share, distinct alerts, weighted MTTA, weighted MTTR, weighted end-to-end time (MTTA + MTTR), acknowledgement share, top-10 share. Show the change versus the previous period, versus the same period last year (when available) and versus the first period (baseline). For all of these lower is better, so label each change improving, worsening or flat.

### 8.2 Per-alert movement
For the latest period versus the previous one, and versus the baseline: change in `count_per_30d` (absolute and %), change in MTTA, change in MTTR, change in end-to-end time, and a status:
`New`, `Resolved` (disappeared), `Improving`, `Worsening`, `Stable`, `Insufficient data`.
Guard against noisy percentages on tiny bases: require both `abs change >= min_abs_change_per_30d` and `relative change >= min_rel_change`. Report **wins** and **regressions** as separate lists. Also report HIGH and LOW movement per alert.

### 8.3 Decomposition: why did the totals move?
- **Count**: `delta_total = sum(new) + sum(disappeared) + sum(increases) + sum(decreases)`, shown as a table and a waterfall chart.
- **Weighted MTTA, MTTR and end-to-end time (= MTTR)**: split the change into a rate effect (the same alerts getting faster or slower) and a mix effect (a shift in which alerts dominate). With `w` = the alert's share of period count and `m` = its mean time (subscripts 0 for the earlier period, 1 for the later one):
  - `rate = sum(w0 * (m1 - m0))`
  - `mix  = sum((w1 - w0) * m1)`
  - `rate + mix == M1 - M0` exactly. Unit-test this identity.
  - For a new alert set `m0 := m1`; for a disappeared alert set `m1 := m0`. Their whole contribution then lands in the mix effect.

### 8.4 Trends
- Direction needs at least `min_periods_for_direction` (3) points. A trend claim with a p-value needs at least `min_periods_for_trend_test` (6). Otherwise label "insufficient data".
- Per alert, and for portfolio totals: Theil-Sen slope (median of pairwise slopes, via numpy or `TheilSenRegressor`) of `count_per_30d`, MTTA, MTTR and end-to-end time over time, plus Kendall tau (`scipy.stats.kendalltau`). Express slope as a % of the series mean per period. Classify as rising, falling or flat.
- Chronic offenders: alerts present in at least X% of periods and in the top N in at least Y% of them.
- Seasonality: do not claim any with fewer than two full cycles. Compare year over year only when the data exists.
- Optional step-change detection: flag a period after which the mean shifts and stays shifted. Useful together with interventions (8.6).

### 8.5 Anomalies
- **Univariate**, per alert and per metric (`count_per_30d`, MTTA, MTTR, end-to-end time), and for portfolio totals: robust z = `0.6745 * (x - median(history)) / MAD(history)`, where history is **prior periods only**. Flag `|z| >= robust_z_threshold` (default 3.5) together with the absolute and relative change guard from 8.2. Needs at least `min_history_periods` (4) prior points. If MAD is 0, fall back to the relative-change rule. With less history, report "insufficient history".
- **Multivariate** (optional ML, section 9): IsolationForest on standardized `[log1p(count_per_30d), mtta, mttr, high_share]`. Run only with at least 50 alert-period rows, fixed `random_state`. Report separately as "unusual combinations".
- New and disappeared alerts are **events**, not anomalies.
- Multiple comparisons: with hundreds of alerts, some will flag by chance. Rank flags by burden and cap the list at `top_k`.

### 8.6 Interventions (optional)
Read an optional `interventions.csv` from the input folder, never from the project (`date, alert_description or ALL, action, owner`). Annotate charts, and show before/after for the affected alert. Add a caveat to the report: alerts chosen for being the worst tend to improve anyway (regression to the mean), so label before/after as indicative, not proof.

## Appendix A. Config defaults

Referenced from section 14. Every threshold and every layout override lives in `config/config.yaml`; nothing is hard-coded. The numbers are starting points, not truths.

```yaml
top_n: 10
min_count_for_ranking: 3
pareto_levels: [0.5, 0.8]
quadrant_cut: median            # or a percentile such as p75
min_abs_change_per_30d: 3
min_rel_change: 0.25
robust_z_threshold: 3.5
min_history_periods: 4
min_periods_for_direction: 3
min_periods_for_trend_test: 6
prefer_granularity: finest      # finest | coarsest
severity_mix_min_share: 0.2
top_k_flags: 20
targets: {mtta_minutes: null, mttr_minutes: null}   # unset until the user provides them
priority_weights: {burden: 0.4, high_volume: 0.25, persistence: 0.2, trend: 0.15}
isolation_forest: {min_rows: 50, contamination: 0.05}

# Layout overrides (section 19.2). Leave null or empty unless `inspect` says automatic matching failed.
sheet_names: {frequency: null, breakdown: null}       # exact sheet names
header_row: {frequency: null, breakdown: null}        # 1-based row number; null = detect
column_aliases: {}                                    # canonical column name -> list of accepted header texts
file_prefix: operational_incident_report              # input file name prefix (4.2)
fiscal_year_start_month: 1                            # 1 = calendar quarters
duration_unit: minutes                                # unit of the MTTA/MTTR numbers: minutes | seconds | hours
```
