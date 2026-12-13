import { formatTime } from "./api.js";

export default function Files({ files, events }) {
  return (
    <section className="split">
      <div>
        <h3>Watched files</h3>
        {files.length === 0 && <p className="muted">No files seen yet.</p>}
        {files.length > 0 && (
          <table>
            <thead><tr><th>File</th><th>Period</th><th>Status</th><th className="num">Size</th><th>Last changed</th></tr></thead>
            <tbody>
              {files.map((f) => (
                <tr key={f.name}>
                  <td className="wide">{f.name}</td><td>{f.period_label || "–"}</td>
                  <td><span className={`badge ${f.status}`}>{f.status}</span></td>
                  <td className="num">{(f.size / 1024).toFixed(0)} KB</td><td>{formatTime(f.last_changed)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
      <div>
        <h3>Recent file events</h3>
        <ul className="files">
          {events.map((e) => (
            <li key={e.id}>{formatTime(e.at)} · {e.event} · {e.name}</li>
          ))}
        </ul>
      </div>
    </section>
  );
}
