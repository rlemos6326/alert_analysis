import { useCallback, useEffect, useState } from "react";
import { api } from "./api.js";
import Alerts from "./Alerts.jsx";
import Dashboard from "./Dashboard.jsx";
import Files from "./Files.jsx";
import Login from "./Login.jsx";
import Runs from "./Runs.jsx";

const TABS = [["dashboard", "Dashboard"], ["runs", "Runs"], ["alerts", "Alerts"], ["files", "Files"]];

export default function App() {
  const [session, setSession] = useState(null);

  useEffect(() => {
    api.me().then(setSession).catch(() => setSession({ auth_required: false, user: null }));
    const expired = () => setSession((s) => (s?.auth_required ? { ...s, user: null } : s));
    window.addEventListener("aa-unauthorized", expired);
    return () => window.removeEventListener("aa-unauthorized", expired);
  }, []);

  if (!session) return null;
  if (session.auth_required && !session.user) return <Login onLoggedIn={(user) => setSession({ auth_required: true, user })} />;
  return <Platform session={session} onSignOut={() => api.logout().finally(() => setSession({ ...session, user: null }))} />;
}

function Platform({ session, onSignOut }) {
  const [tab, setTab] = useState("dashboard");
  const [status, setStatus] = useState(null);
  const [live, setLive] = useState(false);
  const [runs, setRuns] = useState([]);
  const [files, setFiles] = useState([]);
  const [events, setEvents] = useState([]);
  const [periods, setPeriods] = useState([]);
  const [tick, setTick] = useState(0);
  const [error, setError] = useState("");

  const refresh = useCallback(async () => {
    try {
      const [r, f, e, p] = await Promise.all([api.runs(), api.files(), api.fileEvents(), api.periods()]);
      setRuns(r);
      setFiles(f);
      setEvents(e);
      setPeriods(p.labels);
      setTick((t) => t + 1);
      setError("");
    } catch (err) {
      setError(err.message);
    }
  }, []);

  useEffect(() => {
    refresh();
    const source = new EventSource("/api/status/stream");
    source.onopen = () => setLive(true);
    source.onerror = () => setLive(false);
    source.onmessage = (message) => {
      setStatus(JSON.parse(message.data));
      refresh();
    };
    return () => source.close();
  }, [refresh]);

  const counts = status?.run_counts ?? {};
  return (
    <>
      <header>
        <h1>Alert analysis</h1>
        <span className="muted">{session.auth_required ? "private network, login required" : "runs on this machine only"}</span>
        <span className="spacer" />
        <span className={`dot-live ${live ? "on" : ""}`} />
        <span className="muted">{live ? "live" : "reconnecting…"}</span>
        <span className="pill">{counts.running ?? 0} running</span>
        <span className="pill">{counts.queued ?? 0} queued</span>
        <span className="pill">{counts.failed ?? 0} failed</span>
        <span className="pill">{status?.files_present ?? files.length} files</span>
        {session.user && <button className="signout" onClick={onSignOut}>Sign out ({session.user})</button>}
      </header>
      <nav>
        {TABS.map(([id, label]) => (
          <button key={id} className={tab === id ? "active" : ""} onClick={() => setTab(id)}>{label}</button>
        ))}
      </nav>
      <main>
        {error && <p className="error">Could not reach the local server: {error}</p>}
        {tab === "dashboard" && <Dashboard runs={runs} />}
        {tab === "runs" && <Runs runs={runs} periods={periods} onChanged={refresh} />}
        {tab === "alerts" && <Alerts periods={periods} refreshKey={tick} />}
        {tab === "files" && <Files files={files} events={events} />}
      </main>
    </>
  );
}
