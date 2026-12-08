import { useEffect, useRef, type ReactNode } from "react";

const paths = {
  assistant: <><path d="M20 11.5a7.5 7.5 0 0 1-7.5 7.5H6l-3 2v-5a7.5 7.5 0 0 1 2-12h7.5a7.5 7.5 0 0 1 7.5 7.5Z"/><path d="M7.5 11h7m-7 3h4"/></>,
  file: <><path d="M6 3h9l4 4v14H6z"/><path d="M14 3v5h5m-9 5h5m-5 4h5"/></>,
  chart: <><path d="M3 3v17h18M8 16v-4m5 4V8m5 8V5"/></>,
  pulse: <><path d="M2 12h5l3-7 4 14 3-7h5"/></>,
  lock: <><rect x="5" y="10" width="14" height="11" rx="2"/><path d="M8 10V7a4 4 0 0 1 8 0v3m-4 5v2"/></>,
  arrow: <path d="M4 12h15m-5-5 5 5-5 5"/>,
  upRight: <path d="M6 18 18 6M8 6h10v10"/>,
  search: <><circle cx="10.5" cy="10.5" r="5.5"/><path d="m15 15 5 5"/></>,
  close: <path d="m6 6 12 12M18 6 6 18"/>,
  menu: <path d="M4 6h16M4 12h16M4 18h16"/>,
  upload: <path d="M12 16V4m-5 5 5-5 5 5M4 16v4h16v-4"/>,
  download: <path d="M12 4v12m-5-5 5 5 5-5M4 17v3h16v-3"/>,
  refresh: <><path d="M20 9a8 8 0 0 0-14-2L3 10m0-5v5h5m12 4-3 3a8 8 0 0 1-13-2m16 4v-5h-5"/></>,
  check: <path d="m5 13 4 4L19 7"/>,
  warning: <><path d="M12 3 2 20h20L12 3Z"/><path d="M12 9v4m0 3h.01"/></>,
  clock: <><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/></>,
  trash: <path d="M3 6h18M9 6V3h6v3m4 0-1 15H6L5 6m5 4v7m4-7v7"/>,
  chevron: <path d="m6 9 6 6 6-6"/>,
  exit: <path d="M10 3H4v18h6m-1-9h12m-4-4 4 4-4 4"/>,
  folder: <path d="M3 6h7l2 2h9v12H3z"/>,
  layers: <path d="m12 3 9 5-9 5-9-5zm-9 9 9 5 9-5M3 16l9 5 9-5"/>,
};
export type IconName = keyof typeof paths;
export function Icon({ name, size = 20 }: { name: IconName; size?: number }) {
  return <svg aria-hidden="true" focusable="false" width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor"
    strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round">{paths[name]}</svg>;
}

export function BrandMark() {
  return <span aria-hidden="true" className="brand-mark"><span /><span /><span /></span>;
}

export function Empty({ icon, title, children }: { icon: IconName; title: string; children?: ReactNode }) {
  return <div className="empty">
    <span className="empty-icon"><Icon name={icon} size={22} /></span>
    <h3>{title}</h3>
    {children && <div className="empty-note">{children}</div>}
  </div>;
}

export function Loading({ children = "Loading…" }: { children?: ReactNode }) {
  return <p className="loading" role="status"><span className="spinner" aria-hidden="true" />{children}</p>;
}

export function ErrorNote({ error }: { error: string | null }) {
  return error ? <div className="notice notice-error" role="alert"><Icon name="warning" size={18} /><span>{error}</span></div> : null;
}

export function Modal({ title, children, onClose, wide = false }: {
  title: string; children: ReactNode; onClose: () => void; wide?: boolean;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const node = dialog.current;
    const previous = document.activeElement;
    node?.showModal();
    return () => {
      node?.close();
      if (previous instanceof HTMLElement) previous.focus();
    };
  }, []);
  return <dialog ref={dialog} className={wide ? "dialog dialog-wide" : "dialog"} aria-labelledby="modal-heading"
    onCancel={(event) => { event.preventDefault(); onClose(); }}>
    <div className="dialog-heading">
      <h2 id="modal-heading">{title}</h2>
      <button className="icon-btn" type="button" aria-label="Close dialog" onClick={onClose}><Icon name="close" /></button>
    </div>
    {children}
  </dialog>;
}

export function LoginGate({ onLogin, children }: { onLogin: () => void; children: string }) {
  return <div className="card"><Empty icon="lock" title="Sign in to continue">
    <p>{children}</p><button className="btn btn-primary mt-4" onClick={onLogin}>Sign in <Icon name="arrow" size={17} /></button>
  </Empty></div>;
}
