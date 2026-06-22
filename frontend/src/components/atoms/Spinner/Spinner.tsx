import styles from "./Spinner.module.css";

export interface SpinnerProps {
  size?: "sm" | "md" | "lg";
}

export function Spinner({ size = "md" }: SpinnerProps) {
  return <span className={`${styles.spinner} ${styles[size]}`} aria-label="Loading" />;
}
