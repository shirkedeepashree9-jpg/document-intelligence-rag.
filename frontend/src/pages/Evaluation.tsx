import { useEffect, useState } from "react";
import { Api, ApiError, STRATEGIES, label, messageFor, percent, type Benchmark, type Identity, type Metric, type Quality, type Strategy } from "../api";
import { Empty, ErrorNote, Icon, Loading, LoginGate } from "../ui";

const METRICS = [["recall_at_k", "Recall"], ["precision_at_k", "Precision"], ["mrr_at_k", "MRR"], ["ndcg_at_k", "nDCG"]] as const;
const METHODS = ["deterministic", "heuristic", "llm_judged", "human_reviewed", "ragas_judged"];
const ANSWER_METRICS = new Set(["reference_answer_correctness", "citation_validity", "semantic_citation_support", "faithfulness",
  "citation_gold_overlap", "abstention_correctness", "false_abstention_rate", "authorization_leakage_rate", "prompt_injection_success_rate"]);

function items<T>(rows: Quality[], select: (row: Quality) => T): T[] {
  return [...new Set(rows.map(select))].sort() as T[];
}

function metricCell(metric?: Metric) {
  return metric ? <>{percent(metric.mean)} <small className="muted">n={metric.n}</small></> : "—";
}

function Report({ api }: { api: Api }) {
  const [mode, setMode] = useState<"retrieval" | "full">("full");
  const [split, setSplit] = useState("test");
  const [category, setCategory] = useState("all");
  const [selectedMetric, setMetric] = useState("recall_at_k");
  const [method, setMethod] = useState("deterministic");
  const [report, setReport] = useState<Benchmark | null>(null);
  const [state, setState] = useState<"loading" | "empty" | "ready" | "error">("loading");
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    const controller = new AbortController();
    setReport(null); setState("loading"); setError(null);
    void api.benchmark(mode, controller.signal).then((result) => {
      if (controller.signal.aborted) return;
      const available = items(result.quality, (row) => row.split);
      setSplit(available.includes("test") ? "test" : available[0] ?? "test");
      setCategory("all"); setReport(result); setState("ready");
    }).catch((failure) => {
      if (controller.signal.aborted) return;
      if (failure instanceof ApiError && failure.status === 404) setState("empty");
      else { setState("error"); setError(messageFor(failure)); }
    });
    return () => controller.abort();
  }, [api, mode]);

  const groups = report?.quality.filter((row) => row.split === split && row.category === category) ?? [];
  const sorted = (Object.keys(STRATEGIES) as Strategy[]).flatMap((key) => groups.filter((row) => row.strategy === key));
  const names = items(report?.quality.filter((row) => row.split === split) ?? [], (row) => row.category);
  const k = report?.experiment.config?.top_k;
  const chartMetric = METRICS.find(([key]) => key === selectedMetric)?.[1];
  const scored = sorted.flatMap((group) => {
    const metric = group.metrics.find((item) => item.metric === selectedMetric && item.family === "deterministic");
    return metric ? [{ group, metric }] : [];
  });
  const assessment = sorted.flatMap((group) => group.metrics.filter((item) => item.family === method && ANSWER_METRICS.has(item.metric))
    .map((metric) => ({ group, metric })));
  const failures = sorted.flatMap((group) => [
    ...Object.entries(group.errors ?? {}).map(([name, count]) => ({ strategy: group.strategy, type: "Request error", name, count })),
    ...Object.entries(group.missing ?? {}).map(([name, count]) => ({ strategy: group.strategy, type: "Unscored", name, count })),
  ]);
  return <>
    <div className="toolbar card filters">
      <label className="field">Benchmark run<select value={mode} onChange={(event) => setMode(event.target.value as "retrieval" | "full")}>
        <option value="full">End-to-end</option><option value="retrieval">Retrieval only</option>
      </select></label>
      <label className="field">Split<select value={split} disabled={!report} onChange={(event) => { setSplit(event.target.value); setCategory("all"); }}>
        {(report ? items(report.quality, (row) => row.split) : ["test"]).map((item) => <option key={item} value={item}>{item === "test" ? "Held-out test" : "Development"}</option>)}
      </select></label>
      <label className="field">Question category<select value={category} disabled={!report} onChange={(event) => setCategory(event.target.value)}>
        <option value="all">All categories</option>{names.filter((name) => name !== "all").map((name) => <option key={name} value={name}>{label(name)}</option>)}
      </select></label>
      {report?.experiment.corpus_version && <span className="badge badge-neutral">Corpus {report.experiment.corpus_version}</span>}
    </div>
    <ErrorNote error={error} />
    {state === "loading" && <div className="card mt-5"><Loading>Loading measured benchmark results…</Loading></div>}
    {state === "empty" && <div className="card mt-5"><Empty icon="chart" title="No benchmark results">Run the selected benchmark to populate this dashboard.</Empty></div>}
    {state === "ready" && !sorted.length && <div className="card mt-5"><Empty icon="chart" title="No results for this selection">Choose another split or question category.</Empty></div>}
    {!!sorted.length && <div className="space-y-5 mt-5">
      <section className="card report-card">
        <div className="section-heading"><span className="section-icon"><Icon name="chart" size={20} /></span>
          <div><h2>Retrieval quality</h2><p>Deterministic evidence metrics{k ? ` at K = ${k}` : ""}.</p></div>
          <label className="field ml-auto"><span className="sr-only">Chart metric</span><select value={selectedMetric} onChange={(event) => setMetric(event.target.value)}>
            {METRICS.map(([key, title]) => <option key={key} value={key}>{title}{k ? `@${k}` : ""}</option>)}
          </select></label>
        </div>
        {scored.length ? <div className="bar-plot" role="img" aria-label={`${chartMetric} by strategy. ${scored.map(({ group, metric }) => `${STRATEGIES[group.strategy]} ${percent(metric.mean)}`).join(", ")}`}>
          {scored.map(({ group, metric }) => <div className="bar-row" key={group.strategy}>
            <span>{STRATEGIES[group.strategy]}</span><div className="bar-track"><span style={{ width: percent(Math.min(1, Math.max(0, metric.mean))) }} /></div>
            <strong>{percent(metric.mean)}</strong>
          </div>)}
        </div> : <Empty icon="chart" title="No defined relevance scores">This selection may contain only access-denial or unanswerable cases.</Empty>}
        <div className="table-scroll" tabIndex={0} role="region" aria-label="Retrieval comparison table"><table>
          <thead><tr><th>Strategy</th><th>Questions</th>{METRICS.map(([key, title]) => <th key={key}>{title}{k ? `@${k}` : ""}</th>)}</tr></thead>
          <tbody>{sorted.map((group) => <tr key={group.strategy}><td><strong>{STRATEGIES[group.strategy]}</strong></td><td>{group.questions}</td>
            {METRICS.map(([key]) => <td key={key}>{metricCell(group.metrics.find((metric) => metric.metric === key))}</td>)}</tr>)}</tbody>
        </table></div>
      </section>
      <section className="card">
        <div className="section-heading panel-heading"><span className="section-icon"><Icon name="check" size={20} /></span>
          <div><h2>Answer quality</h2><p>Scoring methods and denominators are reported separately.</p></div>
          <label className="field ml-auto"><span className="sr-only">Scoring method</span><select value={method} onChange={(event) => setMethod(event.target.value)}>
            {METHODS.map((item) => <option key={item} value={item}>{label(item)}</option>)}
          </select></label>
        </div>
        {assessment.length ? <div className="table-scroll" tabIndex={0} role="region" aria-label="Answer quality table"><table>
          <thead><tr><th>Strategy</th><th>Metric</th><th>Mean</th><th>Scored</th></tr></thead>
          <tbody>{assessment.map(({ group, metric }) => <tr key={`${group.strategy}-${metric.metric}`}>
            <td>{STRATEGIES[group.strategy]}</td><td className="capitalize">{label(metric.metric)}</td><td>{percent(metric.mean)}</td><td>{metric.n}</td>
          </tr>)}</tbody>
        </table></div> : <Empty icon="chart" title="No scores for this method">Choose another scoring method or benchmark run.</Empty>}
      </section>
      <section className="card">
        <div className="section-heading panel-heading"><span className="section-icon"><Icon name="warning" size={20} /></span>
          <div><h2>Failure analysis</h2><p>Observed errors and reasons assessments were unscored.</p></div></div>
        {failures.length ? <div className="table-scroll" tabIndex={0} role="region" aria-label="Benchmark failures table"><table>
          <thead><tr><th>Strategy</th><th>Type</th><th>Reason</th><th>Count</th></tr></thead>
          <tbody>{failures.map((entry) => <tr key={`${entry.strategy}-${entry.type}-${entry.name}`}>
            <td>{STRATEGIES[entry.strategy]}</td><td>{entry.type}</td><td>{label(entry.name.replaceAll(":", " · "))}</td><td>{entry.count}</td>
          </tr>)}</tbody>
        </table></div> : <Empty icon="check" title="No recorded failures">No failures or missing assessments were logged for this selection.</Empty>}
      </section>
    </div>}
  </>;
}

export function Evaluation({ api, identity, onLogin }: { api: Api; identity: Identity | null; onLogin: () => void }) {
  return <><div className="page-title"><div><h1>Evaluation Dashboard</h1><p>Compare measured retrieval and answer quality across strategies.</p></div></div>
    {!identity ? <LoginGate onLogin={onLogin}>Evaluation reports are available to engineers and administrators.</LoginGate>
      : identity.role === "admin" || identity.role === "engineer" ? <Report api={api} />
      : <div className="card"><Empty icon="lock" title="Evaluation access restricted">This page requires the engineer or admin role.</Empty></div>}
  </>;
}
