import {
  pageCollects,
  useCollectable,
  useView,
  useWorkingSet,
} from "@/lib/change-set"

/** How the page saves: `live`, `collecting` into the change set this tab works
 * in, or `blocked` - in one, on a page whose saves a set can't take. */
export type PageMode = "live" | "collecting" | "blocked"

/** `pathname` for what stays mounted from page to page. A form lives and dies
 * with its page, so it reads the address as it is. */
export function usePageMode(pathname?: string): PageMode {
  const set = useWorkingSet()
  const view = useView()
  const types = useCollectable()
  if (view?.readOnly) return "blocked"
  if (!set) return "live"
  // Until the types are known: the server refuses what it can't take.
  return types && !pageCollects(pathname ?? window.location.pathname, types)
    ? "blocked"
    : "collecting"
}
