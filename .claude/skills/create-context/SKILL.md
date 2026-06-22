---
name: create-context
description: Create a React context — shared cross-cutting state exposed as a Provider plus a typed useX hook (ThemeContext, AuthContext, ToastContext). Use when state must be consumed across many components rather than passed down by props. Generates TypeScript files and registers the context.
---

# Create a Context

A **context** provides shared, cross-cutting state to the component tree. It is not a visual
atomic tier, but it is first-class here. Read `docs/atomic-design.md` (the Contexts note) and
`docs/conventions.md` first if you haven't this session.

## Decision checklist — do you really need a context?

- [ ] The state is consumed by **many components across different branches** of the tree.
- [ ] Passing it via props would mean heavy prop-drilling.
- [ ] It represents app-level concern (theme, auth, current user, toasts, feature flags).

If only one parent and child need it → use local state/props instead.

## Before creating

Read `docs/component-registry.md`. If a similar context exists, **extend its value** rather than
adding a competing one.

## Files to generate

Create `src/contexts/<Name>/` with two files (`<Name>` ends in `Context`, e.g. `AuthContext`):

### `<Name>.tsx`
```tsx
import { createContext, useContext, useMemo, useState } from "react";

interface <Name>Value {
  /** Document the shape of the shared state + actions. */
  user: string | null;
  setUser: (user: string | null) => void;
}

const <Name> = createContext<<Name>Value | undefined>(undefined);

export function <Name>Provider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<string | null>(null);
  const value = useMemo(() => ({ user, setUser }), [user]);
  return <<Name>.Provider value={value}>{children}</<Name>.Provider>;
}

/** Typed accessor — throws if used outside the provider. */
export function use<Short>() {
  const ctx = useContext(<Name>);
  if (ctx === undefined) {
    throw new Error("use<Short> must be used within <<Name>Provider>");
  }
  return ctx;
}
```
> `<Short>` is the concern name without "Context" — e.g. `AuthContext` → hook `useAuth`.

### `index.ts`
```ts
export { <Name>Provider, use<Short> } from "./<Name>";
```

## Rules

- Always export **both** the `Provider` and a `useX` hook; never export the raw context object.
- The hook must throw a clear error when used outside its provider.
- Memoize the provider `value` to avoid needless re-renders.

## After creating — REQUIRED

Append a row to the **Contexts** table in `docs/component-registry.md` and bump the
`Last updated` line:

```
| <Name> | src/contexts/<Name> | <purpose> | <what it provides> | use<Short> |
```
