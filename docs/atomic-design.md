# Atomic Design

Classification rules for this project.

## Tiers

| Tier | Rule | Examples |
|------|------|---------|
| **Atom** | Single HTML element wrapper. No component imports. Purely presentational. | Button, Input, Badge, Label, Spinner, Icon |
| **Molecule** | Composes 2–5 atoms into one cohesive unit. No business logic. | SearchBar, FormField, StatCard, TagList |
| **Organism** | Self-contained UI section; may consume context or own local state. Composes molecules + atoms. | CompanyTable, ContactPanel, SideNav, PageHeader |
| **Template** | Page-level layout shell. Slots in organisms. No data fetching. | DashboardLayout, DetailLayout |
| **Context** | Cross-cutting shared state via React Context + typed hook. | ToastContext, FilterContext |

## Dependency rules (strict)

- Atoms → native HTML only
- Molecules → Atoms only
- Organisms → Molecules + Atoms (+ Contexts)
- Templates → Organisms + Molecules + Atoms
- Contexts → no component imports

Never reverse the dependency direction.
