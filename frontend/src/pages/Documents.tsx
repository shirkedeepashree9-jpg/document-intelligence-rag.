import { useEffect, useMemo, useState, type FormEvent } from "react";
import { Api, CORPUS_ROLES, label, messageFor, type DocumentRecord, type Identity, type Job, type UploadMetadata } from "../api";
import { Empty, ErrorNote, Icon, Loading, LoginGate, Modal } from "../ui";

const TYPES = ["equipment_manual", "maintenance", "quality_policy", "incident_report", "operating_procedure"];
const inactive = (job: Job) => job.status === "succeeded" || job.status === "failed";

function UploadForm({ api, onClose, queued }: { api: Api; onClose: () => void; queued: (job: Job) => void }) {
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const file = data.get("pdf");
    if (!(file instanceof File) || !file.size) { setError("Select a fictional PDF."); return; }
    const value = (key: string) => String(data.get(key) ?? "").trim();
    const roles = CORPUS_ROLES.filter((role) => data.getAll("roles").includes(role));
    if (!roles.length) { setError("Choose at least one authorized role."); return; }
    const meta: UploadMetadata = {
      document_id: value("id").toUpperCase(), version: value("version"), title: value("title"),
      document_type: value("type"), machine_id: value("machine").toUpperCase(), department: value("department"),
      effective_date: value("date"), authorized_roles: roles, synthetic: true,
      ...(value("supersedes") ? { supersedes: value("supersedes") } : {}),
    };
    setBusy(true);
    setError(null);
    try { queued(await api.upload(file, meta)); } catch (failure) { setError(messageFor(failure)); setBusy(false); }
  }
  return <Modal title="Upload document" onClose={onClose}>
    <form className="dialog-body compact-form" onSubmit={submit}>
      <ErrorNote error={error} />
      <label className="field">Fictional PDF<input type="file" name="pdf" accept="application/pdf,.pdf" required /></label>
      <label className="field">Document title<input name="title" autoComplete="off" maxLength={250} required /></label>
      <div className="form-grid">
        <label className="field">Document ID<input name="id" placeholder="NOV-MNT-NVM-201" pattern="[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*" required /></label>
        <label className="field">Version<input name="version" placeholder="1.0" pattern="[0-9]+\.[0-9]+" required /></label>
        <label className="field">Machine ID<input name="machine" placeholder="NVM-201" pattern="[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*" required /></label>
        <label className="field">Department<input name="department" required /></label>
        <label className="field">Document type<select name="type">{TYPES.map((type) => <option value={type} key={type}>{label(type)}</option>)}</select></label>
        <label className="field">Effective date<input name="date" type="date" required /></label>
      </div>
      <label className="field">Supersedes <span className="muted text-xs">(optional artifact ID)</span><input name="supersedes" placeholder="NOV-MNT-NVM-201-v1.0" /></label>
      <fieldset className="roles-field">
        <legend>Authorized corpus roles</legend>
        {CORPUS_ROLES.map((role) => <label key={role} className="checkbox"><input type="checkbox" name="roles" value={role} />{role}</label>)}
      </fieldset>
      <label className="checkbox"><input type="checkbox" required /> I confirm this PDF is fictional and marked as such.</label>
      <div className="dialog-actions"><button type="button" className="btn btn-secondary" onClick={onClose}>Cancel</button>
        <button type="submit" className="btn btn-primary" disabled={busy}><Icon name="upload" size={17} />{busy ? "Uploading…" : "Queue upload"}</button></div>
    </form>
  </Modal>;
}

function savedJob(id: string) {
  try {
    const value = JSON.parse(sessionStorage.getItem(`nova-jobs:${id}`) ?? "[]") as unknown;
    return Array.isArray(value) ? value.filter((item): item is string => typeof item === "string" && /^[a-f0-9]{32}$/.test(item)).slice(0, 20) : [];
  } catch { return []; }
}

function Library({ api, identity }: { api: Api; identity: Identity }) {
  const [documents, setDocuments] = useState<DocumentRecord[] | null>(null);
  const [search, setSearch] = useState("");
  const [department, setDepartment] = useState("");
  const [upload, showUpload] = useState(false);
  const [selected, setSelected] = useState<DocumentRecord | null>(null);
  const [jobs, setJobs] = useState<Job[]>([]);
  const [jobIds, setJobIds] = useState(() => identity.role === "admin" ? savedJob(identity.sub) : []);
  const [error, setError] = useState<string | null>(null);
  const [jobError, setJobError] = useState<string | null>(null);
  const [version, reload] = useState(0);
  const [busyDelete, setBusyDelete] = useState(false);
  const admin = identity.role === "admin";

  useEffect(() => {
    const controller = new AbortController();
    setError(null);
    void api.documents(controller.signal).then(setDocuments).catch((failure) => {
      if (!controller.signal.aborted) setError(messageFor(failure));
    });
    return () => controller.abort();
  }, [api, version]);

  const pending = jobIds.filter((id) => !jobs.some((job) => job.job_id === id && inactive(job))).join(",");
  useEffect(() => {
    if (!pending) return;
    const controller = new AbortController();
    const ids = pending.split(",");
    let timer: number | undefined;
    async function poll() {
      try {
        const updated = await Promise.all(ids.map((id) => api.job(id, controller.signal)));
        if (controller.signal.aborted) return;
        setJobs((previous) => [...updated, ...previous.filter((job) => !ids.includes(job.job_id))]);
        setJobError(null);
        if (updated.some(inactive)) reload((n) => n + 1);
        else timer = window.setTimeout(poll, 1800);
      } catch (failure) {
        if (!controller.signal.aborted) {
          setJobError(messageFor(failure));
          timer = window.setTimeout(poll, 5000);
        }
      }
    }
    void poll();
    return () => { controller.abort(); window.clearTimeout(timer); };
  }, [api, pending]);

  function track(job: Job) {
    setJobs((current) => [job, ...current.filter((old) => old.job_id !== job.job_id)].slice(0, 20));
    const updated = [job.job_id, ...jobIds.filter((old) => old !== job.job_id)].slice(0, 20);
    setJobIds(updated);
    try { sessionStorage.setItem(`nova-jobs:${identity.sub}`, JSON.stringify(updated)); } catch { /* optional restore */ }
  }

  async function remove() {
    if (!selected) return;
    setBusyDelete(true);
    setError(null);
    try {
      track(await api.remove(selected.artifact_id));
      setSelected(null);
      reload((n) => n + 1);
    } catch (failure) {
      setError(messageFor(failure)); setSelected(null);
    } finally { setBusyDelete(false); }
  }

  const departments = useMemo(() => [...new Set((documents ?? []).map((doc) => doc.department))].sort(), [documents]);
  const filtered = (documents ?? []).filter((doc) =>
    (!department || doc.department === department) &&
    `${doc.title} ${doc.artifact_id} ${doc.machine_id} ${doc.classification}`.toLowerCase().includes(search.trim().toLowerCase()));
  return <>
    <div className="page-title"><div><h1>Document Management</h1><p>Browse authorized files, revisions, and ingestion activity.</p></div>
      {admin && <button className="btn btn-primary" onClick={() => showUpload(true)}><Icon name="upload" size={17} /> Upload PDF</button>}
    </div>
    <ErrorNote error={error} />
    <section className="card">
      <div className="toolbar">
        <label className="search-field"><Icon name="search" size={18}/><span className="sr-only">Search documents</span>
          <input placeholder="Search title, document ID, or machine…" value={search} onChange={(event) => setSearch(event.target.value)} />
        </label>
        <label className="field filter-field"><span className="sr-only">Filter department</span><select value={department} onChange={(event) => setDepartment(event.target.value)}>
          <option value="">All departments</option>{departments.map((name) => <option key={name}>{name}</option>)}
        </select></label>
      </div>
      {!documents && !error && <Loading>Loading your documents…</Loading>}
      {documents && !filtered.length && <Empty icon="folder" title={documents.length ? "No matching documents" : "No documents available"}>
        {documents.length ? "Change your search or department filter." : "Documents you have permission to view will appear here."}
      </Empty>}
      {!!filtered.length && <div className="table-scroll" tabIndex={0} role="region" aria-label="Documents table">
        <table><thead><tr><th>Document</th><th>Version</th><th>Department</th><th>Classification</th><th>Status</th>{admin && <th>Actions</th>}</tr></thead>
          <tbody>{filtered.map((doc) => <tr key={doc.artifact_id}>
            <td><div className="document-cell"><span className="section-icon"><Icon name="file" size={18} /></span><span><strong>{doc.title}</strong><small>{doc.artifact_id}</small></span></div></td>
            <td>{doc.version}</td><td>{doc.department}</td><td>{doc.classification}</td>
            <td><span className={`badge ${doc.status === "superseded" ? "badge-neutral" : "badge-teal"}`}>{doc.status}</span></td>
            {admin && <td><button className="icon-btn delete-btn" onClick={() => setSelected(doc)} aria-label={`Delete ${doc.artifact_id}`}><Icon name="trash" size={18} /></button></td>}
          </tr>)}</tbody>
        </table>
      </div>}
      {documents && <div className="table-foot">{filtered.length} of {documents.length} authorized documents</div>}
    </section>
    {admin && <section className="card mt-5">
      <div className="section-heading panel-heading"><span className="section-icon"><Icon name="clock" size={20} /></span><div><h2>Ingestion and deletion jobs</h2><p>Track jobs submitted from this browser session.</p></div></div>
      <ErrorNote error={jobError} />
      {jobs.length ? <div className="table-scroll" tabIndex={0} role="region" aria-label="Jobs table"><table>
        <thead><tr><th>Artifact</th><th>Operation</th><th>Status</th><th>Details</th></tr></thead>
        <tbody>{jobs.map((job) => <tr key={job.job_id}>
          <td>{job.artifact_id}</td><td className="capitalize">{job.operation}</td>
          <td><span className={`badge ${job.status === "failed" ? "badge-red" : job.status === "succeeded" ? "badge-teal" : "badge-neutral"}`}>{job.status}</span></td>
          <td>{job.error_code ? label(job.error_code) : "—"}</td>
        </tr>)}</tbody>
      </table></div> : pending ? <Loading>Loading recent jobs…</Loading> : <Empty icon="clock" title="No jobs yet">Submitted uploads and deletions will appear here.</Empty>}
    </section>}
    {upload && <UploadForm api={api} onClose={() => showUpload(false)} queued={(job) => { track(job); showUpload(false); }} />}
    {selected && <Modal title="Delete document revision" onClose={() => setSelected(null)}>
      <div className="dialog-body"><p>Withdraw <strong>{selected.artifact_id}</strong> from search and source access?</p>
        <div className="dialog-actions"><button className="btn btn-secondary" onClick={() => setSelected(null)}>Cancel</button>
          <button className="btn btn-danger" disabled={busyDelete} onClick={() => void remove()}>{busyDelete ? "Submitting…" : "Delete revision"}</button></div>
      </div>
    </Modal>}
  </>;
}

export function Documents({ api, identity, onLogin }: { api: Api; identity: Identity | null; onLogin: () => void }) {
  if (identity) return <Library api={api} identity={identity} />;
  return <><div className="page-title"><div><h1>Document Management</h1><p>Browse authorized files, revisions, and ingestion activity.</p></div></div>
    <LoginGate onLogin={onLogin}>Connect your Nova account to view the document library.</LoginGate></>;
}
