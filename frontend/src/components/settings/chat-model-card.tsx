import { changedOnly } from "@/lib/changed-only"
import { useEffect, useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type { ChatConnection } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { Button } from "@/components/ui/button"
import { SettingsCard } from "@/components/settings/settings-card"
import { FormCheckbox } from "@/components/forms/checkbox"
import { FormSelect } from "@/components/forms/select"
import { FormText } from "@/components/forms/text"
import { useFieldErrors } from "@/components/forms/use-field-errors"

/** Where the in-app chat sends a conversation. Deployment tier: it decides
 * what leaves the network and where the key lives. */
export function ChatModelCard() {
  const qc = useQueryClient()
  const q = useQuery({
    queryKey: ["chat-connection"],
    queryFn: () => api<ChatConnection>("/api/assistant/connection/"),
  })
  const [provider, setProvider] = useState("")
  const [model, setModel] = useState("")
  const [baseUrl, setBaseUrl] = useState("")
  const [verify, setVerify] = useState(true)
  const [key, setKey] = useState("")
  const [auth, setAuth] = useState<ChatConnection["ai_auth"]>("entra")
  const [directory, setDirectory] = useState("")
  const [client, setClient] = useState("")
  const [authority, setAuthority] = useState("")
  const [secret, setSecret] = useState("")

  useEffect(() => {
    if (!q.data) return
    setProvider(q.data.ai_provider)
    setModel(q.data.ai_model)
    setBaseUrl(q.data.ai_base_url)
    setVerify(q.data.ai_verify_tls)
    setAuth(q.data.ai_auth)
    setDirectory(q.data.ai_directory_id)
    setClient(q.data.ai_client_id)
    setAuthority(q.data.ai_authority)
  }, [q.data])

  const chosen = q.data?.providers.find((p) => p.kind === provider)
  const azure = provider === "azure"
  const signsIn = azure && auth === "entra"

  const patch = changedOnly(
    {
      ai_provider: provider,
      ai_model: model,
      ai_base_url: baseUrl,
      ai_verify_tls: verify,
      ...(key && !signsIn ? { ai_api_key: key } : {}),
      ...(azure ? { ai_auth: auth } : {}),
      ...(signsIn
        ? {
            ai_directory_id: directory,
            ai_client_id: client,
            ai_authority: authority,
          }
        : {}),
      ...(signsIn && secret ? { ai_client_secret: secret } : {}),
    },
    q.data
  )

  const { fieldErrors, handleApiError, reset } = useFieldErrors()
  const save = useMutation({
    mutationFn: () =>
      api<ChatConnection>("/api/assistant/connection/", {
        method: "PUT",
        body: JSON.stringify(patch),
      }),
    onSuccess: () => {
      toast.success("Saved")
      setKey("")
      setSecret("")
      reset()
      void qc.invalidateQueries({ queryKey: ["chat-connection"] })
      void qc.invalidateQueries({ queryKey: ["chat-status"] })
    },
    onError: (e) => {
      const msg = handleApiError(e)
      if (msg) toast.error(msg)
    },
  })

  const test = useMutation({
    mutationFn: () =>
      api<{ ok: boolean; model: string; reply: string }>(
        "/api/assistant/connection/test/",
        { method: "POST" }
      ),
    onSuccess: (r) =>
      toast.success(`${r.model} works. Answer: ${r.reply || "(nothing)"}`),
    onError: (e) => apiErrorToast(e),
  })

  return (
    <SettingsCard
      title="Assistant model"
      description="The model behind the chat in the top bar. Turn the chat on above, for each tenant."
      onSave={() => save.mutate()}
      saving={save.isPending}
      dirty={!!q.data && Object.keys(patch).length > 0}
      footer={
        <Button
          writes="POST /api/assistant/connection/test/"
          size="sm"
          variant="outline"
          onClick={() => test.mutate()}
          disabled={test.isPending || !provider}
        >
          {test.isPending ? "Testing…" : "Test connection"}
        </Button>
      }
    >
      <FormSelect
        label="Provider"
        value={provider || null}
        onChange={(v) => {
          const next = v ?? ""
          setProvider(next)
          setKey("")
          setSecret("")
          reset()
          const spec = q.data?.providers.find((p) => p.kind === next)
          if (spec) {
            setModel(spec.default_model)
            setBaseUrl(next === "local" ? spec.default_base_url : "")
          }
        }}
        noneLabel="None"
        options={(q.data?.providers ?? []).map((p) => ({
          value: p.kind,
          label: p.label,
        }))}
      />
      {chosen && <p className="text-xs text-muted-foreground">{chosen.hint}</p>}
      {provider && (
        <>
          {azure ? (
            <>
              <FormText
                label="Server address"
                info="The endpoint of your resource in Azure. You can paste the whole address, Danbyte keeps the part it needs."
                error={fieldErrors.ai_base_url}
                value={baseUrl}
                onChange={setBaseUrl}
                placeholder="https://name.openai.azure.com"
                mono
              />
              <FormText
                label="Deployment name"
                info="The name you gave the model in Azure. It can differ from the name of the model."
                error={fieldErrors.ai_model}
                value={model}
                onChange={setModel}
                mono
              />
              <FormSelect
                label="Sign-in"
                info="Entra ID: Danbyte signs in as an application, which you can limit to this one resource. API key: a key of the resource."
                error={fieldErrors.ai_auth}
                value={auth}
                onChange={(v) => setAuth(v === "key" ? "key" : "entra")}
                options={[
                  { value: "entra", label: "Entra ID" },
                  { value: "key", label: "API key" },
                ]}
              />
            </>
          ) : (
            <>
              <FormText
                label="Model"
                value={model}
                onChange={setModel}
                placeholder={chosen?.default_model}
                mono
              />
              <FormText
                label="Server address"
                hint={
                  provider === "local"
                    ? "Your own model server, for example http://127.0.0.1:11434"
                    : "Empty uses the address of the provider."
                }
                value={baseUrl}
                onChange={setBaseUrl}
                placeholder={chosen?.default_base_url}
                mono
              />
            </>
          )}
          {signsIn && (
            <>
              <FormText
                label="Directory (tenant) ID"
                error={fieldErrors.ai_directory_id}
                value={directory}
                onChange={setDirectory}
                mono
              />
              <FormText
                label="Application (client) ID"
                error={fieldErrors.ai_client_id}
                value={client}
                onChange={setClient}
                mono
              />
              <FormText
                label="Client secret"
                info="The value of the secret, not its ID."
                error={fieldErrors.ai_client_secret}
                type="password"
                value={secret}
                onChange={setSecret}
                placeholder={
                  q.data?.ai_client_secret_set
                    ? "Leave empty to keep the saved value"
                    : ""
                }
                autoComplete="off"
              />
              <FormText
                label="Sign-in endpoint"
                info="Empty uses the public Azure cloud."
                error={fieldErrors.ai_authority}
                value={authority}
                onChange={setAuthority}
                placeholder="https://login.microsoftonline.com"
                mono
              />
            </>
          )}
          {chosen?.needs_key && !signsIn && (
            <FormText
              label="API key"
              error={fieldErrors.ai_api_key}
              type="password"
              value={key}
              onChange={setKey}
              placeholder={
                q.data?.ai_api_key_set
                  ? "Leave empty to keep the saved value"
                  : ""
              }
              autoComplete="off"
            />
          )}
          {!azure && (
            <FormCheckbox
              label="Check the TLS certificate"
              checked={verify}
              onChange={setVerify}
            />
          )}
        </>
      )}
    </SettingsCard>
  )
}
