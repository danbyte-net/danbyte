import { useEffect, useState } from "react"
import { useMutation, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import {
  type AutomationKind,
  type AutomationTarget,
  type AutomationTargetWritePayload,
} from "@/lib/api"
import {
  FormCheckbox,
  FormFooter,
  FormSection,
  FormSelect,
  FormText,
  FormTextarea,
  useFieldErrors,
} from "@/components/forms"
import { ScriptPicker } from "@/components/script-picker"
import { OldSignatureInfo } from "@/components/old-signature-info"
import { useSaveObject } from "@/lib/save-object"

export interface AutomationTargetFormProps {
  target?: AutomationTarget
  onSaved: (v: AutomationTarget) => void
  onCancel: () => void
}

export function AutomationTargetForm({
  target,
  onSaved,
  onCancel,
}: AutomationTargetFormProps) {
  const isEdit = !!target
  const qc = useQueryClient()
  const { fieldErrors, handleApiError, reset } = useFieldErrors()
  const saveObject = useSaveObject()

  const [name, setName] = useState(target?.name ?? "")
  const [kind, setKind] = useState<AutomationKind>(target?.kind ?? "awx")
  const [enabled, setEnabled] = useState(target?.enabled ?? true)
  const [baseUrl, setBaseUrl] = useState(target?.base_url ?? "")
  const [script, setScript] = useState<string | null>(target?.script ?? null)
  const [jobTemplateId, setJobTemplateId] = useState(
    target?.job_template_id ?? ""
  )
  const [token, setToken] = useState("")
  const [sslVerify, setSslVerify] = useState(target?.ssl_verify ?? true)
  const [oldSignature, setOldSignature] = useState(
    target?.accept_old_signature ?? false
  )
  const [autoOnChange, setAutoOnChange] = useState(
    target?.auto_on_change ?? false
  )
  const [driftCheck, setDriftCheck] = useState(target?.drift_check ?? false)
  const [extraVars, setExtraVars] = useState(
    target?.extra_vars && Object.keys(target.extra_vars).length
      ? JSON.stringify(target.extra_vars, null, 2)
      : ""
  )
  const [jsonError, setJsonError] = useState<string | null>(null)

  useEffect(() => {
    if (!target) return
    setName(target.name)
    setKind(target.kind)
    setEnabled(target.enabled)
    setBaseUrl(target.base_url)
    setScript(target.script)
    setJobTemplateId(target.job_template_id)
    setToken("")
    setSslVerify(target.ssl_verify)
    setOldSignature(target.accept_old_signature)
    setAutoOnChange(target.auto_on_change)
    setDriftCheck(target.drift_check)
    setExtraVars(
      Object.keys(target.extra_vars ?? {}).length
        ? JSON.stringify(target.extra_vars, null, 2)
        : ""
    )
    reset()
  }, [target, reset])

  // A new target takes the new signature only, and without a secret none.
  const signsResults = kind === "webhook" && !!target?.token_set

  const mutation = useMutation({
    mutationFn: async () => {
      let extra: Record<string, unknown> = {}
      if (extraVars.trim()) {
        try {
          extra = JSON.parse(extraVars)
        } catch {
          setJsonError("Invalid JSON.")
          throw new Error("Invalid extra_vars JSON.")
        }
      }
      setJsonError(null)
      const payload: AutomationTargetWritePayload = {
        name: name.trim(),
        kind,
        enabled,
        base_url: kind === "script" ? "" : baseUrl.trim(),
        script: kind === "script" ? script : null,
        job_template_id: kind === "awx" ? jobTemplateId.trim() : "",
        ssl_verify: sslVerify,
        auto_on_change: autoOnChange,
        drift_check: driftCheck,
        extra_vars: extra,
        object_types: ["device"],
      }
      if (token.trim()) payload.token = token
      if (signsResults) payload.accept_old_signature = oldSignature
      return saveObject<AutomationTarget>({
        objectType: "integrations.automationtarget",
        endpoint: "/api/automation-targets/",
        id: isEdit ? target!.id : undefined,
        base: target,
        payload,
      })
    },
    onSuccess: (saved) => {
      qc.invalidateQueries({ queryKey: ["automation-targets"] })
      toast.success(isEdit ? `Updated ${saved.name}` : `Created ${saved.name}`)
      onSaved(saved)
    },
    onError: (err) => {
      if ((err as Error).message === "Invalid extra_vars JSON.") return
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
      <FormSection title="Target" card>
        <div className="grid gap-3 @md:grid-cols-2">
          <FormText
            label="Name"
            required
            autoFocus={!isEdit}
            value={name}
            onChange={setName}
            error={fieldErrors.name}
          />
          <FormSelect
            label="Kind"
            value={kind}
            onChange={(v) => setKind((v as AutomationKind) ?? "awx")}
            options={[
              { value: "awx", label: "Ansible AWX / AAP" },
              { value: "webhook", label: "Generic webhook" },
              { value: "script", label: "Danbyte script" },
            ]}
          />
        </div>

        {kind === "script" ? (
          <ScriptPicker
            value={script}
            onChange={setScript}
            required
            needsDeviceIds
            hint="Runs with the deployed ids in its device_ids parameter"
            error={fieldErrors.script}
          />
        ) : (
          <FormText
            label={kind === "awx" ? "AWX controller URL" : "Webhook URL"}
            required
            type="url"
            mono
            placeholder={
              kind === "awx"
                ? "https://awx.example.com"
                : "https://ci.example.com/hook"
            }
            value={baseUrl}
            onChange={setBaseUrl}
            error={fieldErrors.base_url}
          />
        )}

        {kind === "awx" && (
          <FormText
            label="Job template ID"
            required
            mono
            placeholder="42"
            value={jobTemplateId}
            onChange={setJobTemplateId}
            error={fieldErrors.job_template_id}
          />
        )}

        <FormCheckbox label="Enabled" checked={enabled} onChange={setEnabled} />
      </FormSection>

      {kind !== "script" && (
        <FormSection title="Credentials" card>
          <FormText
            label={kind === "awx" ? "Bearer token" : "Signing secret"}
            type="password"
            autoComplete="new-password"
            placeholder={target?.token_set ? "Saved - leave blank to keep" : ""}
            hint={
              kind === "awx"
                ? "AWX/AAP OAuth token (sent as Authorization: Bearer)"
                : "HMAC-SHA512 signs the payload in X-Danbyte-Signature"
            }
            value={token}
            onChange={setToken}
            error={fieldErrors.token}
          />
          <FormCheckbox
            label="Verify TLS certificate"
            checked={sslVerify}
            onChange={setSslVerify}
          />
          {signsResults && (
            <FormCheckbox
              label="Accept the old signature"
              checked={oldSignature}
              onChange={setOldSignature}
              hint={
                oldSignature
                  ? "Change your runner to the new signature, then turn this off"
                  : undefined
              }
              info={<OldSignatureInfo lastUsed={target.old_signature_at} />}
            />
          )}
        </FormSection>
      )}

      <FormSection title="Behaviour" card>
        <FormCheckbox
          label="Auto-deploy on change"
          checked={autoOnChange}
          onChange={setAutoOnChange}
          hint="Fire automatically when a device changes"
        />
        <FormCheckbox
          label="Use for scheduled drift checks"
          checked={driftCheck}
          onChange={setDriftCheck}
          hint="Only for jobs that check and never change a device"
        />
        <FormTextarea
          label="Extra vars (JSON)"
          hint={
            kind === "script"
              ? "Merged into the script's parameters"
              : "Merged into the AWX launch / webhook payload"
          }
          rows={4}
          value={extraVars}
          onChange={(v) => {
            setExtraVars(v)
            setJsonError(null)
          }}
          error={jsonError ?? fieldErrors.extra_vars}
        />
      </FormSection>

      <FormFooter
        onCancel={onCancel}
        submitting={mutation.isPending}
        submitLabel={isEdit ? "Save changes" : "Create target"}
      />
    </form>
  )
}
