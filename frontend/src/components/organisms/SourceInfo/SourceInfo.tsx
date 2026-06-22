"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { Spinner } from "@/components/atoms/Spinner";
import { formatDateTime } from "@/lib/format";
import type { EmailSource } from "@/types";
import styles from "./SourceInfo.module.css";

export interface SourceInfoProps {
  /** Lazily fetches the source emails this row was extracted from. */
  fetcher: () => Promise<EmailSource[]>;
}

/**
 * Info button that, on click, opens a popover listing the source email threads a
 * CRM row (contact / coverage) was derived from. Provenance is deterministic — the
 * popover only renders what the backend linked, no AI involved.
 */
export function SourceInfo({ fetcher }: SourceInfoProps) {
  const [open, setOpen] = useState(false);
  const [sources, setSources] = useState<EmailSource[] | null>(null);
  const [loading, setLoading] = useState(false);
  const wrapRef = useRef<HTMLSpanElement>(null);

  const toggle = useCallback(
    (e: React.MouseEvent) => {
      e.stopPropagation();
      const next = !open;
      setOpen(next);
      if (next && sources === null && !loading) {
        setLoading(true);
        fetcher()
          .then(setSources)
          .catch(() => setSources([]))
          .finally(() => setLoading(false));
      }
    },
    [open, sources, loading, fetcher]
  );

  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => {
      if (wrapRef.current && !wrapRef.current.contains(e.target as Node)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    window.addEventListener("mousedown", onDown);
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("mousedown", onDown);
      window.removeEventListener("keydown", onKey);
    };
  }, [open]);

  return (
    <span className={styles.wrap} ref={wrapRef}>
      <button
        type="button"
        className={styles.btn}
        onClick={toggle}
        aria-label="View source emails"
        title="View source emails"
      >
        ⓘ
      </button>

      {open && (
        <div className={styles.popover} onClick={(e) => e.stopPropagation()}>
          <p className={styles.title}>Source emails</p>
          {loading ? (
            <div className={styles.loading}>
              <Spinner size="sm" />
            </div>
          ) : !sources || sources.length === 0 ? (
            <p className={styles.empty}>No linked source emails.</p>
          ) : (
            <ul className={styles.list}>
              {sources.map((s) => (
                <li key={s.thread_id} className={styles.item}>
                  <span className={styles.itemTop}>
                    <span className={styles.from}>{s.from_name || s.from_email || "Unknown sender"}</span>
                    <span className={styles.date}>{formatDateTime(s.date)}</span>
                  </span>
                  <span className={styles.subject}>{s.subject || "(no subject)"}</span>
                  <span className={styles.thread}>thread {s.thread_id}</span>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </span>
  );
}
