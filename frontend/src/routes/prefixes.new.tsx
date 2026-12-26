import { createFileRoute, useNavigate } from "@tanstack/react-router"

import { PrefixForm } from "@/components/prefix-form"
import { EditPageShell } from "@/components/edit-page-shell"
import { Spinner } from "@/components/ui/spinner"
import type { Prefix } from "@/lib/api"
import { useCloneSeed } from "@/lib/use-clone"
import { planSearch } from "@/lib/save-object"
import { useReturnTo } from "@/lib/return-to"

export const Route = createFileRoute("/prefixes/new")({
  // `clone` is spread in so it stays an OPTIONAL search key - the other four are
  // long-standing required-but-nullable keys that every existing
  // `<Link to="/prefixes/new">` already spells out, and making clone required
  // would force all of them to pass `clone: undefined`.
  validateSearch: (s: Record<string, unknown>) => ({
    cidr: typeof s.cidr === "string" ? s.cidr : undefined,
    vrf: typeof s.vrf === "string" ? s.vrf : undefined,
    site: typeof s.site === "string" ? s.site : undefined,
    location: typeof s.location === "string" ? s.location : undefined,
    // Optional, like clone: a child starts with the role of its parent.
    ...(typeof s.role === "string" ? { role: s.role } : {}),
    ...(typeof s.clone === "string" ? { clone: s.clone } : {}),
    // Optional, like clone: the VLAN page's "Add prefix" seeds it - the same
    // spread trick, so existing Links needn't pass vlan: undefined.
    ...(typeof s.vlan === "string" ? { vlan: s.vlan } : {}),
    // Optional too: where to go back to on save / cancel (the space map
    // passes its own zoomed view, so the next block is one click away).
    ...(typeof s.from === "string" ? { from: s.from } : {}),
    // Optional: the free block a list free row's Create came from, so the
    // form offers its sizes (a /23 can become a /24 at its start).
    ...(typeof s.free === "string" ? { free: s.free } : {}),
    ...planSearch(s),
  }),
  component: NewPrefixPage,
})

function NewPrefixPage() {
  const { cidr, vrf, site, location, role, vlan, clone, from, free } =
    Route.useSearch()
  const nav = useNavigate()
  const goBack = useReturnTo(from)
  const cloneQ = useCloneSeed<Partial<Prefix>>("prefixes", clone)
  const cloning = !!clone

  return (
    <EditPageShell
      wide
      crumbs={[
        { label: "Prefixes", to: "/prefixes" },
        { label: cloning ? "Clone" : "Add" },
      ]}
      title={cloning ? "Clone prefix" : "Add prefix"}
      subtitle={
        cloning
          ? "Pre-filled from an existing prefix - enter the new CIDR."
          : "Register a new IP prefix in the active tenant."
      }
    >
      {cloning && cloneQ.isLoading ? (
        <div className="flex items-center gap-2 text-sm text-muted-foreground">
          <Spinner className="size-4" /> Loading source prefix…
        </div>
      ) : (
        <PrefixForm
          initial={{
            cidr,
            vrfId: vrf ?? null,
            siteId: site ?? null,
            locationId: location ?? null,
            roleId: role ?? null,
            vlanId: vlan ?? null,
            freeBlock: free,
          }}
          clone={cloning ? cloneQ.data?.initial : undefined}
          onSaved={(p) =>
            goBack(() => nav({ to: "/prefixes/$id", params: { id: p.id } }))
          }
          onCancel={() => goBack(() => nav({ to: "/prefixes" }))}
        />
      )}
    </EditPageShell>
  )
}
