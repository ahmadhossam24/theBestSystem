"use client";
import { useEffect, useRef, useState } from "react";
import { displayError, op } from "../lib/org/realState.mjs";
export function Field({ label, children }) {
  return (
    <label className="field">
      {label}
      {children}
    </label>
  );
}
export function Loading({ children = "Loading…" }) {
  return (
    <div className="row muted" role="status">
      <span className="ops-spinner" />
      {children}
    </div>
  );
}
export function Notice({ text, error = false, warning = false }) {
  return text ? (
    <div
      role={error ? "alert" : "status"}
      className={"notice " + (error ? "error" : warning ? "warning" : "")}
    >
      {text}
    </div>
  ) : null;
}
export function Modal({ title, children, onClose, busy = false }) {
  const ref = useRef(null),
    closeRef = useRef(onClose),
    busyRef = useRef(busy);
  closeRef.current = onClose;
  busyRef.current = busy;
  useEffect(() => {
    const old = document.activeElement;
    ref.current?.focus();
    const fn = (e) => {
      if (e.key === "Escape" && !busyRef.current) closeRef.current();
      if (e.key === "Tab") {
        let a = [
          ...ref.current.querySelectorAll(
            "button:not([disabled]),input:not([disabled]),select:not([disabled]),textarea:not([disabled]),a[href]",
          ),
        ];
        if (!a.length) return;
        if (e.shiftKey && document.activeElement === a[0]) {
          e.preventDefault();
          a.at(-1).focus();
        } else if (!e.shiftKey && document.activeElement === a.at(-1)) {
          e.preventDefault();
          a[0].focus();
        }
      }
    };
    document.addEventListener("keydown", fn);
    return () => {
      document.removeEventListener("keydown", fn);
      old?.focus();
    };
  }, []);
  return (
    <div className="modal-backdrop">
      <section
        className="modal"
        tabIndex={-1}
        ref={ref}
        role="dialog"
        aria-modal="true"
        aria-label={title}
      >
        <div className="row between">
          <h2>{title}</h2>
          <button disabled={busy} onClick={onClose} aria-label="Close">
            ×
          </button>
        </div>
        {children}
      </section>
    </div>
  );
}
export function useRead(load, deps, { onError } = {}) {
  const [state, set] = useState({
    value: null,
    loading: true,
    error: "",
    status: 0,
  });
  const seq = useRef(0);
  useEffect(() => {
    let n = ++seq.current;
    set((s) => ({ ...s, loading: true, error: "" }));
    Promise.resolve()
      .then(load)
      .then((r) => {
        if (n !== seq.current) return;
        if (r.ok)
          set({ value: r.value, loading: false, error: "", status: 200 });
        else {
          set({
            value: null,
            loading: false,
            error: displayError(r),
            status: r.status,
          });
          onError?.(r);
        }
      })
      .catch(() => {
        if (n === seq.current)
          set({
            value: null,
            loading: false,
            error: "Unable to load.",
            status: 0,
          });
      });
    return () => {
      seq.current++;
    };
  }, deps);
  return state;
}
export function Pager({ page, size, total, onPage, onSize, disabled }) {
  const pages = Math.max(1, Math.ceil(total / size));
  return (
    <div className="row between">
      <div className="row">
        <label>
          Rows per page{" "}
          <select
            aria-label="Rows per page"
            value={size}
            disabled={disabled}
            onChange={(e) => onSize(+e.target.value)}
          >
            {[10, 50, 100, 200].map((n) => (
              <option key={n}>{n}</option>
            ))}
          </select>
        </label>
        <span className="muted">{total} matching rows</span>
      </div>
      <div className="row">
        <button disabled={disabled || page <= 1} onClick={() => onPage(1)}>
          First
        </button>
        <button
          disabled={disabled || page <= 1}
          onClick={() => onPage(page - 1)}
        >
          Previous
        </button>
        <span>
          Page {page} of {pages}
        </span>
        <button
          disabled={disabled || page >= pages}
          onClick={() => onPage(page + 1)}
        >
          Next
        </button>
        <button
          disabled={disabled || page >= pages}
          onClick={() => onPage(pages)}
        >
          Last
        </button>
      </div>
    </div>
  );
}
export function Confirmation({
  title,
  preview,
  commit,
  onClose,
  onDone,
  details,
}) {
  const [state, S] = useState({ phase: "loading" });
  const id = useRef(op());
  const [busy, B] = useState(false);
  useEffect(() => {
    let live = true;
    preview().then((r) => {
      if (live)
        S(
          r.ok
            ? { phase: "ready", value: r.value }
            : { phase: "error", error: displayError(r) },
        );
    });
    return () => {
      live = false;
    };
  }, []);
  async function run() {
    B(true);
    const r = await commit(state.value.previewToken, id.current);
    B(false);
    if (r.ok) {
      onDone(r.value);
      return;
    }
    S((s) => ({
      ...s,
      phase:
        r.code === "disconnected" || r.code === "unavailable"
          ? "ambiguous"
          : "error",
      error: displayError(r),
    }));
  }
  const data = state.value;
  return (
    <Modal title={title} busy={busy} onClose={onClose}>
      {state.phase === "loading" ? (
        <Loading>Checking selected records…</Loading>
      ) : null}
      <Notice text={state.error} error />
      {data && (
        <>
          <p>{details}</p>
          <div className="stack">
            {Object.entries(data)
              .filter(
                ([k, v]) =>
                  k !== "previewToken" &&
                  (typeof v === "number" || typeof v === "boolean"),
              )
              .map(([k, v]) => (
                <div key={k}>
                  {k.replace(/([A-Z])/g, " $1")}: <strong>{String(v)}</strong>
                </div>
              ))}
            {data.warnings &&
              Object.entries(data.warnings).map(([k, v]) => (
                <div key={k} className="notice warning">
                  {k.replace(/([A-Z])/g, " $1")}: {v}
                </div>
              ))}
          </div>
        </>
      )}
      <div className="row">
        <button disabled={busy} onClick={onClose}>
          Cancel
        </button>
        {["ready", "ambiguous"].includes(state.phase) && (
          <button
            className="primary"
            disabled={busy || data?.lockedCount > 0}
            onClick={run}
          >
            {busy
              ? "Saving…"
              : state.phase === "ambiguous"
                ? "Retry same operation"
                : "Confirm"}
          </button>
        )}
      </div>
    </Modal>
  );
}
