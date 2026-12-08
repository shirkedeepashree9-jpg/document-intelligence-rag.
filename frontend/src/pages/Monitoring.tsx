import { useEffect, useState } from "react";
import { Api, label, messageFor, type Identity, type Monitoring as Snapshot, type Readiness } from "../api";
import { Empty, ErrorNote, Icon, Loading, LoginGate, type IconName } from "../ui";

const SERVICES: Record<string, string> = {
  authentication: "JWT authentication", sqlite: "SQLite catalog", qdrant: "Qdrant vector index",
  embedding_assets: "MiniLM embedding assets", ollama: "Ollama answer model",
};
const integer = (number: number | null) => number === null ? "—" : number.toLocaleString();
const ms = (number: number | null) => number === null ? "—" : `${number.toFixed(1)} ms`;

function Metric({ name, value, icon }: { name: string; value: string; icon: IconName }) {
  return <article className="card stat-card"><span className="section-icon"><Icon name={icon} size={19} /></span>
    <div><p>{name}</p><strong>{value}</strong></div></article>;
}

export function Monitoring({ api, identity, onLogin }: { api: Api; identity: Identity | null; onLogin: () => void }) {
  const [snapshot, setSnapshot] = useState<Snapshot | null>(null);
  const [ready, setReady] = useState<Readiness | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [dependencyError, setDependencyError] = useState<string | null>(null);
  const [update, refresh] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    let timer: number | undefined;
    async function read() {
      const tasks = [
        api.readiness(controller.signal).then((value) => {
          if (!controller.signal.aborted) { setReady(value); setDependencyError(null); }
        }).catch((failure) => {
          if (!controller.signal.aborted) { setReady(null); setDependencyError(messageFor(failure)); }
        }),
      ];
      if (identity) tasks.push(api.monitoring(controller.signal).then((value) => {
        if (!controller.signal.aborted) { setSnapshot(value); setError(null); }
      }).catch((failure) => {
        if (!controller.signal.aborted) { setSnapshot(null); setError(messageFor(failure)); }
      }));
      await Promise.all(tasks);
      if (!controller.signal.aborted) timer = window.setTimeout(read, 20000);
    }
    void read();
    return () => { controller.abort(); window.clearTimeout(timer); };
  }, [api, identity, update]);

  return <>
    <div className="page-title"><div><h1>System Monitoring</h1><p>Inspect local dependencies and API activity.</p></div>
      <button className="btn btn-secondary" onClick={() => refresh((count) => count + 1)}><Icon name="refresh" size={17} />Refresh</button>
    </div>
    <section className="card">
      <div className="section-heading panel-heading"><span className="section-icon"><Icon name="pulse" size={20} /></span>
        <div><h2>Dependency readiness</h2><p>Live checks from the Nova API.</p></div>
        {ready && <span className={`badge ml-auto ${ready.status === "ready" ? "badge-teal" : "badge-amber"}`}>{ready.status === "ready" ? "Ready" : "Degraded"}</span>}
      </div>
      <ErrorNote error={dependencyError} />
      {ready ? <ul className="readiness-list">{Object.entries(ready.dependencies).map(([name, ok]) => <li key={name}>
        <span>{SERVICES[name] ?? label(name)}</span><strong className={ok ? "status-good" : "status-bad"}><span />{ok ? "Available" : "Unavailable"}</strong>
      </li>)}</ul> : !dependencyError && <Loading>Checking dependencies…</Loading>}
    </section>
    <div className="mt-5">
      {!identity && <LoginGate onLogin={onLogin}>Sign in to view measured request and generation activity.</LoginGate>}
      <ErrorNote error={error} />
      {identity && !snapshot && !error && <div className="card"><Loading>Reading runtime metrics…</Loading></div>}
      {identity && snapshot && <>
        {!snapshot.requests && <div className="card"><Empty icon="pulse" title="No requests recorded">Activity will appear when this API process handles document or assistant requests.</Empty></div>}
        {snapshot.requests > 0 && <>
          <div className="stat-grid" aria-label="Request summary">
            <Metric icon="layers" name="Requests" value={integer(snapshot.requests)} />
            <Metric icon="clock" name="Median latency" value={ms(snapshot.p50_ms)} />
            <Metric icon="pulse" name="95th percentile" value={ms(snapshot.p95_ms)} />
            <Metric icon="warning" name="HTTP errors" value={integer(snapshot.client_errors + snapshot.server_errors)} />
          </div>
          <div className="monitor-grid mt-5">
            <section className="card">
              <div className="section-heading panel-heading"><span className="section-icon"><Icon name="chart" size={20} /></span>
                <div><h2>Recent latency</h2><p>Last {snapshot.recent.length} completed requests.</p></div></div>
              {snapshot.recent.length > 0 && <div className="latency-plot" role="img"
                aria-label={`Most recent latency readings in milliseconds: ${snapshot.recent.map((sample) => sample.duration_ms.toFixed(1)).join(", ")}`}>
                {snapshot.recent.map((sample, index) => <span key={index} className={sample.status >= 400 ? "latency-error" : ""}
                  title={`${ms(sample.duration_ms)} · HTTP ${sample.status}`}
                  style={{ height: `${Math.max(3, sample.duration_ms / Math.max(1, ...snapshot.recent.map((entry) => entry.duration_ms)) * 100)}%` }} />)}
              </div>}
              <p className="panel-caption">Latency percentiles use up to 240 recent requests. {snapshot.client_errors} client errors · {snapshot.server_errors} server errors.</p>
            </section>
            <section className="card">
              <div className="section-heading panel-heading"><span className="section-icon"><Icon name="assistant" size={20} /></span>
                <div><h2>Model activity</h2><p>Observed Ollama generation metrics.</p></div></div>
              {snapshot.generation_attempts ? <dl className="data-list">
                <div><dt>Last model</dt><dd>{snapshot.last_model ?? "—"}</dd></div>
                <div><dt>Generation attempts</dt><dd>{integer(snapshot.generation_attempts)}</dd></div>
                <div><dt>Invalid or failed attempts</dt><dd>{integer(snapshot.generation_errors)}</dd></div>
                <div><dt>Input tokens</dt><dd>{integer(snapshot.input_tokens)}</dd></div>
                <div><dt>Output tokens</dt><dd>{integer(snapshot.output_tokens)}</dd></div>
              </dl> : <Empty icon="assistant" title="No generation activity">Token usage appears after the local model returns metrics.</Empty>}
            </section>
          </div>
          <section className="card mt-5">
            <div className="section-heading panel-heading"><span className="section-icon"><Icon name="layers" size={20} /></span>
              <div><h2>Endpoint activity</h2><p>Since the current API process started at {new Date(snapshot.started_at).toLocaleString()}.</p></div></div>
            <div className="table-scroll" tabIndex={0} role="region" aria-label="Endpoint activity table"><table>
              <thead><tr><th>Endpoint</th><th>Requests</th><th>Errors</th></tr></thead>
              <tbody>{snapshot.endpoints.map((endpoint) => <tr key={endpoint.endpoint}>
                <td><code>{endpoint.endpoint}</code></td><td>{integer(endpoint.requests)}</td><td>{integer(endpoint.errors)}</td>
              </tr>)}</tbody>
            </table></div>
          </section>
        </>}
      </>}
    </div>
  </>;
}
