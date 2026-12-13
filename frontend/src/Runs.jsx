import { useEffect, useState } from "react";
import { api, formatTime, reportUrl } from "./api.js";

const KINDS = ["inspect", "run", "compare", "patterns"];
const STATUSES = ["queued", "running", "succeeded", "failed", "skipped", "interrupted"];

export function NewRun({ periods, onCreated }) {
  const [kind, setKind] = useState("compare");
  const [chosen, setChosen] = useState([]);
  const [message, setMessage] = useState({ text: "", error: false });
  const needsPeriods = kind === "compare" || kind === "patterns";
  const hint = kind === "compare" ? "Choose two or more periods." : "Choose one or more periods (several are compared in date order).";

  const toggle = (label) => setChosen(chosen.includes(label) ? chosen.filter((l) => l !== label) : [...chosen, label]);
  const submit = async (event) => {
    event.preventDefault();
    try {
      const ordered = periods.filter((label) => chosen.includes(label));
      const { id } = await api.createRun(kind, needsPeriods ? ordered : []);
      setMessage({ text: `Queued run #${id}.`, error: false });
      onCreated();
    } catch (e) {
      setMessage({ text: e.message, error: true });
    }
  };

  return (
    <form className="card" onSubmit={submit}>
      <h3>New run</h3>
      <select value={kind} onChange={(e) => { setKind(e.target.value); setMessage({ text: "", error: false }); }} aria-label="Run kind">
        {KINDS.map((k) => <option key={k}>{k}</option>)}
      </select>
      {needsPeriods && (
        <fieldset>
          <legend>{hint}</legend>
          {periods.length === 0 && <span className="muted">No periods found yet.</span>}
          {periods.map((label) => (
            <label key={label} className="check">
              <input type="checkbox" checked={chosen.includes(label)} onChange={() => toggle(label)} /> {label}
            </label>
          ))}
        </fieldset>
      )}
      <button type="submit">Queue run</button>
      {message.text && <p className={message.error ? "error" : "muted"}>{message.text}</p>}
    </form>
  );
}

function RunFiles({ run }) {
  const [files, setFiles] = useState([]);
  const [preview, setPreview] = useState("");
  useEffect(() => {
    setPreview("");
    setFiles([]);
    if (run.out_dir) {
      api.runFiles(run.id)
        .then((list) => {
          setFiles(list);
          const page = list.find((f) => f.path.endsWith("dashboard.html")) ?? list.find((f) => f.path.endsWith(".html"));
          if (page) setPreview(page.path);
        })
        .catch(() => setFiles([]));
    }
  }, [run.id, run.status]);
  const pages = files.filter((f) => f.path.endsWith(".html"));
  return (
    <div className="card">
      <h3>Run #{run.id}: {run.kind} {(run.args.labels || []).join(", ")}</h3>
      <p>
        <span className={`badge ${run.status}`}>{run.status}</span> queued {formatTime(run.queued_at)} · finished {formatTime(run.finished_at)}
        {run.warning_count !== null && ` · ${run.warning_count} data-quality warnings`}
      </p>
      {run.message && <p className={run.status === "failed" ? "error" : "muted"}>{run.message}</p>}
      {pages.length > 0 && (
        <p>
          {pages.map((f) => (
            <button key={f.path} onClick={() => setPreview(f.path)}>Preview {f.path.split("/").pop()}</button>
          ))}
        </p>
      )}
      {preview && (
        <>
          <p><a href={reportUrl(preview)} target="_blank" rel="noreferrer">Open in a new tab</a></p>
          <iframe title="Report preview" src={reportUrl(preview)} className="preview" />
        </>
      )}
      <ul className="files">
        {files.map((f) => (
          <li key={f.path}>
            <a href={reportUrl(f.path)} target="_blank" rel="noreferrer">{f.path.split("/").slice(1).join("/")}</a>{" "}
            <span className="muted">{(f.size / 1024).toFixed(0)} KB</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

export default function Runs({ runs, periods, onChanged }) {
  const [kind, setKind] = useState("");
  const [status, setStatus] = useState("");
  const [selectedId, setSelectedId] = useState(null);
  const shown = runs.filter((r) => (!kind || r.kind === kind) && (!status || r.status === status));
  const selected = runs.find((r) => r.id === selectedId) ?? shown[0] ?? null;
  return (
    <section className="split">
      <div>
        <div className="toolbar">
          <select value={kind} onChange={(e) => setKind(e.target.value)} aria-label="Filter by kind">
            <option value="">All kinds</option>
            {KINDS.map((k) => <option key={k}>{k}</option>)}
          </select>
          <select value={status} onChange={(e) => setStatus(e.target.value)} aria-label="Filter by status">
            <option value="">All statuses</option>
            {STATUSES.map((s) => <option key={s}>{s}</option>)}
          </select>
        </div>
        {shown.length === 0 && <p className="muted">No runs match. Put workbooks in the watched folder, or queue a run.</p>}
        {shown.length > 0 && (
          <table>
            <thead><tr><th>#</th><th>Kind</th><th>Periods</th><th>Status</th><th>Queued</th><th className="num">Warnings</th></tr></thead>
            <tbody>
              {shown.map((r) => (
                <tr key={r.id} className={r.id === selected?.id ? "selected" : ""} onClick={() => setSelectedId(r.id)} tabIndex={0}
                    onKeyDown={(e) => e.key === "Enter" && setSelectedId(r.id)}>
                  <td>{r.id}</td><td>{r.kind}</td><td>{(r.args.labels || []).join(", ") || "all"}</td>
                  <td><span className={`badge ${r.status}`}>{r.status}</span></td>
                  <td>{formatTime(r.queued_at)}</td><td className="num">{r.warning_count ?? "–"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
      <div>
        <NewRun periods={periods} onCreated={onChanged} />
        {selected && <RunFiles run={selected} />}
      </div>
    </section>
  );
}
