import { useEffect, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { AlertTriangle, CheckCircle2, Info, Loader2, X, XCircle } from "lucide-react";

export interface Toast {
  id: number;
  kind: "info" | "success" | "error";
  text: string;
}

export function LogoMark({ size = 36 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 40 40" aria-hidden="true" className="logo-mark">
      <defs>
        <linearGradient id="aec-logo-bg" x1="0" y1="0" x2="40" y2="40" gradientUnits="userSpaceOnUse">
          <stop offset="0" stopColor="#1e8a74" />
          <stop offset="1" stopColor="#0a4339" />
        </linearGradient>
      </defs>
      <rect width="40" height="40" rx="11" fill="url(#aec-logo-bg)" />
      <path
        d="M8.5 25.8h5.1l2.9-11.4 4.3 17.2 3.4-10.7 2.2 4.9h5.1"
        fill="none"
        stroke="#d7f78d"
        strokeWidth="2.6"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}

export function Spinner({ size = 16, className = "" }: { size?: number; className?: string }) {
  return <Loader2 size={size} className={`spin ${className}`} aria-label="加载中" />;
}

export function statusTone(status: string): "idle" | "active" | "wait" | "danger" | "good" {
  if (status === "completed" || status === "ready") return "good";
  if (status === "running" || status === "starting" || status === "queued" || status === "pending") return "active";
  if (status === "waiting_permission") return "wait";
  if (status === "error" || status === "failed") return "danger";
  return "idle";
}

export function StatusPill({ status, label, pulse = false }: { status: string; label: string; pulse?: boolean }) {
  const tone = statusTone(status);
  return (
    <span className={`status-pill tone-${tone}`}>
      <span className={`status-pill-dot ${pulse ? "pulse" : ""}`} />
      {label}
    </span>
  );
}

export function StatusDot({ status }: { status: string }) {
  return <span className={`status-dot dot-${statusTone(status)}`} aria-hidden="true" />;
}

export function Field({
  label,
  hint,
  children,
  required,
}: {
  label: string;
  hint?: ReactNode;
  children: ReactNode;
  required?: boolean;
}) {
  return (
    <label className="field">
      <span className="field-label">
        {label}
        {required ? <span className="field-req">*</span> : null}
      </span>
      {children}
      {hint ? <span className="field-hint">{hint}</span> : null}
    </label>
  );
}

export function ErrorBox({ children }: { children: ReactNode }) {
  return (
    <div className="alert-box alert-error">
      <AlertTriangle size={15} />
      <div>{children}</div>
    </div>
  );
}

export function InfoBox({ children }: { children: ReactNode }) {
  return (
    <div className="alert-box alert-info">
      <Info size={15} />
      <div>{children}</div>
    </div>
  );
}

export function Modal({
  title,
  subtitle,
  onClose,
  size = "md",
  children,
  headerExtra,
  ariaLabel,
}: {
  title: ReactNode;
  subtitle?: ReactNode;
  onClose: () => void;
  size?: "sm" | "md" | "lg" | "xl";
  children: ReactNode;
  headerExtra?: ReactNode;
  ariaLabel?: string;
}) {
  useEffect(() => {
    const handler = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", handler);
    return () => window.removeEventListener("keydown", handler);
  }, [onClose]);

  return createPortal(
    <div className="modal-overlay" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className={`modal modal-${size}`} role="dialog" aria-modal="true" aria-label={ariaLabel}>
        <div className="modal-head">
          <div className="modal-head-text">
            <div className="modal-title">{title}</div>
            {subtitle ? <div className="modal-subtitle">{subtitle}</div> : null}
          </div>
          <div className="modal-head-actions">
            {headerExtra}
            <button className="icon-btn" onClick={onClose} aria-label="关闭">
              <X size={18} />
            </button>
          </div>
        </div>
        <div className="modal-body">{children}</div>
      </div>
    </div>,
    document.body,
  );
}

export function ToastStack({ toasts, onDismiss }: { toasts: Toast[]; onDismiss: (id: number) => void }) {
  return createPortal(
    <div className="toast-stack">
      {toasts.map((toast) => (
        <div key={toast.id} className={`toast toast-${toast.kind}`}>
          {toast.kind === "success" ? <CheckCircle2 size={16} /> : toast.kind === "error" ? <XCircle size={16} /> : <Info size={16} />}
          <span>{toast.text}</span>
          <button className="toast-close" onClick={() => onDismiss(toast.id)} aria-label="关闭提示">
            <X size={14} />
          </button>
        </div>
      ))}
    </div>,
    document.body,
  );
}
