import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import { Api, messageFor, type Identity } from "./api";
import { Assistant } from "./pages/Assistant";
import { Documents } from "./pages/Documents";
import { Evaluation } from "./pages/Evaluation";
import { Monitoring } from "./pages/Monitoring";
import { BrandMark, ErrorNote, Icon, Modal, type IconName } from "./ui";

const PAGES = {
  assistant: { label: "Knowledge Assistant", icon: "assistant" },
  documents: { label: "Document Management", icon: "folder" },
  evaluation: { label: "Evaluation Dashboard", icon: "chart" },
  monitoring: { label: "System Monitoring", icon: "pulse" },
} as const satisfies Record<string, { label: string; icon: IconName }>;
type Page = keyof typeof PAGES;
function currentPage(): Page {
  const selection = location.hash.slice(1);
  return Object.prototype.hasOwnProperty.call(PAGES, selection) ? selection as Page : "assistant";
}

function Login({ onClose, onConnect }: { onClose: () => void; onConnect: (token: string, identity: Identity) => void }) {
  const [token, setToken] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const request = useRef<AbortController | null>(null);
  useEffect(() => () => request.current?.abort(), []);
  async function submit(event: FormEvent) {
    event.preventDefault();
    const controller = new AbortController();
    request.current = controller;
    setError(null); setBusy(true);
    try {
      const value = token.trim();
      const session = await new Api(value).session(controller.signal);
      if (!controller.signal.aborted) onConnect(value, session);
    } catch (failure) {
      if (!controller.signal.aborted) { setError(messageFor(failure)); setBusy(false); }
    }
  }
  return <Modal title="Sign in to Nova DocIntel" onClose={onClose}>
    <form className="dialog-body compact-form" onSubmit={submit}>
      <p className="muted text-sm">Enter a Nova access token issued by your workspace administrator.</p>
      <ErrorNote error={error} />
      <label className="field">Access token<input type="password" autoComplete="off" spellCheck={false} required maxLength={4096}
        value={token} onChange={(event) => setToken(event.target.value)} /></label>
      <div className="dialog-actions"><button type="button" className="btn btn-secondary" onClick={onClose}>Cancel</button>
        <button type="submit" className="btn btn-primary" disabled={busy || !token.trim()}>{busy ? "Verifying…" : "Sign in"} <Icon name="arrow" size={17} /></button></div>
    </form>
  </Modal>;
}

type Authentication = { token: string; identity: Identity };

export default function App() {
  const [page, setPage] = useState<Page>(currentPage);
  const [auth, setAuth] = useState<Authentication | null>(null);
  const [signIn, setSignIn] = useState(false);
  const [sessionMessage, setSessionMessage] = useState<string | null>(null);
  const [live, setLive] = useState<"connecting" | "online" | "offline">("connecting");
  const [mobileNav, setMobileNav] = useState(false);
  const main = useRef<HTMLElement>(null);

  const expire = useCallback((token: string) => {
    setAuth((previous) => previous?.token === token ? null : previous);
  }, []);
  const api = useMemo(() => new Api(auth?.token, auth ? () => {
    expire(auth.token);
    setSessionMessage("Your session expired or is no longer valid. Sign in again.");
  } : undefined), [auth, expire]);
  const identity = auth?.identity ?? null;

  useEffect(() => {
    if (!auth) return;
    const token = auth.token;
    const timer = window.setTimeout(() => {
      expire(token);
      setSessionMessage("Your session expired. Sign in again.");
    }, Math.max(0, auth.identity.exp * 1000 - Date.now()));
    return () => window.clearTimeout(timer);
  }, [auth, expire]);

  useEffect(() => {
    const change = () => {
      setPage(currentPage());
      setMobileNav(false);
      window.requestAnimationFrame(() => { window.scrollTo(0, 0); main.current?.focus({ preventScroll: true }); });
    };
    window.addEventListener("hashchange", change);
    return () => window.removeEventListener("hashchange", change);
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    let timer: number | undefined;
    async function probe() {
      const timeout = AbortSignal.timeout(6000);
      try {
        await new Api().live(AbortSignal.any([controller.signal, timeout]));
        if (!controller.signal.aborted) setLive("online");
      } catch {
        if (!controller.signal.aborted) setLive("offline");
      }
      if (!controller.signal.aborted) timer = window.setTimeout(probe, 30000);
    }
    void probe();
    return () => { controller.abort(); window.clearTimeout(timer); };
  }, []);

  const onLogin = () => setSignIn(true);
  const navigation = (Object.keys(PAGES) as Page[]).filter((key) =>
    key !== "evaluation" || !identity || identity.role === "admin" || identity.role === "engineer");
  const pages = {
    assistant: <Assistant api={api} identity={identity} onLogin={onLogin} />,
    documents: <Documents api={api} identity={identity} onLogin={onLogin} />,
    evaluation: <Evaluation api={api} identity={identity} onLogin={onLogin} />,
    monitoring: <Monitoring api={api} identity={identity} onLogin={onLogin} />,
  };
  return <div className="app-shell">
    <a className="skip" href="#main-content" onClick={(event) => { event.preventDefault(); main.current?.focus(); }}>Skip to content</a>
    <aside className="sidebar">
      <a className="brand" href="#assistant" aria-label="Nova DocIntel home"><BrandMark /><span><strong>Nova DocIntel</strong><small>Nova Manufacturing</small></span></a>
      <button type="button" className="mobile-menu icon-btn" aria-label="Toggle navigation" aria-expanded={mobileNav} aria-controls="primary-nav"
        onClick={() => setMobileNav(!mobileNav)}><Icon name={mobileNav ? "close" : "menu"} /></button>
      <nav id="primary-nav" aria-label="Workspace navigation" className={mobileNav ? "navigation is-open" : "navigation"}>
        <p>Workspace</p>
        {navigation.map((item) => <a key={item} href={`#${item}`} aria-current={page === item ? "page" : undefined}
          onClick={() => setMobileNav(false)}>
          <Icon name={PAGES[item].icon} size={19}/><span>{PAGES[item].label}</span>
        </a>)}
      </nav>
      <div className="sidebar-foot">
        <div className="side-environment"><Icon name="lock" size={16}/><span>Synthetic workspace</span></div>
      </div>
    </aside>
    <div className="workspace">
      <header className="topbar">
        <div className="breadcrumb"><span>Workspace</span><span aria-hidden="true">/</span><strong>{PAGES[page].label}</strong></div>
        <div className="top-actions">
          <span className={`connection ${live === "online" ? "connection-online" : live === "offline" ? "connection-offline" : ""}`}><i aria-hidden="true" />{live === "online" ? "API online" : live === "offline" ? "API offline" : "Connecting"}</span>
          {identity ? <div className="account"><span><strong>{identity.sub}</strong><small>{identity.role}</small></span>
            <button type="button" className="icon-btn" aria-label="Sign out" onClick={() => { setAuth(null); setSessionMessage(null); }}><Icon name="exit" size={18}/></button>
          </div> : <button className="btn btn-secondary sign-in" type="button" onClick={onLogin}><Icon name="lock" size={16} />Sign in</button>}
        </div>
      </header>
      <main id="main-content" ref={main} tabIndex={-1} className="content" key={`${page}:${identity?.sub ?? "guest"}`}>
        <ErrorNote error={sessionMessage} />
        {pages[page]}
      </main>
    </div>
    {signIn && <Login onClose={() => setSignIn(false)} onConnect={(token, session) => {
      setAuth({ token, identity: session }); setSignIn(false); setSessionMessage(null);
      window.requestAnimationFrame(() => main.current?.focus({ preventScroll: true }));
    }} />}
  </div>;
}
