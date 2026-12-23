import { useEffect, useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"

import { useRouter } from "@tanstack/react-router"
import { toast } from "sonner"

import { ApiError, api, setNoticeHandler } from "@/lib/api"
import type { Notice } from "@/lib/api"
import { setProofAsker } from "@/lib/prove"
import type { ProofQuestion } from "@/lib/prove"
import { apiErrorToast } from "@/lib/api-toast"
import { FormText } from "@/components/forms"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"

interface ProveState {
  method: "password" | "totp" | "sso" | ""
  provider: string
  seconds_left: number
  /** Why the last sign-in at the identity provider confirmed nothing. */
  said: string
}

const URL = "/api/auth/prove/"
const KEY = ["prove"]

/** Asks who is there, once for the whole app; lib/prove.ts opens it. */
export function ProveDialogHost() {
  const router = useRouter({ warn: false })
  const [q, setQ] = useState<ProofQuestion | null>(null)
  useEffect(() => {
    setProofAsker(setQuestion)
    // A moment later, or the form's own "saved" lies on top of it.
    const show = ({ text, page, label }: Notice) =>
      toast.info(text, {
        duration: 15_000,
        ...(page
          ? {
              action: {
                label: label || "Open",
                onClick: () => router.navigate({ href: page }),
              },
            }
          : {}),
      })
    setNoticeHandler((n) => setTimeout(() => show(n), 400))
    function setQuestion(next: ProofQuestion) {
      setQ(next)
    }
    return () => {
      setProofAsker(null)
      setNoticeHandler(null)
    }
  }, [router])
  if (!q) return null
  const end = (how: "done" | "cancel") => {
    setQ(null)
    q[how]()
  }
  return (
    <Dialog open onOpenChange={(o) => !o && end("cancel")}>
      <DialogContent className="sm:max-w-sm">
        <DialogHeader>
          <DialogTitle>Prove it's you</DialogTitle>
          <DialogDescription>
            {q.to && (
              <span className="block break-words text-foreground">
                To {q.to}.
              </span>
            )}
            {q.counts || "It counts for five minutes, in this browser only."}
          </DialogDescription>
        </DialogHeader>
        <ProveBody
          hint={q.hint}
          onDone={() => end("done")}
          onCancel={() => end("cancel")}
        />
      </DialogContent>
    </Dialog>
  )
}

function ProveBody({
  hint,
  onDone,
  onCancel,
}: {
  hint?: string
  onDone: () => void
  onCancel: () => void
}) {
  const qc = useQueryClient()
  const [value, setValue] = useState("")
  const [error, setError] = useState<string>()
  // Set while the identity provider's window is open: the answer lands there.
  const [away, setAway] = useState(false)
  const state = useQuery({
    queryKey: KEY,
    queryFn: () => api<ProveState>(URL),
    staleTime: 0,
    gcTime: 0,
    refetchInterval: away ? 1500 : false,
    refetchIntervalInBackground: true,
  })
  const proved = away && (state.data?.seconds_left ?? 0) > 0
  useEffect(() => {
    if (proved) onDone()
    // Once, when the answer arrives.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [proved])

  // The provider answered, and that wasn't enough.
  const refused = state.data?.said ?? ""
  useEffect(() => {
    if (refused) setAway(false)
  }, [refused])

  const prove = useMutation({
    mutationFn: (body: Record<string, string>) =>
      api<ProveState>(URL, { method: "POST", body: JSON.stringify(body) }),
    onSuccess: () => {
      qc.removeQueries({ queryKey: KEY })
      onDone()
    },
    onError: (err) => {
      setValue("")
      const body = (err instanceof ApiError ? err.body : null) as Record<
        string,
        unknown
      > | null
      const said = body?.password ?? body?.code
      if (Array.isArray(said)) setError(said.join(" "))
      else apiErrorToast(err)
    },
  })

  if (state.isLoading) return <Loading />
  if (state.isError) return <QueryError error={state.error} />
  const how = state.data!.method

  if (how === "")
    return (
      <p className="text-sm">
        This account has no password, authenticator or identity provider to
        prove it's you with. Ask an administrator. {hint}
      </p>
    )
  if (how === "sso")
    return (
      <>
        {refused && !away && (
          <p className="text-sm text-destructive">
            {refused} {hint}
          </p>
        )}
        <p className="text-sm">
          {away
            ? "Waiting for the other window…"
            : `Sign in again at ${state.data!.provider}, in a new window.`}
        </p>
        <DialogFooter>
          <Button variant="outline" onClick={onCancel}>
            Cancel
          </Button>
          <Button
            onClick={() => {
              window.open(
                "/api/auth/prove/sso/",
                "danbyte-prove",
                "popup,width=520,height=720"
              )
              setAway(true)
            }}
          >
            Sign in again
          </Button>
        </DialogFooter>
      </>
    )
  return (
    <form
      className="grid gap-4"
      onSubmit={(e) => {
        // Portalled inside another form's tree: don't submit that one.
        e.preventDefault()
        e.stopPropagation()
        setError(undefined)
        prove.mutate(how === "totp" ? { code: value } : { password: value })
      }}
    >
      {how === "totp" ? (
        <FormText
          label="Code from your authenticator"
          value={value}
          onChange={setValue}
          error={error}
          inputMode="numeric"
          autoComplete="one-time-code"
          autoFocus
        />
      ) : (
        <FormText
          label="Your Danbyte password"
          type="password"
          value={value}
          onChange={setValue}
          error={error}
          autoComplete="current-password"
          autoFocus
        />
      )}
      {/* Not FormFooter: inside a change set that one says something else. */}
      <DialogFooter>
        <Button type="button" variant="outline" onClick={onCancel}>
          Cancel
        </Button>
        <Button type="submit" disabled={prove.isPending || !value}>
          {prove.isPending ? "Checking…" : "Continue"}
        </Button>
      </DialogFooter>
    </form>
  )
}
