---
icon: lucide/swatch-book
---

# Design tokens and icons

Where the colors of the app are kept, and which icons to use. The rules for pages are in [Visual language](../design/visual-language.md).

| File | |
|---|---|
| `frontend/src/styles.css` | All tokens. `@theme inline` makes classes of them (`--primary` becomes `bg-primary`), and `:root` and the dark block have the values. Tailwind 4 has no `tailwind.config.js` {: #where-the-tokens-live } |
| `frontend/components.json` | What `npx shadcn add <component>` needs. Don't run `shadcn init` |

## Use them {#using-tokens}

| For | Classes |
|---|---|
| Surfaces | `bg-background`, `bg-card`, `bg-popover`, `bg-muted`, `bg-sidebar` |
| Text | `text-foreground`, `text-muted-foreground`, `text-primary` |
| Lines and fields | `border-border`, `ring-ring`, `bg-input` |
| Meaning | `bg-primary`, `bg-destructive`, `bg-accent` |

Never write a color such as `zinc-500`: it stays when the tokens change. `bg-primary/90` works.

**Colors of statuses and roles are data** and come from the object. Show them with `StatusBadge`, `ColorBadge`, `RoleChip` or `CheckStatusBadge`.
{ #status-colours-stay-separate }

Dark is the class `.dark` on `<html>`. A small script in `routes/__root.tsx` sets it before the first paint, so that the page doesn't flash.

## Another palette {#swapping-the-palette}

Paste the values of a preset over those in `:root` and the dark block, and keep the names. The values are `oklch()`, in which equal steps look equal, also when they are mixed.
{ #why-oklch }

## Icons {#icons}

Use [Lucide](https://lucide.dev) through `lucide-react`, no other set, and draw none yourself. If none fits exactly, take one that is close. An icon has the color of the text.

What the server draws uses its own copy in `api/lucide/`. Keep `api/lucide/LICENSE` with the files.
