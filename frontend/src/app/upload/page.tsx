"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { fetchJob, fetchJobs, uploadCorpus } from "@/lib/api";
import { Badge } from "@/components/atoms/Badge";
import { Spinner } from "@/components/atoms/Spinner";
import type { Job, JobDetail, LogEntry, RunMetrics } from "@/types";
import styles from "./page.module.css";

const fmtNum = (n: number | undefined) => (n ?? 0).toLocaleString();
const fmtCost = (n: number | undefined) => `$${(n ?? 0).toFixed(4)}`;

const STAGE_ORDER = [
  "Unpacking corpus",
  "Cleaning emails",
  "Resolving entities",
  "Analyzing vendor coverage",
  "Updating database",
  "Complete",
];

function statusVariant(status: string) {
  if (status === "complete") return "success";
  if (status === "failed") return "error";
  if (status === "running") return "info";
  return "default";
}

function stageIndex(stage: string | null): number {
  if (!stage) return -1;
  return STAGE_ORDER.findIndex((s) => stage.startsWith(s));
}

function formatTs(iso: string) {
  return new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
}

// ── Metrics panel ───────────────────────────────────────────────────────────────

function MetricsPanel({ metrics }: { metrics: RunMetrics }) {
  if (!metrics || Object.keys(metrics).length === 0) return null;
  const { unpack, clean, stage1, stage2, totals } = metrics;

  return (
    <div className={styles.metrics}>
      <p className={styles.metricsTitle}>Observability</p>
      <table className={styles.metricsTable}>
        <thead>
          <tr>
            <th>Step</th>
            <th>Chars</th>
            <th>In tok</th>
            <th>Out tok</th>
            <th>Cost</th>
          </tr>
        </thead>
        <tbody>
          {unpack && (
            <tr>
              <td>Unpack ({fmtNum(unpack.eml_files)} emails)</td>
              <td>{fmtNum(unpack.raw_chars)}</td>
              <td className={styles.metricMuted}>—</td>
              <td className={styles.metricMuted}>—</td>
              <td className={styles.metricMuted}>—</td>
            </tr>
          )}
          {clean && (
            <tr>
              <td>Clean ({fmtNum(clean.txt_files)} threads)</td>
              <td>{fmtNum(clean.cleaned_chars)}</td>
              <td className={styles.metricMuted}>—</td>
              <td className={styles.metricMuted}>—</td>
              <td className={styles.metricMuted}>—</td>
            </tr>
          )}
          {stage1 && (
            <tr>
              <td>Resolve entities</td>
              <td>{fmtNum(stage1.chars_processed)}</td>
              <td>{fmtNum(stage1.input_tokens)}</td>
              <td>{fmtNum(stage1.output_tokens)}</td>
              <td>{fmtCost(stage1.cost_usd)}</td>
            </tr>
          )}
          {stage2 && (
            <tr>
              <td>Vendor coverage</td>
              <td>{fmtNum(stage2.chars_processed)}</td>
              <td>{fmtNum(stage2.input_tokens)}</td>
              <td>{fmtNum(stage2.output_tokens)}</td>
              <td>{fmtCost(stage2.cost_usd)}</td>
            </tr>
          )}
          {totals && (
            <tr className={styles.metricsTotal}>
              <td>Total</td>
              <td>{fmtNum(totals.chars_processed)}</td>
              <td>{fmtNum(totals.input_tokens)}</td>
              <td>{fmtNum(totals.output_tokens)}</td>
              <td>{fmtCost(totals.cost_usd)}</td>
            </tr>
          )}
        </tbody>
      </table>
    </div>
  );
}

// ── Job status panel ──────────────────────────────────────────────────────────

function JobPanel({ jobId, onComplete }: { jobId: string; onComplete: () => void }) {
  const [job, setJob] = useState<JobDetail | null>(null);
  const logRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    let stopped = false;

    async function poll() {
      while (!stopped) {
        try {
          const j = await fetchJob(jobId);
          setJob(j);
          if (j.status === "complete" || j.status === "failed") {
            onComplete();
            break;
          }
        } catch {
          // swallow — backend may be starting
        }
        await new Promise((r) => setTimeout(r, 2000));
      }
    }

    poll();
    return () => { stopped = true; };
  }, [jobId, onComplete]);

  useEffect(() => {
    if (logRef.current) {
      logRef.current.scrollTop = logRef.current.scrollHeight;
    }
  }, [job?.log]);

  if (!job) return <div className={styles.loading}><Spinner size="lg" /></div>;

  const idx = stageIndex(job.stage);

  return (
    <div className={styles.jobPanel}>
      <div className={styles.jobHeader}>
        <div>
          <p className={styles.jobId}>Job {job.id.slice(0, 8)}…</p>
          <p className={styles.jobStage}>{job.stage ?? "—"}</p>
        </div>
        <div className={styles.jobMeta}>
          <Badge label={job.status} variant={statusVariant(job.status)} />
          {job.status === "running" && <Spinner size="sm" />}
        </div>
      </div>

      {/* Stage progress */}
      <div className={styles.stages}>
        {STAGE_ORDER.map((s, i) => (
          <div
            key={s}
            className={`${styles.stageRow} ${i < idx ? styles.stageDone : ""} ${i === idx ? styles.stageActive : ""}`}
          >
            <span className={styles.stageDot} />
            <span className={styles.stageLabel}>{s}</span>
          </div>
        ))}
      </div>

      {/* Observability metrics */}
      <MetricsPanel metrics={job.metrics} />

      {/* Log feed */}
      <div className={styles.logWrap} ref={logRef}>
        {job.log.length === 0 ? (
          <p className={styles.logEmpty}>Waiting for first update…</p>
        ) : (
          job.log.map((entry: LogEntry, i: number) => (
            <div key={i} className={styles.logRow}>
              <span className={styles.logTs}>{formatTs(entry.ts)}</span>
              <span className={styles.logMsg}>{entry.message}</span>
            </div>
          ))
        )}
      </div>

      {job.status === "complete" && (
        <a href="/crm" className={styles.crmLink}>View CRM →</a>
      )}
    </div>
  );
}

// ── Upload zone ───────────────────────────────────────────────────────────────

function UploadZone({ onJobStarted }: { onJobStarted: (id: string) => void }) {
  const [dragging, setDragging] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const inputRef = useRef<HTMLInputElement>(null);

  const handleFile = useCallback(async (file: File) => {
    if (!file.name.endsWith(".zip")) {
      setError("Please upload a .zip file containing .eml files.");
      return;
    }
    setError(null);
    setUploading(true);
    try {
      const { job_id } = await uploadCorpus(file);
      onJobStarted(job_id);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setUploading(false);
    }
  }, [onJobStarted]);

  const onDrop = useCallback((e: React.DragEvent) => {
    e.preventDefault();
    setDragging(false);
    const file = e.dataTransfer.files[0];
    if (file) handleFile(file);
  }, [handleFile]);

  return (
    <div
      className={`${styles.dropZone} ${dragging ? styles.dragging : ""}`}
      onDragOver={(e) => { e.preventDefault(); setDragging(true); }}
      onDragLeave={() => setDragging(false)}
      onDrop={onDrop}
      onClick={() => inputRef.current?.click()}
    >
      <input
        ref={inputRef}
        type="file"
        accept=".zip"
        hidden
        onChange={(e) => {
          const f = e.target.files?.[0];
          if (f) handleFile(f);
        }}
      />
      {uploading ? (
        <>
          <Spinner size="lg" />
          <p className={styles.dropLabel}>Uploading…</p>
        </>
      ) : (
        <>
          <span className={styles.dropIcon}>📦</span>
          <p className={styles.dropLabel}>Drop corpus .zip here</p>
          <p className={styles.dropHint}>or click to browse — must contain .eml files</p>
        </>
      )}
      {error && <p className={styles.dropError}>{error}</p>}
    </div>
  );
}

// ── Job history list ──────────────────────────────────────────────────────────

function JobHistory({ jobs, activeId, onSelect }: { jobs: Job[]; activeId: string | null; onSelect: (id: string) => void }) {
  if (jobs.length === 0) return <p className={styles.noJobs}>No runs yet.</p>;
  return (
    <ul className={styles.jobList}>
      {jobs.map((j) => (
        <li
          key={j.id}
          className={`${styles.jobItem} ${j.id === activeId ? styles.jobItemActive : ""}`}
          onClick={() => onSelect(j.id)}
        >
          <div className={styles.jobItemTop}>
            <span className={styles.jobItemId}>{j.id.slice(0, 8)}…</span>
            <Badge label={j.status} variant={statusVariant(j.status)} />
          </div>
          <span className={styles.jobItemStage}>{j.stage ?? "—"}</span>
          <span className={styles.jobItemDate}>{new Date(j.created_at).toLocaleString()}</span>
        </li>
      ))}
    </ul>
  );
}

// ── Page ──────────────────────────────────────────────────────────────────────

export default function UploadPage() {
  const [jobs, setJobs] = useState<Job[]>([]);
  const [activeJobId, setActiveJobId] = useState<string | null>(null);

  const refreshJobs = useCallback(async () => {
    try {
      const j = await fetchJobs();
      setJobs(j);
    } catch {
      // backend may not be up yet
    }
  }, []);

  useEffect(() => {
    refreshJobs();
  }, [refreshJobs]);

  const handleJobStarted = useCallback((id: string) => {
    setActiveJobId(id);
    refreshJobs();
  }, [refreshJobs]);

  return (
    <div className={styles.page}>
      <div className={styles.left}>
        <h1 className={styles.heading}>Import Corpus</h1>
        <p className={styles.subheading}>
          Upload a ZIP archive of .eml files. The pipeline will clean the emails,
          resolve entities via AI, extract vendor coverage, and populate the CRM.
        </p>
        <UploadZone onJobStarted={handleJobStarted} />

        <div className={styles.historyHeader}>
          <h2 className={styles.sectionTitle}>Recent runs</h2>
          <button className={styles.refreshBtn} onClick={refreshJobs}>↻ Refresh</button>
        </div>
        <JobHistory jobs={jobs} activeId={activeJobId} onSelect={setActiveJobId} />
      </div>

      <div className={styles.right}>
        {activeJobId ? (
          <JobPanel jobId={activeJobId} onComplete={refreshJobs} />
        ) : (
          <div className={styles.emptyPanel}>
            <span className={styles.emptyIcon}>🔍</span>
            <p>Select a run to see progress</p>
          </div>
        )}
      </div>
    </div>
  );
}
