"use client";

import { useEffect, useState } from "react";
import { fetchCompany, fetchContactSources, fetchCoverageSources } from "@/lib/api";
import { formatRate, formatDateTime } from "@/lib/format";
import { Badge } from "@/components/atoms/Badge";
import { Spinner } from "@/components/atoms/Spinner";
import { SourceInfo } from "@/components/organisms/SourceInfo";
import type { CompanyDetail } from "@/types";
import styles from "./CompanyDrawer.module.css";

export interface CompanyDrawerProps {
  companyId: string | null;
  onClose: () => void;
}

export function CompanyDrawer({ companyId, onClose }: CompanyDrawerProps) {
  const [company, setCompany] = useState<CompanyDetail | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    if (!companyId) {
      setCompany(null);
      return;
    }
    setLoading(true);
    fetchCompany(companyId)
      .then(setCompany)
      .catch(() => setCompany(null))
      .finally(() => setLoading(false));
  }, [companyId]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    if (companyId) window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [companyId, onClose]);

  if (!companyId) return null;

  const isVendor = company?.entity_type === "Vendor";

  return (
    <div className={styles.overlay} onClick={onClose}>
      <aside className={styles.drawer} onClick={(e) => e.stopPropagation()}>
        <header className={styles.header}>
          <div className={styles.headerMain}>
            {loading || !company ? (
              <span className={styles.title}>Loading…</span>
            ) : (
              <>
                <span className={styles.title}>{company.name}</span>
                <Badge
                  label={company.entity_type}
                  variant={isVendor ? "vendor" : "customer"}
                />
              </>
            )}
          </div>
          <button className={styles.closeBtn} onClick={onClose} aria-label="Close">×</button>
        </header>

        {loading || !company ? (
          <div className={styles.loading}><Spinner size="lg" /></div>
        ) : (
          <div className={styles.body}>
            {/* Contacts */}
            <section className={styles.section}>
              <h3 className={styles.sectionTitle}>
                Contacts <span className={styles.count}>{company.contacts.length}</span>
              </h3>
              {company.contacts.length === 0 ? (
                <p className={styles.empty}>No contacts on record.</p>
              ) : (
                <ul className={styles.contactList}>
                  {company.contacts.map((c) => (
                    <li key={c.id} className={styles.contactCard}>
                      <div className={styles.contactTop}>
                        <span className={styles.contactName}>{c.name}</span>
                        <span className={styles.contactBadges}>
                          {c.is_pricing_agent && <Badge label="Pricing agent" variant="success" />}
                          <SourceInfo fetcher={() => fetchContactSources(c.id)} />
                        </span>
                      </div>
                      <a href={`mailto:${c.email}`} className={styles.contactEmail}>{c.email}</a>
                    </li>
                  ))}
                </ul>
              )}
            </section>

            {/* Coverage (vendors only) */}
            {isVendor && (
              <section className={styles.section}>
                <h3 className={styles.sectionTitle}>
                  Vendor coverage <span className={styles.count}>{company.coverage.length}</span>
                </h3>
                {company.coverage.length === 0 ? (
                  <p className={styles.empty}>No coverage extracted.</p>
                ) : (
                  <div className={styles.tableWrap}>
                    <table className={styles.table}>
                      <thead>
                        <tr>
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
                        {company.coverage.map((vc) => {
                          const rate = formatRate(vc);
                          return (
                            <tr key={vc.id}>
                              <td><Badge label={vc.service_type} variant="info" /></td>
                              <td>{vc.country} <span className={styles.code}>{vc.country_code}</span></td>
                              <td>{vc.province ? `${vc.province} (${vc.province_code})` : <span className={styles.muted}>—</span>}</td>
                              <td>{vc.direction}</td>
                              <td>
                                {rate ? (
                                  <span className={styles.rate}>{rate}</span>
                                ) : vc.has_direct_rate ? (
                                  <Badge label="Quoted" variant="warning" />
                                ) : (
                                  <span className={styles.muted}>—</span>
                                )}
                              </td>
                              <td className={styles.muted}>{formatDateTime(vc.updated_at)}</td>
                              <td><SourceInfo fetcher={() => fetchCoverageSources(vc.id)} /></td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                )}
              </section>
            )}
          </div>
        )}
      </aside>
    </div>
  );
}
