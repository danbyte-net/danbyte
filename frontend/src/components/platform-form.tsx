import { useEffect, useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import {
  type ExportTemplate,
  type ManufacturerOption,
  type Platform,
  type PlatformGroupOption,
  type PlatformWritePayload,
} from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import {
  FormCombobox,
  FormFooter,
  FormSection,
  FormTags,
  FormText,
  FormTextarea,
  QuickAddDialog,
  useFieldErrors,
} from "@/components/forms"
import {
  LifecycleFormSection,
  lifecycleFormValue,
  lifecyclePayload,
} from "@/components/lifecycle-fields"
import { usePlatformVersions } from "@/components/platform-software-dialogs"
import { useSaveObject } from "@/lib/save-object"
import { ScopeField, useScopeState } from "@/components/local-catalog"

export interface PlatformFormProps {
  platform?: Platform
  onSaved: (p: Platform) => void
  onCancel: () => void
}

function slugify(s: string): string {
  return s
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, 50)
}

export function PlatformForm({
  platform,
  onSaved,
  onCancel,
}: PlatformFormProps) {
  const isEdit = !!platform
  const qc = useQueryClient()
  const { fieldErrors, handleApiError, reset } = useFieldErrors()
  const saveObject = useSaveObject()

  const [name, setName] = useState(platform?.name ?? "")
  const [slug, setSlug] = useState(platform?.slug ?? "")
  const [slugDirty, setSlugDirty] = useState(isEdit)
  const [groupId, setGroupId] = useState<string | null>(
    platform?.group?.id ?? null
  )
  const [manufacturerId, setManufacturerId] = useState<string | null>(
    platform?.manufacturer?.id ?? null
  )
  const [configTemplateId, setConfigTemplateId] = useState<string | null>(
    platform?.config_template?.id ?? null
  )
  const [targetVersion, setTargetVersion] = useState(
    platform?.target_version ?? ""
  )
  const [versionPattern, setVersionPattern] = useState(
    platform?.version_pattern ?? ""
  )
  const [license, setLicense] = useState(platform?.license ?? "")
  const [purlTemplate, setPurlTemplate] = useState(
    platform?.purl_template ?? ""
  )
  const [cpeTemplate, setCpeTemplate] = useState(platform?.cpe_template ?? "")
  const [description, setDescription] = useState(platform?.description ?? "")
  const scope = useScopeState(isEdit)
  const [lifecycle, setLifecycle] = useState(lifecycleFormValue(platform))
  const [tagIds, setTagIds] = useState<number[]>(
    platform?.tags?.map((t) => t.id) ?? []
  )

  useEffect(() => {
    if (!platform) return
    setName(platform.name)
    setSlug(platform.slug)
    setSlugDirty(true)
    setGroupId(platform.group?.id ?? null)
    setManufacturerId(platform.manufacturer?.id ?? null)
    setConfigTemplateId(platform.config_template?.id ?? null)
    setTargetVersion(platform.target_version ?? "")
    setVersionPattern(platform.version_pattern ?? "")
    setLicense(platform.license ?? "")
    setPurlTemplate(platform.purl_template ?? "")
    setCpeTemplate(platform.cpe_template ?? "")
    setDescription(platform.description)
    setLifecycle(lifecycleFormValue(platform))
    setTagIds(platform.tags?.map((t) => t.id) ?? [])
    reset()
  }, [platform, reset])

  function onNameChange(v: string) {
    setName(v)
    if (!slugDirty && !isEdit) setSlug(slugify(v))
  }

  const groups = useQuery({
    queryKey: ["platform-groups-picker"],
    queryFn: () =>
      apiAll<PlatformGroupOption>("/api/platform-groups/?picker=1"),
    staleTime: 10 * 60_000,
  })
  const manufacturers = useQuery({
    queryKey: ["manufacturers-picker"],
    queryFn: () => apiAll<ManufacturerOption>("/api/manufacturers/?picker=1"),
    staleTime: 10 * 60_000,
  })
  const templates = useQuery({
    queryKey: ["export-templates", "device"],
    queryFn: () =>
      apiAll<ExportTemplate>("/api/export-templates/?object_type=device"),
    staleTime: 5 * 60_000,
  })

  const versions = usePlatformVersions(platform?.id)

  const mutation = useMutation({
    mutationFn: async () => {
      const payload: PlatformWritePayload = {
        name: name.trim(),
        slug: slug.trim() || slugify(name),
        group_id: groupId,
        manufacturer_id: manufacturerId,
        config_template_id: configTemplateId,
        target_version: targetVersion.trim(),
        version_pattern: versionPattern.trim(),
        license: license.trim(),
        purl_template: purlTemplate.trim(),
        cpe_template: cpeTemplate.trim(),
        description: description.trim(),
        tag_ids: tagIds,
        ...lifecyclePayload(lifecycle),
        ...scope.payload,
      }
      return saveObject<Platform>({
        objectType: "api.platform",
        endpoint: "/api/platforms/",
        id: isEdit ? platform!.id : undefined,
        base: platform,
        payload,
      })
    },
    onSuccess: (saved) => {
      qc.invalidateQueries({ queryKey: ["platforms"] })
      qc.invalidateQueries({ queryKey: ["platforms-picker"] })
      qc.invalidateQueries({ queryKey: ["platform", saved.id] })
      toast.success(isEdit ? `Updated ${saved.name}` : `Created ${saved.name}`)
      onSaved(saved)
    },
    onError: (err) => {
      const msg = handleApiError(err)
      if (msg) toast.error(msg)
    },
  })

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault()
        mutation.mutate()
      }}
      className="@container grid gap-4"
    >
      <FormSection title="Platform" card>
        <div className="grid gap-3 @md:grid-cols-2">
          <FormText
            label="Name"
            required
            autoFocus={!isEdit}
            value={name}
            onChange={onNameChange}
            placeholder="Cisco IOS-XE 17"
            error={fieldErrors.name}
          />
          <FormText
            label="Slug"
            hint="URL-safe id"
            placeholder="cisco-ios-xe-17"
            value={slug}
            onChange={(v) => {
              setSlugDirty(true)
              setSlug(slugify(v))
            }}
            mono
            error={fieldErrors.slug}
          />
        </div>
        {scope.show && (
          <ScopeField
            value={scope.scope}
            onChange={scope.setScope}
            error={fieldErrors.owning_site_id}
          />
        )}
        <div className="grid gap-3 @md:grid-cols-2">
          <FormCombobox
            label="Group"
            hint="optional"
            value={groupId}
            onChange={setGroupId}
            options={(groups.data?.results ?? []).map((g) => ({
              value: g.id,
              label: g.name,
            }))}
            noneLabel="No group"
            placeholder="Select a group…"
            searchPlaceholder="Search groups…"
            emptyText="No platform groups."
            error={fieldErrors.group_id}
            quickAdd={
              <QuickAddDialog
                title="New platform group"
                endpoint="/api/platform-groups/"
                fields={[{ name: "name", label: "Name", required: true }]}
                onCreated={(g) => {
                  qc.invalidateQueries({ queryKey: ["platform-groups-picker"] })
                  qc.invalidateQueries({ queryKey: ["platform-groups"] })
                  setGroupId(g.id)
                }}
              />
            }
          />
          <FormCombobox
            label="Manufacturer"
            hint="optional"
            value={manufacturerId}
            onChange={setManufacturerId}
            options={(manufacturers.data?.results ?? []).map((m) => ({
              value: m.id,
              label: m.name,
            }))}
            noneLabel="No manufacturer"
            placeholder="Select a manufacturer…"
            searchPlaceholder="Search manufacturers…"
            emptyText="No manufacturers."
            error={fieldErrors.manufacturer_id}
            quickAdd={
              <QuickAddDialog
                title="New manufacturer"
                endpoint="/api/manufacturers/"
                fields={[{ name: "name", label: "Name", required: true }]}
                onCreated={(m) => {
                  qc.invalidateQueries({ queryKey: ["manufacturers-picker"] })
                  setManufacturerId(m.id)
                }}
              />
            }
          />
        </div>
        <FormCombobox
          label="Config template"
          hint="optional"
          value={configTemplateId}
          onChange={setConfigTemplateId}
          options={(templates.data?.results ?? []).map((t) => ({
            value: t.id,
            label: t.name,
          }))}
          noneLabel="No config template"
          placeholder="Select a template…"
          searchPlaceholder="Search templates…"
          emptyText="No device export templates."
          error={fieldErrors.config_template_id}
        />
        <div className="grid gap-3 @md:grid-cols-2">
          <FormText
            label="Target version"
            value={targetVersion}
            onChange={setTargetVersion}
            mono
            placeholder="17.9.5"
            suggestions={versions.data?.results.map((v) => v.version)}
            error={fieldErrors.target_version}
          />
          <FormText
            label="Version pattern"
            info={
              <>
                A regular expression that reads the running version out of SNMP
                sysDescr, tried before the built-in Cisco, Juniper and Arista
                readers. One capture group, or a group named{" "}
                <code>version</code>.
              </>
            }
            value={versionPattern}
            onChange={setVersionPattern}
            mono
            placeholder="Version (?P<version>\S+),"
            error={fieldErrors.version_pattern}
          />
        </div>
        <FormText
          label="License"
          info={
            <>
              An SPDX licence expression, such as <code>MIT</code> or{" "}
              <code>MIT OR Apache-2.0</code>. The SBOM reports it.
            </>
          }
          value={license}
          onChange={setLicense}
          mono
          placeholder="GPL-2.0-only"
          error={fieldErrors.license}
        />
        <FormText
          label="Package URL"
          info={
            <>
              A purl template for the SBOM, such as{" "}
              <code>pkg:deb/debian/frr@{"{version}"}</code>.{" "}
              <code>{"{version}"}</code> and <code>{"{os_version}"}</code> are
              filled in per host.
            </>
          }
          value={purlTemplate}
          onChange={setPurlTemplate}
          mono
          placeholder="pkg:deb/debian/debian@{version}"
          error={fieldErrors.purl_template}
        />
        <FormText
          label="CPE"
          info={
            <>A CPE 2.3 template for the SBOM, with the same placeholders.</>
          }
          value={cpeTemplate}
          onChange={setCpeTemplate}
          mono
          placeholder="cpe:2.3:o:debian:debian_linux:{version}:*:*:*:*:*:*:*"
          error={fieldErrors.cpe_template}
        />
        <FormTextarea
          label="Description"
          value={description}
          onChange={setDescription}
          error={fieldErrors.description}
        />
        {/* Carries its own "Lifecycle" heading, so it sits inside the card as
            a divided sub-group rather than getting a second title above it. */}
        <LifecycleFormSection
          value={lifecycle}
          onChange={setLifecycle}
          errors={fieldErrors}
        />
      </FormSection>
      <FormTags
        label="Tags"
        value={tagIds}
        onChange={setTagIds}
        error={fieldErrors.tag_ids}
      />
      <FormFooter
        onCancel={onCancel}
        submitting={mutation.isPending}
        submitLabel={isEdit ? "Save changes" : "Create platform"}
      />
    </form>
  )
}
