import { createFileRoute, Link, useNavigate } from "@tanstack/react-router"
import { SiteDirectoryGroups } from "@/components/site-access/site-directory"
import { CustomFieldValues } from "@/components/custom-field-display"
import { useUrlTab } from "@/lib/use-url-tab"
import { useQuery } from "@tanstack/react-query"
import { type ColumnDef } from "@tanstack/react-table"
import { Download, DraftingCompass, Network, Plus } from "lucide-react"
import { useCallback, useMemo, useState } from "react"

import {
  api,
  sbomUrl,
  type Location,
  type ObjectPermission,
  type Paginated,
  type Prefix,
  type Site,
  type VirtualMachine,
  type VLAN,
} from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import { TagList } from "@/components/cells/tag-list"
import { StatusBadge } from "@/components/status-badge"
import { VrfCell } from "@/components/cells/vrf-cell"
import { buildPrefixColumns } from "@/components/columns/prefix-columns"
import { buildVlanColumns } from "@/components/columns/vlan-columns"
import { buildVmColumns } from "@/components/columns/vm-columns"
import { EmptyState } from "@/components/empty-state"
import { Loading } from "@/components/loading"
import { EditButton, DeleteButton } from "@/components/action-ribbon"
import { DropdownMenuItem } from "@/components/ui/dropdown-menu"
import { CaptureBlueprintDialog } from "@/components/blueprints/capture-dialog"
import { DeployBlueprintButton } from "@/components/blueprints/deploy-button"
import { DetailHero, DetailShell, DetailTab } from "@/components/detail-shell"
import { RECORDS } from "@/lib/tab-groups"
import { ObjectViolationBadge } from "@/components/compliance/violation-badge"
import { Button } from "@/components/ui/button"
import { DataTable, SortHeader } from "@/components/data-table"
import { QueryError } from "@/components/query-error"
import { SiteDeleteDialog } from "@/components/site-delete-dialog"
import { DeliveryContactsCard } from "@/components/delivery-contacts-card"
import { KvCard, dash, type KvRow } from "@/components/kv-card"
import { MiniMap } from "@/components/site-map/mini-map"
import { ObjectImages } from "@/components/object-images"
import { ObjectDocuments } from "@/components/object-documents"
import { EmbeddedDeviceTable } from "@/components/embedded-device-table"
import {
  EmbeddedCabinetTable,
  EmbeddedCircuitTable,
  EmbeddedRackTable,
} from "@/components/embedded-tables"
import { ChangeLogPanel } from "@/components/audit/change-log-panel"
import { JournalPanel } from "@/components/audit/journal-panel"
import { ContactsPanel } from "@/components/contacts-panel"
import { SiteRoleDialog } from "@/components/site-role-dialog"
import { SiteAddSpaceDialog } from "@/components/site-add-space-dialog"
import { SiteAssignPrefixDialog } from "@/components/site-assign-prefix-dialog"
import { SiteAddressPlan } from "@/components/site-address-plan"
import { SegmentedTabs } from "@/components/segmented-tabs"
import { SiteCapacityTab, showCapacityTab } from "@/components/site-capacity"
import {
  SiteEquipmentTab,
  useSiteEquipmentCount,
} from "@/components/site-equipment"
import { SiteFloorPlans } from "@/components/site-floor-plans"
import { Badge } from "@/components/ui/badge"
import { InfoTip } from "@/components/ui/info-tip"
import { useListCount } from "@/lib/use-list-count"
import { useMe } from "@/lib/use-me"

export const Route = createFileRoute("/sites/$id")({ component: SiteDetail })

const POLICY_LABEL = {
  first: "First usable address",
  last: "Last usable address",
  none: "No automatic gateway",
} as const

function SiteDetail() {
  const { id } = Route.useParams()
  const site = useQuery({
    queryKey: ["site", id],
    queryFn: () => api<Site>(`/api/sites/${id}/`),
  })
  if (site.isLoading) return <Loading />
  if (site.isError)
    return (
      <div className="p-6">
        <QueryError error={site.error} />
      </div>
    )
  if (!site.data) return null
  return <SiteDetailBody site={site.data} />
}

function SiteDetailBody({ site: s }: { site: Site }) {
  const [tab, setTab] = useUrlTab<
    | "overview"
    | "locations"
    | "devices"
    | "equipment"
    | "racks"
    | "cabinets"
    | "capacity"
    | "floorplans"
    | "vms"
    | "prefixes"
    | "vlans"
    | "circuits"
    | "contacts"
    | "access"
    | "documents"
    | "journal"
    | "history"
  >("overview")
  const nav = useNavigate()
  const { canDo, canDoAt, canManage, canDelegateSite, humanIds } = useMe()
  // Access tab is for permission admins; a delegating site editor also sees it
  // (limited to inviting viewers, enforced server-side).
  const canDelegateHere = canDelegateSite(s.id)
  const showAccess = canManage || canDelegateHere
  // How full the site's racks are (#247): only where there are racks to
  // read, for those who may see them.
  const showCapacity = showCapacityTab(s, canDo("rack", "view"))
  const showEquipment =
    canDo("device", "view") || canDo("inventoryitem", "view")
  const showFloorPlans = canDo("floorplan", "view")
  const floorPlans = useListCount(
    ["floor-plan-stacks", { site: s.id }],
    `/api/floor-plan-stacks/?site=${s.id}`,
    showFloorPlans
  )
  const equipment = useSiteEquipmentCount(s.id, showEquipment)
  const [deleting, setDeleting] = useState<Site | null>(null)
  const [capturing, setCapturing] = useState(false)
  const openDelete = useCallback(() => setDeleting(s), [s])
  const closeDelete = useCallback((o: boolean) => {
    if (!o) setDeleting(null)
  }, [])
  const goBack = useCallback(() => nav({ to: "/sites" }), [nav])

  return (
    <DetailShell
      backTo="/sites"
      backLabel="Sites"
      title={s.name}
      presence={{ type: "site", id: s.id }}
      edit={
        canDo("site", "change") && (
          <EditButton to="/sites/$id/edit" params={{ id: s.id }} />
        )
      }
      actions={
        <>
          <DeployBlueprintButton siteId={s.id} variant="outline" />
          <Button variant="outline" size="sm" asChild>
            <Link to="/racks/elevations" search={{ site: s.id }}>
              Rack elevations
            </Link>
          </Button>
          <Button variant="outline" size="sm" asChild>
            <Link to="/topology/map" search={{ site: s.id }}>
              <Network className="h-3.5 w-3.5" /> Topology
            </Link>
          </Button>
        </>
      }
      exports={
        (canDo("device", "view") || canDo("virtualmachine", "view")) && (
          <DropdownMenuItem asChild>
            <a href={sbomUrl({ site: [s.id] })} download>
              <Download className="h-3.5 w-3.5" /> SBOM
            </a>
          </DropdownMenuItem>
        )
      }
      more={
        canDo("blueprint", "add") && (
          <DropdownMenuItem
            writes="POST /api/blueprints/capture/"
            onSelect={() => setCapturing(true)}
          >
            <DraftingCompass className="h-3.5 w-3.5" /> Save as blueprint
          </DropdownMenuItem>
        )
      }
      remove={canDo("site", "delete") && <DeleteButton onClick={openDelete} />}
      hero={
        <DetailHero
          title={s.name}
          badges={<ObjectViolationBadge type="site" id={s.id} />}
          subtitle={s.location}
          tags={s.tags.length > 0 && <TagList tags={s.tags} listTo="/sites" />}
          description={s.description}
        >
          {s.vrfs.length > 0 && (
            <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
              <span className="text-[10px] tracking-wider text-muted-foreground uppercase">
                VRFs
              </span>
              {s.vrfs.map((v) => (
                <VrfCell key={v.id} vrf={v} />
              ))}
            </div>
          )}
        </DetailHero>
      }
      tabs={[
        { value: "overview", label: "Overview" },
        { value: "devices", label: "Devices", count: s.device_count },
        { value: "prefixes", label: "Prefixes", count: s.prefix_count },
        {
          value: "locations",
          label: "Locations",
          group: "Space",
          count: s.location_count,
        },
        { value: "racks", label: "Racks", group: "Space", count: s.rack_count },
        {
          value: "cabinets",
          label: "Cabinets",
          group: "Space",
          count: s.cabinet_count,
        },
        ...(showFloorPlans
          ? [
              {
                value: "floorplans",
                label: "Floor plans",
                group: "Space",
                count: floorPlans,
              },
            ]
          : []),
        ...(showCapacity
          ? [{ value: "capacity", label: "Capacity", group: "Space" }]
          : []),
        ...(showEquipment
          ? [
              {
                value: "equipment",
                label: "Equipment",
                group: "Equipment",
                count: equipment,
              },
            ]
          : []),
        {
          value: "vms",
          label: "Virtual machines",
          group: "Equipment",
          count: s.vm_count,
        },
        {
          value: "vlans",
          label: "VLANs",
          group: "Network",
          count: s.vlan_count,
        },
        {
          value: "circuits",
          label: "Circuits",
          group: "Network",
          count: s.circuit_count,
        },
        ...(showAccess ? [{ value: "access", label: "Access" }] : []),
        {
          value: "contacts",
          label: "Contacts",
          group: RECORDS,
          count: s.contact_count,
        },
        {
          value: "documents",
          label: "Documents",
          group: RECORDS,
          count: s.document_count,
        },
        { value: "journal", label: "Journal", group: RECORDS },
        { value: "history", label: "Change log", group: RECORDS },
      ]}
      tab={tab}
      onTabChange={(v) => setTab(v as typeof tab)}
    >
      <DetailTab value="overview">
        <SiteOverview site={s} humanIds={humanIds} onGoTab={setTab} />
      </DetailTab>
      <DetailTab value="locations">
        <SiteLocationsTable siteId={s.id} />
      </DetailTab>
      <DetailTab value="devices">
        <div className="grid gap-3">
          {canDoAt("device", "add", s.id) && (
            <div className="flex justify-end">
              <Button size="sm" asChild>
                <Link to="/devices/new" search={{ site: s.id }}>
                  Add device
                </Link>
              </Button>
            </div>
          )}
          <EmbeddedDeviceTable
            filter={{ site: s.id }}
            emptyText="No devices at this site yet."
          />
        </div>
      </DetailTab>
      {showEquipment && (
        <DetailTab value="equipment">
          <SiteEquipmentTab siteId={s.id} siteName={s.name} />
        </DetailTab>
      )}
      <DetailTab value="racks">
        <EmbeddedRackTable
          filter={{ site: s.id }}
          include={["name", "role", "status", "width", "used"]}
          emptyText="No racks at this site yet."
        />
      </DetailTab>
      <DetailTab value="cabinets">
        <EmbeddedCabinetTable
          filter={{ site: s.id }}
          omit={["site"]}
          emptyText="No cabinets at this site yet."
        />
      </DetailTab>
      {showCapacity && (
        <DetailTab value="capacity">
          <SiteCapacityTab siteId={s.id} />
        </DetailTab>
      )}
      {showFloorPlans && (
        <DetailTab value="floorplans">
          <SiteFloorPlans siteId={s.id} />
        </DetailTab>
      )}
      <DetailTab value="prefixes">
        <SitePrefixesTable siteId={s.id} siteName={s.name} />
      </DetailTab>
      <DetailTab value="vms">
        <SiteVmsTable siteId={s.id} />
      </DetailTab>
      <DetailTab value="vlans">
        <SiteVlansTable siteId={s.id} />
      </DetailTab>
      <DetailTab value="circuits">
        <EmbeddedCircuitTable
          filter={{ site: s.id }}
          emptyText="No circuits terminate at this site."
        />
      </DetailTab>
      <DetailTab value="contacts">
        <ContactsPanel objectType="api.site" objectId={s.id} />
      </DetailTab>
      {showAccess && (
        <DetailTab value="access">
          <SiteAccessPanel
            siteId={s.id}
            siteName={s.name}
            viewerOnly={!canManage}
          />
        </DetailTab>
      )}
      <DetailTab value="documents">
        <ObjectDocuments objectType="api.site" objectId={s.id} />
      </DetailTab>
      <DetailTab value="journal">
        <JournalPanel objectType="api.site" objectId={s.id} />
      </DetailTab>
      <DetailTab value="history">
        <ChangeLogPanel objectType="api.site" objectId={s.id} />
      </DetailTab>

      <CaptureBlueprintDialog
        open={capturing}
        onOpenChange={setCapturing}
        siteId={s.id}
      />
      <SiteDeleteDialog
        site={deleting}
        onOpenChange={closeDelete}
        onDeleted={goBack}
      />
    </DetailShell>
  )
}

function roleOf(p: ObjectPermission): "editor" | "viewer" {
  return p.actions.some((a) => a === "add" || a === "change" || a === "delete")
    ? "editor"
    : "viewer"
}

/** Who can edit / view this site - the per-site face of the Site role feature.
 * `viewerOnly` is a delegating local editor: they may invite *viewers* only and
 * can't read the full permission list (admin-gated), so we hide it for them. */
function SiteAccessPanel({
  siteId,
  siteName,
  viewerOnly,
}: {
  siteId: string
  siteName: string
  viewerOnly?: boolean
}) {
  const [adding, setAdding] = useState(false)
  const q = useQuery({
    queryKey: ["object-permissions"],
    queryFn: () => apiAll<ObjectPermission>("/api/object-permissions/"),
    enabled: !viewerOnly,
  })
  const perms = (q.data?.results ?? []).filter((p) =>
    p.sites.some((s) => s.id === siteId)
  )

  if (!viewerOnly && q.isLoading) return <Loading />
  if (!viewerOnly && q.isError) return <QueryError error={q.error} />

  return (
    <div className="max-w-3xl space-y-3">
      <div className="flex items-start gap-3">
        <p className="text-[11px] text-muted-foreground">
          {viewerOnly ? (
            <>
              Invite a teammate to <b>view</b> <b>{siteName}</b>. They'll get
              read-only access to this site and nothing else.
            </>
          ) : (
            <>
              People and groups scoped to <b>{siteName}</b>. <b>Editors</b>{" "}
              manage everything in this site; <b>viewers</b> can only read it.
              Grants are ordinary permissions - fine-tune or remove them on the{" "}
              <Link
                to="/permissions"
                className="underline underline-offset-2 hover:text-foreground"
              >
                Permissions
              </Link>{" "}
              page.
            </>
          )}
        </p>
        <Button
          writes="POST /api/rbac/site-role/"
          size="sm"
          className="ml-auto shrink-0"
          onClick={() => setAdding(true)}
        >
          <Plus className="h-3.5 w-3.5" />{" "}
          {viewerOnly ? "Invite viewer" : "Assign people"}
        </Button>
      </div>

      {viewerOnly ? null : perms.length === 0 ? (
        <p className="text-sm text-muted-foreground">
          No one is scoped to this site yet. Use <b>Assign people</b> to grant a
          user or group editor or viewer access.
        </p>
      ) : (
        <ul className="divide-y divide-border rounded-lg border border-border">
          {perms.map((p) => {
            const role = roleOf(p)
            const members = [
              ...p.users.map((u) => u.username),
              ...p.groups.map((g) => `${g.name} (group)`),
            ]
            return (
              <li key={p.id} className="flex items-center gap-3 px-3 py-2">
                <Badge
                  variant={role === "editor" ? "default" : "secondary"}
                  className="shrink-0 capitalize"
                >
                  {role}
                </Badge>
                <div className="min-w-0">
                  <Link
                    to="/permissions/$id/edit"
                    params={{ id: p.id }}
                    className="link text-[13px] font-medium"
                  >
                    {p.name}
                  </Link>
                  <div className="truncate text-[11px] text-muted-foreground">
                    {members.length
                      ? members.join(" · ")
                      : "No one assigned yet"}
                  </div>
                </div>
                {!p.enabled && (
                  <Badge variant="secondary" className="ml-auto text-[10px]">
                    disabled
                  </Badge>
                )}
              </li>
            )
          })}
        </ul>
      )}

      {!viewerOnly && <SiteDirectoryGroups siteId={siteId} />}

      <SiteRoleDialog
        open={adding}
        onOpenChange={setAdding}
        lockedSiteId={siteId}
        lockedSiteName={siteName}
        viewerOnly={viewerOnly}
      />
    </div>
  )
}

/** The site's locations (buildings / floors / rooms), each linked. Closes the
 * region → site → location → rack navigation chain (#26). */
function SiteLocationsTable({ siteId }: { siteId: string }) {
  const q = useQuery({
    queryKey: ["site-locations", siteId],
    queryFn: () =>
      api<Paginated<Location>>(`/api/locations/?site=${siteId}&page_size=500`),
  })
  const columns = useMemo<ColumnDef<Location>[]>(
    () => [
      {
        id: "name",
        accessorKey: "name",
        header: "Name",
        cell: ({ row }) => (
          <Link
            to="/locations/$id"
            params={{ id: row.original.id }}
            className="link font-medium"
          >
            {row.original.name}
          </Link>
        ),
      },
      {
        id: "devices",
        accessorKey: "device_count",
        header: "Devices",
        cell: ({ row }) => (
          <span className="num text-xs">{row.original.device_count}</span>
        ),
      },
      {
        id: "racks",
        accessorKey: "rack_count",
        header: "Racks",
        cell: ({ row }) => (
          <span className="num text-xs">{row.original.rack_count}</span>
        ),
      },
      {
        id: "status",
        accessorFn: (r) => r.status?.name ?? "",
        header: ({ column }) => <SortHeader column={column} label="Status" />,
        cell: ({ row }) => <StatusBadge status={row.original.status} />,
      },
    ],
    []
  )

  if (q.isLoading) return <Loading />
  if (q.isError) return <QueryError error={q.error} />
  const rows = q.data?.results ?? []
  if (rows.length === 0)
    return (
      <EmptyState title="No locations yet.">
        This site has no locations (buildings / floors / rooms) yet.
      </EmptyState>
    )
  return (
    <DataTable
      data={rows}
      total={q.data?.count}
      columns={columns}
      tableId="site-locations-embedded"
      flexColumn="name"
      embedded
      searchable
      searchPlaceholder="Search locations…"
    />
  )
}

function SitePrefixesTable({
  siteId,
  siteName,
}: {
  siteId: string
  siteName: string
}) {
  const { canDoAt } = useMe()
  const [assigning, setAssigning] = useState(false)
  const [adding, setAdding] = useState(false)
  // List, or the site's address plan (its blocks and what they are for).
  const [view, setView] = useUrlTab<"list" | "plan">(
    "list",
    "view",
    ["list", "plan"],
    { map: "plan" }
  )
  const q = useQuery({
    enabled: view === "list",
    queryKey: ["site-prefixes", siteId],
    queryFn: () =>
      api<Paginated<Prefix>>(`/api/prefixes/?site=${siteId}&page_size=500`),
  })
  const columns = useMemo<ColumnDef<Prefix>[]>(
    () => buildPrefixColumns({ omit: ["site"] }),
    []
  )

  const rows = q.data?.results ?? []
  return (
    <div className="space-y-3">
      <div className="flex items-center gap-2">
        <SegmentedTabs
          label="Prefix views"
          items={[
            { value: "list", label: "List" },
            { value: "plan", label: "Plan" },
          ]}
          value={view}
          onValueChange={setView}
        />
        <InfoTip>
          Prefixes assigned here are the site's address scope: site-scoped users
          carve child prefixes only within these ranges.
        </InfoTip>
        {canDoAt("prefix", "change", siteId) && (
          <Button
            size="sm"
            variant="outline"
            className="ml-auto"
            onClick={() => setAssigning(true)}
          >
            <Plus className="h-3.5 w-3.5" /> Assign prefix
          </Button>
        )}
        {canDoAt("prefix", "add", siteId) && (
          <Button
            writes="POST /api/rbac/site-role/"
            size="sm"
            className={canDoAt("prefix", "change", siteId) ? "" : "ml-auto"}
            onClick={() => setAdding(true)}
          >
            <Plus className="h-3.5 w-3.5" /> Add address space
          </Button>
        )}
      </div>
      {view === "plan" ? (
        <SiteAddressPlan siteId={siteId} />
      ) : q.isError ? (
        <QueryError error={q.error} />
      ) : q.isLoading ? (
        <Loading />
      ) : rows.length === 0 ? (
        <EmptyState title="No prefixes yet.">
          No address ranges assigned to this site yet.
        </EmptyState>
      ) : (
        <DataTable
          data={rows}
          total={q.data?.count}
          columns={columns}
          flexColumn="description"
          tableId="prefix-embedded"
          searchable
          searchPlaceholder="Search prefixes…"
        />
      )}
      {adding && (
        <SiteAddSpaceDialog siteId={siteId} onClose={() => setAdding(false)} />
      )}
      <SiteAssignPrefixDialog
        siteId={siteId}
        siteName={siteName}
        open={assigning}
        onOpenChange={setAssigning}
      />
    </div>
  )
}

/** What runs at a site, in two honest groups.
 *
 * A VM's site is its own field and a cluster's site is not inherited (a central
 * cluster routinely runs branch workloads), so "placed here" and "hosted here"
 * are different questions. Both are worth answering on a site page. */
function SiteVmsTable({ siteId }: { siteId: string }) {
  const placed = useQuery({
    queryKey: ["site-vms", siteId],
    queryFn: () =>
      api<Paginated<VirtualMachine>>(
        `/api/virtual-machines/?site=${siteId}&page_size=500`
      ),
  })
  // Hosted by a cluster that sits here, but carrying no site of their own.
  const hosted = useQuery({
    queryKey: ["site-cluster-vms", siteId],
    queryFn: () =>
      api<Paginated<VirtualMachine>>(
        `/api/virtual-machines/?cluster_site=${siteId}&page_size=500`
      ),
  })
  const columns = useMemo<ColumnDef<VirtualMachine>[]>(
    () =>
      buildVmColumns({
        include: [
          "name",
          "status",
          "power",
          "cluster",
          "vcpus",
          "memory",
          "primary_ip",
        ],
      }),
    []
  )

  if (placed.isLoading || hosted.isLoading) return <Loading />
  if (placed.isError) return <QueryError error={placed.error} />
  const placedRows = placed.data?.results ?? []
  const placedIds = new Set(placedRows.map((v) => v.id))
  const hostedRows = (hosted.data?.results ?? []).filter(
    (v) => !placedIds.has(v.id)
  )

  if (placedRows.length === 0 && hostedRows.length === 0)
    return (
      <p className="text-sm text-muted-foreground">
        No virtual machines are placed at or hosted from this site.
      </p>
    )

  return (
    <div className="space-y-6">
      <section>
        <h3 className="mb-2 text-[11px] font-semibold tracking-wide text-foreground uppercase">
          Placed here
        </h3>
        {placedRows.length === 0 ? (
          <p className="text-sm text-muted-foreground">
            No VM has this site set. A VM's site is its own field - set it on
            the VM, or tick <strong>Give VMs on this cluster its site</strong>{" "}
            on a cluster that really is here.
          </p>
        ) : (
          <DataTable
            data={placedRows}
            total={placed.data?.count}
            columns={columns}
            flexColumn="primary_ip"
            searchable
            searchPlaceholder="Search virtual machines…"
          />
        )}
      </section>

      {hostedRows.length > 0 && (
        <section>
          <h3 className="mb-2 text-[11px] font-semibold tracking-wide text-foreground uppercase">
            Hosted by clusters here ({hostedRows.length})
          </h3>
          <p className="mb-2 text-xs text-muted-foreground">
            These run on a cluster at this site but have no site of their own,
            so they are not counted above.
          </p>
          <DataTable
            data={hostedRows}
            columns={columns}
            flexColumn="primary_ip"
            searchable
            searchPlaceholder="Search virtual machines…"
          />
        </section>
      )}
    </div>
  )
}

function SiteVlansTable({ siteId }: { siteId: string }) {
  const q = useQuery({
    queryKey: ["site-vlans", siteId],
    queryFn: () =>
      api<Paginated<VLAN>>(`/api/vlans/?site=${siteId}&page_size=500`),
  })
  const columns = useMemo<ColumnDef<VLAN>[]>(
    () =>
      buildVlanColumns({
        include: ["vlan_id", "name", "prefixes", "description", "updated"],
      }),
    []
  )

  if (q.isLoading) return <Loading />
  if (q.isError) return <QueryError error={q.error} />
  const rows = q.data?.results ?? []
  if (rows.length === 0)
    return (
      <p className="text-sm text-muted-foreground">No VLANs at this site.</p>
    )
  return (
    <DataTable
      data={rows}
      total={q.data?.count}
      columns={columns}
      flexColumn="description"
      searchable
      searchPlaceholder="Search VLANs…"
    />
  )
}

/** The site's IANA zone plus its current local time - so an operator can read
 * the offset between sites at a glance. Recomputed each render (cheap; the page
 * isn't a clock, it just needs to be right when opened). */
function SiteLocalTime({ tz }: { tz: string }) {
  let local = ""
  try {
    local = new Intl.DateTimeFormat(undefined, {
      timeZone: tz,
      hour: "2-digit",
      minute: "2-digit",
    }).format(new Date())
  } catch {
    // Unknown zone (shouldn't pass validation) - show the name alone.
  }
  return (
    <span className="text-xs">
      {tz}
      {local && <span className="ml-2 text-muted-foreground">{local}</span>}
    </span>
  )
}

/** The site's attributes, grouped into labelled tables - the detail that used
 * to crowd the page header. Only the name, compliance badge, location, tags and
 * description stay up top; everything else reads here. */
function SiteOverview({
  site: s,
  humanIds,
  onGoTab,
}: {
  site: Site
  humanIds: boolean
  onGoTab: (tab: "prefixes" | "vlans") => void
}) {
  const details: KvRow[] = [
    ...(humanIds && s.numid != null
      ? [
          {
            label: "Number",
            value: <span className="num font-mono">#{s.numid}</span>,
          } satisfies KvRow,
        ]
      : []),
    {
      label: "Short name",
      value: s.code ? <span className="font-mono">{s.code}</span> : dash,
      copy: s.code || undefined,
    },
    {
      label: "Address",
      value: s.location || dash,
      copy: s.location || undefined,
    },
    {
      label: "Time zone",
      value: s.time_zone ? <SiteLocalTime tz={s.time_zone} /> : dash,
    },
    {
      label: "Gateway policy",
      value: <span className="text-xs">{POLICY_LABEL[s.gateway_policy]}</span>,
    },
  ]

  const scope: KvRow[] = [
    {
      label: "Prefixes",
      value: (
        <button
          type="button"
          onClick={() => onGoTab("prefixes")}
          className="link num"
        >
          {s.prefix_count}
        </button>
      ),
    },
    {
      label: "VLANs",
      value: (
        <button
          type="button"
          onClick={() => onGoTab("vlans")}
          className="link num"
        >
          {s.vlan_count}
        </button>
      ),
    },
  ]

  return (
    <div className="space-y-6">
      <div className="grid gap-6 lg:grid-cols-2">
        <KvCard title="Details" rows={details} />
        {/* Spans both left-column rows (Details + Scope) so the map fills
            the whole right side down to Images. */}
        <section className="flex flex-col lg:row-span-2">
          <h2 className="mb-2 text-[11px] font-semibold tracking-wide text-foreground uppercase">
            On the map
          </h2>
          <div className="relative min-h-60 flex-1 overflow-hidden rounded-lg border border-border">
            <MiniMap
              className="h-full w-full"
              highlightSiteId={s.id}
              onlyConnectionsOf={s.id}
            />
            <Link
              to="/site-map"
              className="absolute right-2 bottom-2 z-[500] rounded-md border border-border bg-background/85 px-2 py-1 text-[11px] backdrop-blur hover:bg-background"
              title="Open the Site map"
            >
              Open map →
            </Link>
          </div>
        </section>
        <KvCard title="Scope" rows={scope} />
        <DeliveryContactsCard siteId={s.id} siteName={s.name} />
        <CustomFieldValues
          model="site"
          values={s.custom_fields}
          layout="cards"
        />
      </div>
      <ObjectImages apiBase={`/api/sites/${s.id}`} objectType="site" />
    </div>
  )
}
