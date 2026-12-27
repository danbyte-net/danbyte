import { useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type { ProblemSettings } from "@/lib/problems"
import { FormSection, FormText, useFieldErrors } from "@/components/forms"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { Button } from "@/components/ui/button"
import { problemKey, useRefreshProblems } from "./use-problems"
import { VisibleField } from "./visible-field"

const URL = "/api/problems/settings/"

/** The settings of the tenant. */
export function ProblemSettingsForm() {
  const q = useQuery({
    queryKey: problemKey("settings"),
    queryFn: () => api<ProblemSettings>(URL),
  })
  if (q.isError) return <QueryError error={q.error} />
  if (!q.data) return <Loading />
  return <Form saved={q.data} />
}

function Form({ saved }: { saved: ProblemSettings }) {
  const qc = useQueryClient()
  const refresh = useRefreshProblems()
  const { fieldErrors, handleApiError, reset } = useFieldErrors()
  const [visible, setVisible] = useState(saved.visible)
  const [groups, setGroups] = useState(() =>
    saved.visible_groups.map((g) => g.id)
  )
  const [keep, setKeep] = useState(String(saved.keep_closed_months ?? ""))
  const dirty =
    visible !== saved.visible ||
    keep !== String(saved.keep_closed_months ?? "") ||
    (visible === "some" &&
      groups.join() !== saved.visible_groups.map((g) => g.id).join())

  const save = useMutation({
    mutationFn: () =>
      api<ProblemSettings>(URL, {
        method: "PATCH",
        body: JSON.stringify({
          visible,
          visible_group_ids: visible === "some" ? groups : [],
          keep_closed_months: keep ? Number(keep) : null,
        }),
      }),
    onSuccess: (now) => {
      qc.setQueryData(problemKey("settings"), now)
      toast.success("Saved")
      void refresh()
    },
    onError: (e) => {
      const said = handleApiError(e)
      if (said) toast.error(said)
    },
  })
  return (
    <form
      className="max-w-xl"
      onSubmit={(e) => {
        e.preventDefault()
        reset()
        save.mutate()
      }}
    >
      <FormSection title="Problems" card>
        <VisibleField<ProblemSettings["visible"]>
          value={visible}
          onChange={setVisible}
          options={[
            { value: "all", label: "Everybody who can see the object" },
            { value: "some", label: "The team and chosen groups" },
          ]}
          groups={groups}
          onGroups={setGroups}
          known={saved.visible_groups}
          errors={fieldErrors}
        />
        <FormText
          label="Months to keep closed problems"
          type="number"
          min={1}
          value={keep}
          onChange={setKeep}
          hint="Empty keeps them for good."
          inputClassName="w-32"
          error={fieldErrors.keep_closed_months}
        />
        <div className="flex justify-end">
          <Button
            type="submit"
            size="sm"
            disabled={!dirty || save.isPending}
            writes="PATCH /api/problems/settings/"
          >
            {save.isPending ? "Saving…" : "Save"}
          </Button>
        </div>
      </FormSection>
    </form>
  )
}
