import { createFileRoute } from "@tanstack/react-router"
import { useQuery } from "@tanstack/react-query"
import { useMemo, useState } from "react"

import { FileUp, Upload } from "lucide-react"

import { api } from "@/lib/api"
import type { Certificate, Paginated } from "@/lib/api"
import { DataTable } from "@/components/data-table"
import { ListPageShell } from "@/components/list-page-shell"
import { EmptyState } from "@/components/empty-state"
import { Button } from "@/components/ui/button"
import { buildCertificateColumns } from "@/components/columns/certificate-columns"
import { SafeBulkEditBar } from "@/components/safe-bulk-edit-bar"
import { useUrlTableFilters } from "@/components/table-filters"
import { UploadCertificateDialog } from "@/components/monitoring/upload-certificate-dialog"
import { ImportCertificatesDialog } from "@/components/monitoring/import-certificates-dialog"
import { useMe } from "@/lib/use-me"
import { useUrlSearch } from "@/lib/url-filters"

export const Route = createFileRoute("/certificates/")({
  component: CertificatesPage,
  // Deep-link filters from the monitoring cert-health tiles, e.g.
  // /certificates?expiry=healthy or ?self_signed=self. Keys are optional so
  // plain links to /certificates (no filter) stay valid.
  validateSearch: (
    s: Record<string, unknown>
  ): { expiry?: string; self_signed?: string } => {
    const out: { expiry?: string; self_signed?: string } = {}
    if (typeof s.expiry === "string") out.expiry = s.expiry
    if (typeof s.self_signed === "string") out.self_signed = s.self_signed
    return out
  },
})

function CertificatesPage() {
  const [q, setQ] = useUrlSearch()
  const [uploadOpen, setUploadOpen] = useState(false)
  const [importOpen, setImportOpen] = useState(false)
  const [selected, setSelected] = useState<Certificate[]>([])
  const { canDo } = useMe()
  const canEdit = canDo("certificate", "change")
  const canDelete = canDo("certificate", "delete")
  const selectable = canEdit || canDelete

  // Server-side search over subject / issuer / fingerprint. The list arrives
  // ordered by not_after (soonest to expire first), so the default view leads
  // with what needs attention; the facet rail below refines client-side.
  const query = useQuery({
    queryKey: ["certificates", q],
    queryFn: () =>
      api<Paginated<Certificate>>(
        `/api/monitoring/certificates/?${new URLSearchParams({
          search: q,
          page_size: "500",
        }).toString()}`
      ),
  })
  const allRows = useMemo(() => query.data?.results ?? [], [query.data])

  // The rail carries the facets the factory declares - expiry urgency, key
  // algorithm and trust (self-signed vs CA-issued). The facet-source columns
  // and the render columns are the same set here.
  const columns = useMemo(
    () => buildCertificateColumns<Certificate>({ selection: selectable }),
    [selectable]
  )
  // `?expiry=` / `?self_signed=` (a cert-health tile's link) are the facet
  // params themselves. Facet ids: "expiry" (expired|critical|warning|healthy)
  // and "self_signed" (self|ca) - see certificate-columns.tsx.
  const {
    rail,
    filteredRows,
    snapshot,
    restore,
    activeCount,
    columns: wiredColumns,
  } = useUrlTableFilters(columns, allRows)

  return (
    <ListPageShell
      title="Certificates"
      count={query.data ? filteredRows.length : undefined}
      rail={rail}
      savedViews={{
        objectType: "certificate",
        filters: { snapshot, restore, activeCount },
      }}
      search={{
        value: q,
        onChange: setQ,
        placeholder: "Filter by subject, issuer, fingerprint…",
      }}
      actions={
        canDo("certificate", "add") ? (
          <div className="flex items-center gap-2">
            <Button
              writes="POST /api/monitoring/certificates/import-bundle/"
              size="sm"
              variant="outline"
              onClick={() => setImportOpen(true)}
            >
              <FileUp className="h-3.5 w-3.5" /> Import bundle
            </Button>
            <Button
              writes="POST /api/monitoring/certificates/"
              size="sm"
              onClick={() => setUploadOpen(true)}
            >
              <Upload className="h-3.5 w-3.5" /> Upload certificate
            </Button>
          </div>
        ) : undefined
      }
      query={query}
    >
      {allRows.length === 0 ? (
        <EmptyState title="No certificates yet.">
          Upload a public certificate to declare what an object should present,
          or wait for a <span className="font-mono">tls_cert</span> check to
          observe what an endpoint is actually serving. Either way the row is
          keyed by its fingerprint, so an uploaded certificate and its
          observation collapse into one.
        </EmptyState>
      ) : (
        <DataTable
          data={filteredRows}
          columns={wiredColumns}
          flexColumn="issuer"
          tableId="certificates"
          onSelectedRowsChange={selectable ? setSelected : undefined}
          selectedRows={selectable ? selected : undefined}
        />
      )}
      <SafeBulkEditBar
        selected={selected}
        endpoint="/api/monitoring/certificates/"
        noun={["certificate", "certificates"]}
        invalidate={[["certificates"]]}
        onCleared={() => setSelected([])}
        canEdit={canEdit}
        canDelete={canDelete}
        ioType="certificate"
      />

      <UploadCertificateDialog open={uploadOpen} onOpenChange={setUploadOpen} />
      <ImportCertificatesDialog
        open={importOpen}
        onOpenChange={setImportOpen}
      />
    </ListPageShell>
  )
}
