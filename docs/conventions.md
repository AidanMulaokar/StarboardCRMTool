# Conventions

## Stack

- **Framework**: Next.js 14 (App Router)
- **Language**: TypeScript (strict mode)
- **Styling**: CSS Modules (`.module.css`) — no Tailwind, no inline styles
- **No `any`** — use `unknown` and narrow, or proper types

## File & folder structure

```
frontend/
  src/
    app/                    # Next.js App Router pages
    components/
      atoms/<Name>/
        <Name>.tsx
        <Name>.module.css
        index.ts
      molecules/<Name>/
        ...
      organisms/<Name>/
        ...
      templates/<Name>/
        ...
    contexts/
      <Name>Context.tsx
      index.ts
    lib/                    # API client, utils
    types/                  # Shared TypeScript types
```

## Naming

- Components: PascalCase (`CompanyTable`, `SearchBar`)
- CSS class names: camelCase (`.tableRow`, `.searchInput`)
- Context files: `<Name>Context.tsx`, hook exported as `use<Name>`
- Props interfaces: `<Name>Props`

## Component rules

- Every component folder has a barrel `index.ts` that re-exports the component and its Props type
- Props extend the relevant HTML element attributes where sensible
- CSS Modules only — class names scoped to the file
- No default exports — named exports only

## API

- Backend runs at `http://localhost:8000` (FastAPI)
- Fetch via `src/lib/api.ts` — all data fetching goes through this module
- Use `async` server components for initial data where possible; client components for interactivity

## Key domain types (mirror the SQLAlchemy models)

```ts
type EntityType = "Customer" | "Vendor";
type ServiceType = "Ocean FCL" | "Ocean LCL" | "Air" | "Drayage" | "Cartage";
type Direction = "Export" | "Import" | "Both";

interface Company { id: string; name: string; entity_type: EntityType; created_at: string; }
interface Contact { id: string; company_id: string; name: string; email: string; is_pricing_agent: boolean; created_at: string; }
interface VendorCoverage { id: string; vendor_id: string; service_type: ServiceType; country_id: string; province_id: string | null; direction: Direction; has_direct_rate: boolean; }
```
