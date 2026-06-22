import styles from "./Badge.module.css";

export type BadgeVariant = "default" | "success" | "warning" | "error" | "info" | "vendor" | "customer";

export interface BadgeProps {
  label: string;
  variant?: BadgeVariant;
}

export function Badge({ label, variant = "default" }: BadgeProps) {
  return <span className={`${styles.badge} ${styles[variant]}`}>{label}</span>;
}
