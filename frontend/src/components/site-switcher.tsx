import { useState } from "react"
import { Check, ChevronsUpDown, House, Lock, MapPin, X } from "lucide-react"

import {
  useSetHomeSite,
  useSetWorkingSite,
  useWorkingSite,
  useWorkingSiteSearch,
  useWorkingSiteSync,
} from "@/lib/use-working-site"
import { Button } from "@/components/ui/button"
import {
  Command,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
  CommandSeparator,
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
} from "@/components/ui/sidebar"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"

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
              className="cursor-default hover:bg-transparent active:bg-transparent menu-compact:h-7"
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
            className="data-[state=open]:bg-sidebar-accent menu-compact:h-7"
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

/** The chosen site in the top bar, always: the lists hold only its rows, so
 * it stays in sight, and one click goes back to every site. */
export function SiteSwitcherChip() {
  const { site, locked, visible } = useVisible()
  const set = useSetWorkingSite()
  if (!visible || !site) return null
  if (locked) {
    return (
      <span
        aria-label={`Site: ${site.name}`}
        className="flex h-7 max-w-48 min-w-0 shrink items-center gap-1.5 px-2 text-xs whitespace-nowrap text-muted-foreground [&>svg]:size-3.5 [&>svg]:shrink-0"
      >
        <Lock />
        <span className="truncate">{site.name}</span>
      </span>
    )
  }
  return (
    <div className="flex h-7 max-w-56 min-w-0 shrink items-center rounded-md border border-input bg-background text-xs shadow-xs">
      <SitePopover>
        <button
          type="button"
          aria-label={`Site: ${site.name}`}
          className="flex h-full min-w-0 items-center gap-1.5 rounded-l-md pr-1.5 pl-2 whitespace-nowrap hover:bg-accent focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none [&>svg]:size-3.5 [&>svg]:shrink-0"
        >
          <MapPin />
          <span className="truncate">{site.name}</span>
          <ChevronsUpDown className="opacity-50" />
        </button>
      </SitePopover>
      <Tooltip>
        <TooltipTrigger asChild>
          <button
            type="button"
            aria-label="Show all sites"
            disabled={set.isPending}
            onClick={() => set.mutate(null)}
            className="flex h-full items-center rounded-r-md border-l border-input px-1.5 text-muted-foreground hover:bg-accent hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
          >
            <X className="size-3.5" />
          </button>
        </TooltipTrigger>
        <TooltipContent>Show all sites</TooltipContent>
      </Tooltip>
    </div>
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

  const setHome = useSetHomeSite()
  const pick = (id: string | null) => {
    setOpen(false)
    if (id !== (ws.site?.id ?? null)) set.mutate(id)
  }
  // The home site is where a new session starts. The action names the site
  // in view: make it home, or - on All sites - start at All sites again.
  const homeId = ws.home?.id ?? null
  const here = ws.site?.id ?? null
  const homeAction =
    here === homeId
      ? null
      : here
        ? { label: "Set as home site", id: here }
        : { label: "Start at All sites", id: null }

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
                  home={s.id === homeId}
                  onSelect={() => pick(s.id)}
                />
              ))}
            </CommandGroup>
            {sites.length === 0 && (
              <p className="px-3 py-4 text-center text-xs text-muted-foreground">
                {found.isFetching ? "Searching…" : "No sites."}
              </p>
            )}
            {homeAction && !term && (
              <>
                <CommandSeparator />
                <CommandGroup>
                  <CommandItem
                    value="__home"
                    disabled={setHome.isPending}
                    onSelect={() => setHome.mutate(homeAction.id)}
                    className="text-muted-foreground"
                  >
                    <House className="size-4 shrink-0" />
                    <span className="truncate">{homeAction.label}</span>
                  </CommandItem>
                </CommandGroup>
              </>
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
  home,
  onSelect,
}: {
  id: string
  name: string
  on: boolean
  home?: boolean
  onSelect: () => void
}) {
  return (
    <CommandItem value={id} onSelect={onSelect} aria-current={on || undefined}>
      <span className="min-w-0 flex-1 truncate">{name}</span>
      {home && (
        <House
          aria-label="Home site"
          className="size-3.5 shrink-0 text-muted-foreground"
        />
      )}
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
      Show all sites
    </Button>
  )
}
