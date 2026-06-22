import type {
  Company,
  CompanyDetail,
  Contact,
  CoverageRow,
  EmailSource,
  Job,
  JobDetail,
  Stats,
} from "@/types";

const BASE = "/api";

async function get<T>(path: string): Promise<T> {
  const res = await fetch(`${BASE}${path}`, { cache: "no-store" });
  if (!res.ok) throw new Error(`GET ${path} → ${res.status}`);
  return res.json() as Promise<T>;
}

export async function uploadCorpus(file: File): Promise<{ job_id: string }> {
  const fd = new FormData();
  fd.append("file", file);
  const res = await fetch(`${BASE}/upload`, { method: "POST", body: fd });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ error: "Upload failed" }));
    throw new Error((err as { error: string }).error ?? "Upload failed");
  }
  return res.json();
}

export const fetchJobs = () => get<Job[]>("/jobs");
export const fetchJob  = (id: string) => get<JobDetail>(`/jobs/${id}`);
export const fetchStats = () => get<Stats>("/stats");

export const fetchCompanies = (entityType?: string) =>
  get<Company[]>(`/companies${entityType ? `?entity_type=${entityType}` : ""}`);

export const fetchCompany = (id: string) => get<CompanyDetail>(`/companies/${id}`);

export const fetchContacts = (q?: string) =>
  get<Contact[]>(`/contacts${q ? `?q=${encodeURIComponent(q)}` : ""}`);

export const fetchCoverage = (params?: { service_type?: string; country?: string; vendor_id?: string }) => {
  const qs = new URLSearchParams(
    Object.fromEntries(Object.entries(params ?? {}).filter(([, v]) => v))
  ).toString();
  return get<CoverageRow[]>(`/coverage${qs ? `?${qs}` : ""}`);
};

export const fetchContactSources = (id: string) =>
  get<EmailSource[]>(`/contacts/${id}/sources`);

export const fetchCoverageSources = (id: string) =>
  get<EmailSource[]>(`/coverage/${id}/sources`);
