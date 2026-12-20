import { useState } from "react"
import { Check, ChevronsUpDown, Lock, MapPin } from "lucide-react"

import {
  useSetWorkingSite,
  useWorkingSite,
  useWorkingSiteSearch,
  useWorkingSiteSync,
} from "@/lib/use-working-site"
import { cn } from "@/lib/utils"
import { Button } from "@/components/ui/button"
import {
  Command,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
} from "@/components/ui/command"
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from "@/components/ui/popover"
import {
  SidebarMenu,
  SidebarMenuButton,
  SidebarMenuItem,
  useSidebar,
} from "@/components/ui/sidebar"

/** Sites before the list gets a search box. */
const SEARCH_FROM = 8

/** Whether there is anything to pick, or a site to show. */
function useVisible() {
  const ws = useWorkingSite({ fetch: true })
  return { ...ws, visible: ws.locked || ws.count > 1 }
}

/** The site picker under the tenant switcher: "All sites" or one of them.
 * Every list in the app then shows that site's rows and the shared ones. */
export function SiteSwitcher() {
  const { site, locked, visible } = useVisible()
  useWorkingSiteSync()
  if (!visible) return null
  const label = site?.name ?? "All sites"
  if (locked) {
    return (
      <SidebarMenu>
        <SidebarMenuItem>
          <SidebarMenuButton asChild tooltip={label}>
            <div
              aria-label={`Site: ${label}`}
              className="cursor-default hover:bg-transparent active:bg-transparent"
            >
              <MapPin />
              <span className="truncate">{label}</span>
              <Lock className="ml-auto opacity-60 group-data-[collapsible=icon]:hidden" />
            </div>
          </SidebarMenuButton>
        </SidebarMenuItem>
      </SidebarMenu>
    )
  }
  return (
    <SidebarMenu>
      <SidebarMenuItem>
        <SitePopover>
          <SidebarMenuButton
            isActive={!!site}
            aria-label={`Site: ${label}`}
            className="data-[state=open]:bg-sidebar-accent"
          >
            <MapPin />
            <span className="truncate">{label}</span>
            <ChevronsUpDown className="ml-auto group-data-[collapsible=icon]:hidden" />
          </SidebarMenuButton>
        </SitePopover>
      </SidebarMenuItem>
    </SidebarMenu>
  )
}

/** The chosen site in the top bar while the sidebar can't show its name: in
 * the icon rail and on a phone. */
export function SiteSwitcherChip() {
  const { site, locked, visible } = useVisible()
  const { state, isMobile } = useSidebar()
  if (!visible || !site || (state === "expanded" && !isMobile)) return null
  const body = (
    <>
      {locked ? <Lock /> : <MapPin className="max-md:hidden" />}
      <span className="truncate">{site.name}</span>
    </>
  )
  const cls = "h-7 max-w-40 min-w-0 shrink gap-1.5 px-2 text-xs"
  if (locked) {
    return (
      <span
        aria-label={`Site: ${site.name}`}
        className={cn(
          "flex items-center text-muted-foreground [&>svg]:size-3.5 [&>svg]:shrink-0",
          cls
        )}
      >
        {body}
      </span>
    )
  }
  return (
    <SitePopover>
      <Button
        variant="outline"
        size="sm"
        className={cls}
        aria-label={`Site: ${site.name}`}
      >
        {body}
      </Button>
    </SitePopover>
  )
}

function SitePopover({ children }: { children: React.ReactNode }) {
  const ws = useWorkingSite()
  const set = useSetWorkingSite()
  const [open, setOpen] = useState(false)
  const [typed, setTyped] = useState("")
  const term = typed.trim()
  // The state holds the first sites by name; a tenant with more of them
  // searches the server instead.
  const partial = ws.count > ws.sites.length
  const found = useWorkingSiteSearch(term, open && partial && term !== "")
  const needle = term.toLowerCase()
  const sites =
    partial && term
      ? (found.data?.sites ?? [])
      : ws.sites.filter((s) => s.name.toLowerCase().includes(needle))

  const pick = (id: string | null) => {
    setOpen(false)
    if (id !== (ws.site?.id ?? null)) set.mutate(id)
  }

  return (
    <Popover
      open={open}
      onOpenChange={(o) => {
        setOpen(o)
        if (!o) setTyped("")
      }}
    >
      <PopoverTrigger asChild disabled={set.isPending}>
        {children}
      </PopoverTrigger>
      <PopoverContent
        align="start"
        className="w-(--radix-popover-trigger-width) min-w-56 gap-0 p-0"
      >
        <Command shouldFilter={false}>
          {ws.count >= SEARCH_FROM && (
            <CommandInput
              value={typed}
              onValueChange={setTyped}
              placeholder="Search sites…"
            />
          )}
          <CommandList>
            <CommandGroup>
              {!term && (
                <SiteRow
                  id="all"
                  name="All sites"
                  on={!ws.site}
                  onSelect={() => pick(null)}
                />
              )}
              {sites.map((s) => (
                <SiteRow
                  key={s.id}
                  id={s.id}
                  name={s.name}
                  on={s.id === ws.site?.id}
                  onSelect={() => pick(s.id)}
                />
              ))}
            </CommandGroup>
            {sites.length === 0 && (
              <p className="px-3 py-4 text-center text-xs text-muted-foreground">
                {found.isFetching ? "Searching…" : "No sites."}
              </p>
            )}
          </CommandList>
        </Command>
      </PopoverContent>
    </Popover>
  )
}

function SiteRow({
  id,
  name,
  on,
  onSelect,
}: {
  id: string
  name: string
  on: boolean
  onSelect: () => void
}) {
  return (
    <CommandItem value={id} onSelect={onSelect} aria-current={on || undefined}>
      <span className="min-w-0 flex-1 truncate">{name}</span>
      {on && <Check className="size-4 shrink-0" />}
    </CommandItem>
  )
}

/** One click back to every site, for a list with nothing at this one. */
export function AllSitesButton() {
  const set = useSetWorkingSite()
  return (
    <Button
      type="button"
      variant="outline"
      size="sm"
      disabled={set.isPending}
      onClick={() => set.mutate(null)}
    >
      All sites
    </Button>
  )
}
