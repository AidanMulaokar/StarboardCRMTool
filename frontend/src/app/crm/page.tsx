"use client";

import { useCallback, useEffect, useState } from "react";
import {
  fetchCompanies,
  fetchContacts,
  fetchContactSources,
  fetchCoverage,
  fetchCoverageSources,
  fetchStats,
} from "@/lib/api";
import { formatRate, formatDateTime } from "@/lib/format";
import { Badge } from "@/components/atoms/Badge";
import { Spinner } from "@/components/atoms/Spinner";
import { CompanyDrawer } from "@/components/organisms/CompanyDrawer";
import { SourceInfo } from "@/components/organisms/SourceInfo";
import type { Company, Contact, CoverageRow, Stats } from "@/types";
import styles from "./page.module.css";

// ── Shared rate cell ──────────────────────────────────────────────────────────

function RateCell({ row }: { row: CoverageRow }) {
  const rate = formatRate(row);
  if (rate) return <span className={styles.rate}>{rate}</span>;
  if (row.has_direct_rate) return <Badge label="Quoted" variant="warning" />;
  return <span className={styles.muted}>—</span>;
}

// ── Stats bar ─────────────────────────────────────────────────────────────────

function StatsBar({ stats }: { stats: Stats | null }) {
  if (!stats) return null;
  return (
    <div className={styles.statsBar}>
      <StatCard label="Companies" value={stats.companies} />
      <StatCard label="Vendors" value={stats.vendors} />
      <StatCard label="Customers" value={stats.customers} />
      <StatCard label="Contacts" value={stats.contacts} />
      <StatCard label="Coverage rows" value={stats.coverage_rows} />
    </div>
  );
}

function StatCard({ label, value }: { label: string; value: number }) {
  return (
    <div className={styles.statCard}>
      <span className={styles.statValue}>{value.toLocaleString()}</span>
      <span className={styles.statLabel}>{label}</span>
    </div>
  );
}

// ── Companies tab ─────────────────────────────────────────────────────────────

const SERVICE_TYPES = ["Ocean FCL", "Ocean LCL", "Air", "Drayage", "Cartage"];

function CompaniesTab({ onSelect }: { onSelect: (id: string) => void }) {
  const [rows, setRows] = useState<Company[]>([]);
  const [filter, setFilter] = useState<"" | "Vendor" | "Customer">("");
  const [search, setSearch] = useState("");
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    setLoading(true);
    fetchCompanies(filter || undefined)
      .then(setRows)
      .finally(() => setLoading(false));
  }, [filter]);

  const visible = search
    ? rows.filter((c) => c.name.toLowerCase().includes(search.toLowerCase()))
    : rows;

  return (
    <div className={styles.tabBody}>
      <div className={styles.toolbar}>
        <input
          className={styles.searchInput}
          placeholder="Search companies…"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
        />
        <div className={styles.filterGroup}>
          {(["", "Vendor", "Customer"] as const).map((v) => (
            <button
              key={v}
              className={`${styles.filterBtn} ${filter === v ? styles.filterActive : ""}`}
              onClick={() => setFilter(v)}
            >
              {v || "All"}
            </button>
          ))}
        </div>
      </div>

      {loading ? (
        <div className={styles.loading}><Spinner /></div>
      ) : (
        <div className={styles.tableWrap}>
          <table className={styles.table}>
            <thead>
              <tr>
                <th>Name</th>
                <th>Type</th>
                <th>Contacts</th>
                <th>Coverage rows</th>
              </tr>
            </thead>
            <tbody>
              {visible.length === 0 ? (
                <tr><td colSpan={4} className={styles.empty}>No companies found</td></tr>
              ) : (
                visible.map((c) => (
                  <tr key={c.id} className={styles.clickable} onClick={() => onSelect(c.id)}>
                    <td className={styles.nameCell}>{c.name}</td>
                    <td>
                      <Badge
                        label={c.entity_type}
                        variant={c.entity_type === "Vendor" ? "vendor" : "customer"}
                      />
                    </td>
                    <td>{c.contact_count}</td>
                    <td>{c.entity_type === "Vendor" ? c.coverage_count : "—"}</td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

// ── Contacts tab ──────────────────────────────────────────────────────────────

function ContactsTab({ onSelect }: { onSelect: (id: string) => void }) {
  const [rows, setRows] = useState<Contact[]>([]);
  const [search, setSearch] = useState("");
  const [loading, setLoading] = useState(true);
  const [debounced, setDebounced] = useState("");

  useEffect(() => {
    const t = setTimeout(() => setDebounced(search), 300);
    return () => clearTimeout(t);
  }, [search]);

  useEffect(() => {
    setLoading(true);
    fetchContacts(debounced || undefined)
      .then(setRows)
      .finally(() => setLoading(false));
  }, [debounced]);

  return (
    <div className={styles.tabBody}>
      <div className={styles.toolbar}>
        <input
          className={styles.searchInput}
          placeholder="Search by name, email or company…"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
        />
      </div>

      {loading ? (
        <div className={styles.loading}><Spinner /></div>
      ) : (
        <div className={styles.tableWrap}>
          <table className={styles.table}>
            <thead>
              <tr>
                <th>Name</th>
                <th>Email</th>
                <th>Company</th>
                <th>Type</th>
                <th>Pricing agent</th>
                <th>Updated</th>
                <th>Source</th>
              </tr>
            </thead>
            <tbody>
              {rows.length === 0 ? (
                <tr><td colSpan={7} className={styles.empty}>No contacts found</td></tr>
              ) : (
                rows.map((c) => (
                  <tr key={c.id} className={styles.clickable} onClick={() => onSelect(c.company_id)}>
                    <td>{c.name}</td>
                    <td className={styles.mono}>{c.email}</td>
                    <td>{c.company_name}</td>
                    <td>
                      <Badge
                        label={c.entity_type}
                        variant={c.entity_type === "Vendor" ? "vendor" : "customer"}
                      />
                    </td>
                    <td>{c.is_pricing_agent ? <Badge label="Yes" variant="success" /> : <span className={styles.muted}>—</span>}</td>
                    <td className={styles.muted}>{formatDateTime(c.updated_at)}</td>
                    <td><SourceInfo fetcher={() => fetchContactSources(c.id)} /></td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

// ── Coverage tab ──────────────────────────────────────────────────────────────

function CoverageTab({ onSelect }: { onSelect: (id: string) => void }) {
  const [rows, setRows] = useState<CoverageRow[]>([]);
  const [service, setService] = useState("");
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    setLoading(true);
    fetchCoverage(service ? { service_type: service } : undefined)
      .then(setRows)
      .finally(() => setLoading(false));
  }, [service]);

  return (
    <div className={styles.tabBody}>
      <div className={styles.toolbar}>
        <select
          className={styles.select}
          value={service}
          onChange={(e) => setService(e.target.value)}
        >
          <option value="">All service types</option>
          {SERVICE_TYPES.map((s) => (
            <option key={s} value={s}>{s}</option>
          ))}
        </select>
        <span className={styles.rowCount}>{rows.length.toLocaleString()} rows</span>
      </div>

      {loading ? (
        <div className={styles.loading}><Spinner /></div>
      ) : (
        <div className={styles.tableWrap}>
          <table className={styles.table}>
            <thead>
              <tr>
                <th>Vendor</th>
                <th>Service</th>
                <th>Country</th>
                <th>Province</th>
                <th>Direction</th>
                <th>Rate</th>
                <th>Updated</th>
                <th>Source</th>
              </tr>
            </thead>
            <tbody>
              {rows.length === 0 ? (
                <tr><td colSpan={8} className={styles.empty}>No coverage data</td></tr>
              ) : (
                rows.map((r) => (
                  <tr key={r.id} className={styles.clickable} onClick={() => onSelect(r.vendor_id)}>
                    <td>{r.vendor_name}</td>
                    <td><Badge label={r.service_type} variant="info" /></td>
                    <td>{r.country} <span className={styles.countryCode}>{r.country_code}</span></td>
                    <td>{r.province ? `${r.province} (${r.province_code})` : <span className={styles.muted}>—</span>}</td>
                    <td><Badge label={r.direction} variant="default" /></td>
                    <td><RateCell row={r} /></td>
                    <td className={styles.muted}>{formatDateTime(r.updated_at)}</td>
                    <td><SourceInfo fetcher={() => fetchCoverageSources(r.id)} /></td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

// ── Page ──────────────────────────────────────────────────────────────────────

type Tab = "companies" | "contacts" | "coverage";

export default function CRMPage() {
  const [tab, setTab] = useState<Tab>("companies");
  const [stats, setStats] = useState<Stats | null>(null);
  const [selectedCompanyId, setSelectedCompanyId] = useState<string | null>(null);

  useEffect(() => {
    fetchStats().then(setStats).catch(() => {});
  }, []);

  return (
    <div className={styles.page}>
      <div className={styles.pageHeader}>
        <h1 className={styles.heading}>CRM</h1>
        <StatsBar stats={stats} />
      </div>

      <div className={styles.tabs}>
        {(["companies", "contacts", "coverage"] as Tab[]).map((t) => (
          <button
            key={t}
            className={`${styles.tabBtn} ${tab === t ? styles.tabActive : ""}`}
            onClick={() => setTab(t)}
          >
            {t.charAt(0).toUpperCase() + t.slice(1)}
          </button>
        ))}
      </div>

      {tab === "companies" && <CompaniesTab onSelect={setSelectedCompanyId} />}
      {tab === "contacts"  && <ContactsTab onSelect={setSelectedCompanyId} />}
      {tab === "coverage"  && <CoverageTab onSelect={setSelectedCompanyId} />}

      <CompanyDrawer
        companyId={selectedCompanyId}
        onClose={() => setSelectedCompanyId(null)}
      />
    </div>
  );
}
