---
name: create-organism
description: Create a React organism — a relatively complex, self-contained section of the interface composed of molecules and atoms (Header, Form, ProductList, Sidebar, NavBar). Use when building a distinct UI section that may own layout, behavior, or consume context. Generates TypeScript + CSS Module files and registers the component.
---

# Create an Organism

An **organism** is a relatively complex component forming a discrete section of the interface
(a header, a full form, a product grid). Read `docs/atomic-design.md` and `docs/conventions.md`
first if you haven't this session.

## Decision checklist — is this really an organism?

- [ ] It is a **distinct, self-contained section** of a page.
- [ ] It is composed of **molecules and atoms**.
- [ ] It may own meaningful state/behavior and may **consume a context** (e.g. `useAuth`).
- [ ] It is bigger than "one simple job." If it's just a small atom cluster → `create-molecule`.

## Before creating

1. Read `docs/component-registry.md`. **Compose existing molecules and atoms.** Only create new
   lower-tier pieces (via `create-molecule` / `create-atom`) if they're genuinely missing.
2. If a context is needed for shared state, use/create one via `create-context`.

## Files to generate

Create `src/components/organisms/<Name>/` with three files:

### `<Name>.tsx`
```tsx
import { SearchBar } from "@/components/molecules/SearchBar";
import styles from "./<Name>.module.css";

export interface <Name>Props {
  /** Document each prop. */
  title?: string;
}

export function <Name>({ title }: <Name>Props) {
  return (
    <section className={styles.root}>
      {/* compose molecules + atoms; may use context hooks here */}
    </section>
  );
}
```

### `<Name>.module.css`
```css
.root {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
}
```

### `index.ts`
```ts
export { <Name> } from "./<Name>";
export type { <Name>Props } from "./<Name>";
```

## Rules

- Compose via the `@/components/molecules/...` and `@/components/atoms/...` barrels.
- An organism may consume contexts but should remain reusable — pass data via props where practical.
- Respect the one-way dependency rule: organisms import molecules/atoms, never templates/pages.

## After creating — REQUIRED

Append a row to the **Organisms** table in `docs/component-registry.md` (list molecules/atoms
and any context it depends on) and bump the `Last updated` line:

```
| <Name> | src/components/organisms/<Name> | <purpose> | <key props> | SearchBar, useAuth |
```
