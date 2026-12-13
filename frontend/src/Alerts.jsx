import { useEffect, useState } from "react";
import { api, formatMinutes, formatNumber } from "./api.js";
import LineChart from "./LineChart.jsx";

const SORTS = [
  ["burden_mttr_min", "Burden (count × MTTR)"],
  ["total_count", "Total alerts"],
  ["latest_count", "Latest period count"],
  ["weighted_mttr_minutes", "Weighted MTTR"],
  ["high", "HIGH alerts"],
  ["alert_key", "Name"],
];
const PAGE = 25;

function useDebounced(value, ms) {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const timer = setTimeout(() => setDebounced(value), ms);
    return () => clearTimeout(timer);
  }, [value, ms]);
  return debounced;
}

function Detail({ alertKey, onClose }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  useEffect(() => {
    setData(null);
    setError("");
    api.alert(alertKey).then(setData).catch((e) => setError(e.message));
  }, [alertKey]);
  const series = data?.series ?? [];
  const points = (field) => series.map((r) => ({ x: r.period_label, y: r[field] }));
  return (
    <aside className="drawer" aria-label="Alert detail">
      <button className="close" onClick={onClose}>Close</button>
      {error && <p className="error">{error}</p>}
      {!data && !error && <p className="muted">Loading…</p>}
      {data && (
        <>
          <h3>{data.description || data.alert_key}</h3>
          <div className="charts">
            <LineChart title="Alerts per 30 days" points={points("count_per_30d")} format={(v) => formatNumber(v, 1)} />
            <LineChart title="Mean MTTR (minutes, includes MTTA)" points={points("mean_mttr_minutes")} format={(v) => formatNumber(v, 0)} />
            <LineChart title="Mean MTTA (minutes)" points={points("mean_mtta_minutes")} format={(v) => formatNumber(v, 1)} />
            <LineChart title="Burden (count × MTTR, minutes)" points={points("burden_mttr_min")} format={(v) => formatNumber(v, 0)} />
          </div>
          <table>
            <thead>
              <tr><th>Period</th>{["Count", "HIGH", "LOW", "MTTA", "MTTR"].map((h) => <th key={h} className="num">{h}</th>)}</tr>
            </thead>
            <tbody>
              {series.map((r) => (
                <tr key={r.period_label}>
                  <td>{r.period_label}</td>
                  <td className="num">{formatNumber(r.frequency_count)}</td>
                  <td className="num">{formatNumber(r.high)}</td>
                  <td className="num">{formatNumber(r.low)}</td>
                  <td className="num">{formatMinutes(r.mean_mtta_minutes)}</td>
                  <td className="num">{formatMinutes(r.mean_mttr_minutes)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="muted">A blank MTTA means it was not recorded; it is never counted as 0. Missing periods are gaps, not zeros.</p>
        </>
      )}
    </aside>
  );
}

export default function Alerts({ periods, refreshKey }) {
  const [query, setQuery] = useState("");
  const [period, setPeriod] = useState("");
  const [sort, setSort] = useState("burden_mttr_min");
  const [descending, setDescending] = useState(true);
  const [offset, setOffset] = useState(0);
  const [result, setResult] = useState({ total: 0, items: [] });
  const [error, setError] = useState("");
  const [selected, setSelected] = useState(null);
  const q = useDebounced(query, 250);

  useEffect(() => setOffset(0), [q, period, sort, descending]);
  useEffect(() => {
    api.alerts({ q, period, sort, descending, limit: PAGE, offset })
      .then((data) => { setResult(data); setError(""); })
      .catch((e) => setError(e.message));
  }, [q, period, sort, descending, offset, refreshKey]);

  const last = Math.min(offset + PAGE, result.total);
  return (
    <section>
      <div className="toolbar">
        <input type="search" placeholder="Search alerts" value={query} onChange={(e) => setQuery(e.target.value)} aria-label="Search alerts" />
        <select value={period} onChange={(e) => setPeriod(e.target.value)} aria-label="Period">
          <option value="">All periods</option>
          {periods.map((label) => <option key={label} value={label}>{label}</option>)}
        </select>
        <select value={sort} onChange={(e) => setSort(e.target.value)} aria-label="Sort by">
          {SORTS.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
        </select>
        <button onClick={() => setDescending(!descending)}>{descending ? "Descending" : "Ascending"}</button>
      </div>
      {error && <p className="error">{error}</p>}
      {result.total === 0 && !error && <p className="muted">No alerts yet. They appear after the first successful full run.</p>}
      {result.total > 0 && (
        <>
          <table>
            <thead>
              <tr>
                <th>Alert</th>
                {["Periods", "Total", "HIGH", "LOW", "Latest", "Weighted MTTR", "Burden (h)"].map((h) => <th key={h} className="num">{h}</th>)}
              </tr>
            </thead>
            <tbody>
              {result.items.map((r) => (
                <tr key={r.alert_key} className={selected === r.alert_key ? "selected" : ""} onClick={() => setSelected(r.alert_key)} tabIndex={0}
                    onKeyDown={(e) => e.key === "Enter" && setSelected(r.alert_key)}>
                  <td className="wide">{r.description || r.alert_key}</td>
                  <td className="num">{r.periods_present}/{r.periods_total}</td>
                  <td className="num">{formatNumber(r.total_count)}</td>
                  <td className="num">{formatNumber(r.high)}</td>
                  <td className="num">{formatNumber(r.low)}</td>
                  <td className="num">{formatNumber(r.latest_count)}</td>
                  <td className="num">{formatMinutes(r.weighted_mttr_minutes)}</td>
                  <td className="num">{formatNumber(r.burden_mttr_min / 60)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <div className="pager">
            <button disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE))}>Previous</button>
            <span>{offset + 1}–{last} of {formatNumber(result.total)}</span>
            <button disabled={last >= result.total} onClick={() => setOffset(offset + PAGE)}>Next</button>
          </div>
        </>
      )}
      {selected && <Detail alertKey={selected} onClose={() => setSelected(null)} />}
    </section>
  );
}
