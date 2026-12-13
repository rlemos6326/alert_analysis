import { useEffect, useState } from "react";
import { api, formatTime, reportUrl } from "./api.js";

const VIEWS = [
  ["compare", "Compare dashboard"],
  ["run", "Full report"],
  ["patterns", "Patterns"],
];

export default function Dashboard({ runs }) {
  const [view, setView] = useState(null);
  const [pinnedId, setPinnedId] = useState(null);
  const [files, setFiles] = useState([]);
  const [markdown, setMarkdown] = useState("");

  const done = (kind) => runs.filter((r) => r.kind === kind && r.status === "succeeded" && r.out_dir);
  const activeView = view ?? VIEWS.find(([kind]) => done(kind).length)?.[0] ?? "compare";
  const candidates = done(activeView);
  const run = candidates.find((r) => r.id === pinnedId) ?? candidates[0] ?? null;
  const busy = runs.filter((r) => r.status === "running" || r.status === "queued");

  useEffect(() => {
    setFiles([]);
    setMarkdown("");
    if (!run) return;
    api.runFiles(run.id).then(setFiles).catch(() => setFiles([]));
  }, [run?.id]);

  const page = files.find((f) => f.path.endsWith("dashboard.html")) ?? files.find((f) => f.path.endsWith("report.html"));
  const charts = files.filter((f) => f.path.endsWith(".png"));
  const notes = files.find((f) => f.path.endsWith("patterns.md"));
  const downloads = files.filter((f) => /\.(pdf|xlsx)$/.test(f.path));

  useEffect(() => {
    if (activeView !== "patterns" || !notes) return;
    fetch(reportUrl(notes.path)).then((r) => r.text()).then(setMarkdown).catch(() => setMarkdown(""));
  }, [activeView, notes?.path]);

  return (
    <section>
      <div className="dashboard-head">
        <select value={activeView} onChange={(e) => { setView(e.target.value); setPinnedId(null); }} aria-label="View">
          {VIEWS.map(([kind, label]) => <option key={kind} value={kind}>{label}{done(kind).length ? "" : " (none yet)"}</option>)}
        </select>
        {candidates.length > 1 && (
          <select value={run?.id ?? ""} onChange={(e) => setPinnedId(Number(e.target.value))} aria-label="Run">
            {candidates.map((r, i) => (
              <option key={r.id} value={r.id}>
                #{r.id} {(r.args.labels || []).join(", ") || "all periods"}{i === 0 ? " (latest)" : ""}
              </option>
            ))}
          </select>
        )}
        {run && (
          <span className="muted">
            Run #{run.id} · {(run.args.labels || []).join(", ") || "all periods"} · finished {formatTime(run.finished_at)}
            {run.warning_count !== null && ` · ${run.warning_count} data-quality warnings`}
          </span>
        )}
        {busy.length > 0 && <span className="badge running">{busy.length} run(s) in progress; this page updates when they finish</span>}
        <span className="spacer" />
        {downloads.map((f) => (
          <a key={f.path} href={reportUrl(f.path)} target="_blank" rel="noreferrer">{f.path.split("/").pop()}</a>
        ))}
        {page && <a href={reportUrl(page.path)} target="_blank" rel="noreferrer">Open full screen</a>}
      </div>

      {!run && (
        <p className="muted">
          Nothing to show for this view yet. Results appear here automatically once a run finishes
          {busy.length ? " (one is in progress)" : "; add workbooks to the watched folder or queue a run on the Runs tab"}.
        </p>
      )}
      {run && page && <iframe key={page.path} title="Dashboard" src={reportUrl(page.path)} className="dashboard-frame" />}
      {run && activeView === "patterns" && !page && (
        <>
          {charts.length > 0 && (
            <div className="gallery">
              {charts.map((f) => <img key={f.path} src={reportUrl(f.path)} alt={f.path.split("/").pop().replace(/[_.]/g, " ")} />)}
            </div>
          )}
          {markdown && <pre className="report">{markdown}</pre>}
        </>
      )}
    </section>
  );
}
