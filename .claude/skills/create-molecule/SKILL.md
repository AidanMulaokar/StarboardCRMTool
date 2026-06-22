---
name: create-molecule
description: Create a React molecule — a small group of atoms bonded into one simple, reusable unit (FormField, SearchBar, LabeledInput, Card header). Use when composing existing atoms into a component that does one job. Generates TypeScript + CSS Module files and registers the component.
---

# Create a Molecule

A **molecule** is a small, simple group of atoms working together as one unit (e.g. a label +
input + error message). Read `docs/atomic-design.md` and `docs/conventions.md` first if you
haven't this session.

## Decision checklist — is this really a molecule?

- [ ] It is composed of **atoms** (and possibly other molecules), not raw concerns from scratch.
- [ ] It does **one job** (a search bar, a labeled field) — not a whole page section.
- [ ] It holds at most **minimal local UI state** (e.g. the controlled input value passthrough).
- [ ] It does not consume global context or contain business logic. If it does → `create-organism`.

## Before creating

1. Read `docs/component-registry.md`. **Reuse the atoms it needs** — do not recreate a Button or
   Input that already exists. If a required atom is missing, create it first with `create-atom`.
2. If a similar molecule already exists, **extend it** rather than duplicating.

## Files to generate

Create `src/components/molecules/<Name>/` with three files:

### `<Name>.tsx`
```tsx
import { Input } from "@/components/atoms/Input";
import { Button } from "@/components/atoms/Button";
import styles from "./<Name>.module.css";

export interface <Name>Props {
  /** Document each prop. */
  onSubmit?: (value: string) => void;
}

export function <Name>({ onSubmit }: <Name>Props) {
  return (
    <div className={styles.root}>
      {/* compose atoms here */}
    </div>
  );
}
```

### `<Name>.module.css`
```css
.root {
  display: flex;
  gap: var(--space-2);
}
```

### `index.ts`
```ts
export { <Name> } from "./<Name>";
export type { <Name>Props } from "./<Name>";
```

## Rules

- Import atoms via the `@/components/atoms/...` barrels — never reach into another component's files.
- Keep layout/spacing in this molecule's CSS module; let atoms own their internal styling.
- Respect the one-way dependency rule: a molecule may import atoms (and molecules), never organisms.

## After creating — REQUIRED

Append a row to the **Molecules** table in `docs/component-registry.md` (list the atoms it
depends on) and bump the `Last updated` line:

```
| <Name> | src/components/molecules/<Name> | <purpose> | <key props> | Input, Button |
```
