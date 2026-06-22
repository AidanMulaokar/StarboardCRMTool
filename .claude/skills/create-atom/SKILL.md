---
name: create-atom
description: Create a React atom — the smallest, indivisible, purely presentational UI primitive (Button, Input, Label, Icon, Text, Badge, Spinner). Use when building a base UI element that does not depend on any other component. Generates TypeScript + CSS Module files and registers the component.
---

# Create an Atom

An **atom** is the smallest building block of the UI — indivisible and purely presentational.
Read `docs/atomic-design.md` and `docs/conventions.md` first if you haven't this session.

## Decision checklist — is this really an atom?

- [ ] It cannot be broken into smaller usable UI pieces.
- [ ] It is **purely presentational** — no business logic, no data fetching.
- [ ] It does **NOT import any other component** (atoms only wrap native HTML elements).
- [ ] It holds at most trivial, self-contained UI state (e.g. hover) — usually none.

If it composes other components → use `create-molecule` instead.

## Before creating

1. Read `docs/component-registry.md`. If a matching atom exists, **reuse or extend it** instead
   of creating a new one (extend = add a prop/variant, backward compatible).
2. Confirm the name is PascalCase and not already taken.

## Files to generate

Create `src/components/atoms/<Name>/` with three files:

### `<Name>.tsx`
```tsx
import styles from "./<Name>.module.css";

export interface <Name>Props
  extends React.<Element>HTMLAttributes<HTML<Element>Element> {
  /** Visual variant. */
  variant?: "primary" | "secondary";
}

export function <Name>({ variant = "primary", className, ...rest }: <Name>Props) {
  return (
    <element
      className={[styles.root, styles[variant], className].filter(Boolean).join(" ")}
      {...rest}
    />
  );
}
```

### `<Name>.module.css`
```css
.root {
  /* use CSS variables from src/index.css: --color-*, --space-*, --radius */
}
.primary { }
.secondary { }
```

### `index.ts`
```ts
export { <Name> } from "./<Name>";
export type { <Name>Props } from "./<Name>";
```

## Rules

- Extend the matching native element's prop type and spread `...rest` so the atom stays flexible.
- Always forward `className` so callers can layer styles.
- Use design tokens (CSS variables) over hard-coded values.

## After creating — REQUIRED

Append a row to the **Atoms** table in `docs/component-registry.md` and bump the
`Last updated` line:

```
| <Name> | src/components/atoms/<Name> | <one-line purpose> | <key props> | — |
```
