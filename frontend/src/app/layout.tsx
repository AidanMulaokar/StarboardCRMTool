import type { Metadata } from "next";
import Link from "next/link";
import "./globals.css";
import styles from "./layout.module.css";

export const metadata: Metadata = {
  title: "Starboard CRM",
  description: "AI-powered freight forwarding CRM",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>
        <nav className={styles.nav}>
          <Link href="/" className={styles.brand}>
            <span className={styles.logo}>⚓</span>
            <span>Starboard CRM</span>
          </Link>
          <div className={styles.links}>
            <Link href="/upload" className={styles.link}>Upload</Link>
            <Link href="/crm" className={styles.link}>CRM</Link>
          </div>
        </nav>
        <main className={styles.main}>{children}</main>
      </body>
    </html>
  );
}
