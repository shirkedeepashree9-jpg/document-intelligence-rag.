import { useEffect, useRef, useState, type FormEvent } from "react";
import { Api, STRATEGIES, messageFor, type Answer, type Citation, type Identity, type Strategy } from "../api";
import { Empty, ErrorNote, Icon, Loading, Modal } from "../ui";

const EXAMPLES = [
  { icon: "clock", heading: "Maintenance intervals", document: "NOV-MNT-NVM-103", question: "What is the current check interval in simulation cycles for the Morrow Index Carousel?" },
  { icon: "warning", heading: "Simulator fault codes", document: "NOV-MAN-NVM-103", question: "What does simulator fault NVM-103-E02 mean, and what response does the equipment manual recommend?" },
  { icon: "file", heading: "Quality procedures", document: "NOV-QPL-NVM-101", question: "What happens to a simulated Lumen batch with incomplete evidence?" },
] as const;

export function SourcePreview({ api, citation, onClose }: { api: Api; citation: Citation; onClose: () => void }) {
  const [url, setUrl] = useState<string>();
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    const controller = new AbortController();
    let objectUrl: string | undefined;
    const artifact = citation.filename.replace(/\.pdf$/i, "");
    void api.pdf(artifact, controller.signal).then((blob) => {
      if (!controller.signal.aborted) {
        objectUrl = URL.createObjectURL(blob);
        setUrl(objectUrl);
      }
    }).catch((failure) => {
      if (!controller.signal.aborted) setError(messageFor(failure));
    });
    return () => {
      controller.abort();
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [api, citation]);
  return <Modal title="Source preview" onClose={onClose} wide>
    <div className="dialog-body source-preview">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div><h3>{citation.document_name}</h3><p className="muted text-sm">{citation.filename} · v{citation.version} · Page {citation.page_number}</p></div>
        {url && <a className="btn btn-secondary" href={url} download={citation.filename}><Icon name="download" size={17} />Download PDF</a>}
      </div>
      {citation.excerpts.length > 0 && <blockquote className="quote">{citation.excerpts.join("\n")}</blockquote>}
      <ErrorNote error={error} />
      {url ? <iframe className="pdf-frame" src={`${url}#page=${citation.page_number}`} tabIndex={-1} title={`PDF: ${citation.document_name}, page ${citation.page_number}`} />
        : !error && <Loading>Loading authorized PDF…</Loading>}
    </div>
  </Modal>;
}

export function Assistant({ api, identity, onLogin }: { api: Api; identity: Identity | null; onLogin: () => void }) {
  const [query, setQuery] = useState("");
  const [strategy, setStrategy] = useState<Strategy>("hybrid");
  const [scope, setScope] = useState<string>();
  const [answer, setAnswer] = useState<Answer | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [serverWorking, setServerWorking] = useState(false);
  const [preview, setPreview] = useState<Citation | null>(null);
  const [asked, setAsked] = useState("");
  const run = useRef<AbortController | null>(null);
  const input = useRef<HTMLTextAreaElement>(null);

  useEffect(() => () => run.current?.abort(), []);
  async function ask(event: FormEvent) {
    event.preventDefault();
    if (!identity) { onLogin(); return; }
    if (!query.trim() || busy) return;
    const controller = new AbortController();
    run.current = controller;
    setError(null);
    setAnswer(null);
    setAsked(query.trim());
    setBusy(true);
    setServerWorking(false);
    try {
      setAnswer(await api.answer({ query: query.trim(), strategy, document_id: scope }, () => setServerWorking(true), controller.signal));
    } catch (failure) {
      if (!controller.signal.aborted) setError(messageFor(failure));
    } finally {
      if (!controller.signal.aborted) setBusy(false);
    }
  }

  return <>
    <section className="assistant-hero">
      <span className="hero-kicker"><span /> DOCUMENT INTELLIGENCE</span>
      <h1>Knowledge Assistant</h1>
      <p>Find answers in Nova Manufacturing’s manuals, policies, and procedures, with links to the source.</p>
    </section>
    <div className="assistant-grid">
      <div className="space-y-5 min-w-0">
        <section className="card composer">
          <div className="section-heading">
            <span className="section-icon"><Icon name="assistant" size={20} /></span>
            <div><h2>Ask a question</h2><p>Search your authorized document library.</p></div>
          </div>
          <form onSubmit={ask}>
            <label htmlFor="question" className="sr-only">Your question</label>
            <textarea id="question" ref={input} placeholder="e.g. What is the maintenance interval for the Morrow Index Carousel?"
              value={query} onChange={(event) => setQuery(event.target.value)} maxLength={800} rows={4} required />
            {scope && <div className="mt-2 flex items-center gap-2 text-xs">
              <span className="badge badge-neutral">Source scope: {scope}</span>
              <button type="button" className="citation-pill" onClick={() => setScope(undefined)}>Search all sources</button>
            </div>}
            <div className="composer-controls">
              <div className="strategy-control">
                <label htmlFor="strategy">Retrieval strategy</label>
                <div className="select-wrap"><select id="strategy" value={strategy} onChange={(event) => setStrategy(event.target.value as Strategy)}>
                  {Object.entries(STRATEGIES).map(([key, name]) => <option value={key} key={key}>{name}</option>)}
                </select><Icon name="chevron" size={15} /></div>
              </div>
              {busy ? <button className="btn btn-secondary" type="button" onClick={() => { run.current?.abort(); setBusy(false); }}>Stop request</button>
                : <button className="btn btn-primary" type="submit">Ask assistant <Icon name="arrow" size={17} /></button>}
            </div>
          </form>
        </section>
        <ErrorNote error={error} />
        {busy && <section className="card answer-card"><Loading>{serverWorking
          ? "Retrieving evidence and validating the answer…" : "Connecting to the local assistant…"}</Loading></section>}
        {answer && <section className="card answer-card" aria-live="polite">
          <div className="flex items-center justify-between flex-wrap gap-2"><h2>Answer</h2>
            <span className={`badge ${answer.status === "answered" ? "badge-teal" : "badge-amber"}`}>
              {answer.status === "answered" ? "Validated citations" : answer.status === "conflict" ? "Conflicting sources" : "Abstained"}
            </span>
          </div>
          <p className="asked">{asked}</p><p className="answer-text">{answer.answer}</p>
          {answer.conflicts.map((item, index) => <p className="notice notice-warning" key={index}>{item.machine_id}: {item.values.join(" · ")}</p>)}
          {!!answer.citations.length && <div className="flex flex-wrap gap-2 mt-4">
            {answer.citations.map((citation) => <button key={citation.source_id} type="button" className="citation-pill"
              aria-label={`Open source ${citation.source_id}, ${citation.document_name}, page ${citation.page_number}`}
              onClick={() => setPreview(citation)}>{citation.source_id} <Icon name="upRight" size={13} /></button>)}
          </div>}
        </section>}
        <section className="examples">
          <h2>Try an example</h2>
          <div className="example-grid">
            {EXAMPLES.map((item) => <button key={item.heading} className="example-card" type="button" onClick={() => {
              setQuery(item.question); setScope(item.document); input.current?.focus();
            }}>
              <span className="example-icon"><Icon name={item.icon} size={17} /></span>
              <span>{item.heading}</span><Icon name="upRight" size={14} />
            </button>)}
          </div>
        </section>
      </div>
      <aside className="card sources-card" aria-label="Source evidence">
        <div className="section-heading sources-heading">
          <span className="section-icon"><Icon name="layers" size={19} /></span>
          <div><h2>Source evidence</h2><p>PDF citations and excerpts</p></div>
          {!!answer?.citations.length && <span className="badge badge-teal ml-auto">{answer.citations.length}</span>}
        </div>
        {answer?.citations.length ? <div className="source-list">
          {answer.citations.map((citation) => <button key={citation.source_id} className="source-row" type="button" onClick={() => setPreview(citation)}>
            <span className="citation-pill">{citation.source_id}</span><span className="min-w-0">
              <strong>{citation.document_name}</strong><small>v{citation.version} · Page {citation.page_number}</small>
            </span><Icon name="upRight" size={15} />
          </button>)}
        </div> : <Empty icon="file" title="No sources yet">Citations will appear here after a validated answer.</Empty>}
        <div className="sources-foot"><Icon name="lock" size={15} /> Sources follow your document permissions.</div>
      </aside>
    </div>
    {preview && <SourcePreview api={api} citation={preview} onClose={() => setPreview(null)} />}
  </>;
}
