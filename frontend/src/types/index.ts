export type EntityType = "Customer" | "Vendor";
export type ServiceType = "Ocean FCL" | "Ocean LCL" | "Air" | "Drayage" | "Cartage";
export type Direction = "Export" | "Import" | "Both";
export type JobStatus = "pending" | "running" | "complete" | "failed";

export interface Company {
  id: string;
  name: string;
  entity_type: EntityType;
  contact_count: number;
  coverage_count: number;
  created_at: string;
}

export interface CompanyDetail extends Company {
  contacts: Contact[];
  coverage: CoverageRow[];
}

export interface Contact {
  id: string;
  name: string;
  email: string;
  is_pricing_agent: boolean;
  company_id: string;
  company_name: string;
  entity_type: EntityType;
  updated_at: string | null;
}

export interface CoverageRow {
  id: string;
  vendor_id: string;
  vendor_name: string;
  service_type: ServiceType;
  country: string;
  country_code: string;
  province: string | null;
  province_code: string | null;
  direction: Direction;
  has_direct_rate: boolean;
  rate_amount: number | null;
  rate_currency: string | null;
  rate_unit: string | null;
  updated_at: string | null;
}

export interface EmailSource {
  thread_id: string;
  subject: string | null;
  date: string | null;
  from_name: string | null;
  from_email: string | null;
}

export interface LogEntry {
  ts: string;
  message: string;
}

export interface Job {
  id: string;
  status: JobStatus;
  stage: string | null;
  created_at: string;
  finished_at: string | null;
}

export interface StepMetrics {
  chars_processed?: number;
  input_tokens?: number;
  output_tokens?: number;
  cost_usd?: number;
  calls?: number;
}

export interface RunMetrics {
  unpack?: { eml_files: number; raw_chars: number };
  clean?: { txt_files: number; cleaned_chars: number };
  stage1?: StepMetrics;
  stage2?: StepMetrics;
  totals?: {
    raw_chars: number;
    cleaned_chars: number;
    chars_processed: number;
    input_tokens: number;
    output_tokens: number;
    cost_usd: number;
  };
}

export interface JobDetail extends Job {
  log: LogEntry[];
  metrics: RunMetrics;
}

export interface Stats {
  companies: number;
  vendors: number;
  customers: number;
  contacts: number;
  coverage_rows: number;
}
