import type { NoteIcon } from "./types"

// The Lucide icons a diagram note can carry, as Lucide's own icon nodes
// (lucide-react 1.94, ISC licence) so the writers can draw them without
// React. Verbatim copies, not artwork: theme.test.ts holds them equal to the
// installed package. Drawn on Lucide's 24px grid with its stroke settings.

export type IconNode = ["path" | "circle" | "rect", Record<string, string>][]

export const NOTE_ICONS: Record<NoteIcon, IconNode> = {
  cloud: [
    ["path", { d: "M17.5 19H9a7 7 0 1 1 6.71-9h1.79a4.5 4.5 0 1 1 0 9" }],
  ],
  globe: [
    ["circle", { cx: "12", cy: "12", r: "10" }],
    ["path", { d: "M12 2a14.5 14.5 0 0 0 0 20 14.5 14.5 0 0 0 0-20" }],
    ["path", { d: "M2 12h20" }],
  ],
  // Lucide's `BuildingComplex`, stored as "building".
  building: [
    ["path", { d: "M10 12h4" }],
    ["path", { d: "M10 8h4" }],
    ["path", { d: "M14 21v-3a2 2 0 0 0-4 0v3" }],
    [
      "path",
      {
        d: "M6 10H4a2 2 0 0 0-2 2v7a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2V9a2 2 0 0 0-2-2h-2",
      },
    ],
    ["path", { d: "M6 21V5a2 2 0 0 1 2-2h8a2 2 0 0 1 2 2v16" }],
  ],
}
