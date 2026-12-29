import type { ColumnDef } from "@tanstack/react-table"

/** The columns, also those a full list hides until they are picked: an
 * embedded table names the ones it wants. */
export function allShown<T>(columns: ColumnDef<T>[]): ColumnDef<T>[] {
  return columns.map((c) =>
    c.meta?.defaultHidden
      ? { ...c, meta: { ...c.meta, defaultHidden: false } }
      : c
  )
}
