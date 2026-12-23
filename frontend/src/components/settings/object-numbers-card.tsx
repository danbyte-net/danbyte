import { FormCheckbox } from "@/components/forms"
import { LevelCard, useMirrored } from "@/components/settings/levels"

interface Numbers extends Record<string, unknown> {
  human_ids_enabled: boolean
}

/** The short numbers (#27) beside objects. */
export function ObjectNumbersCard() {
  const stores = useMirrored<Numbers>("override_human_ids", [
    "human_ids_enabled",
  ])
  return (
    <LevelCard<Numbers>
      title="Object numbers"
      description={
        <>
          A short number on every object, such as{" "}
          <span className="num">#27</span>. Each tenant counts from 1.
        </>
      }
      group="human_ids"
      stores={stores}
    >
      {(f) => (
        <FormCheckbox
          label="Show object numbers"
          checked={f.value.human_ids_enabled}
          onChange={(v) => f.set("human_ids_enabled", v)}
          hint="Off hides the numbers. They are not deleted."
        />
      )}
    </LevelCard>
  )
}
