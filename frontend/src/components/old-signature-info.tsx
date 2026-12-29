import { TimeCell } from "@/components/cells/time-ago"
import { docsUrl } from "@/lib/docs"

/** What the old signature of a webhook runner's result is, for an (i). */
export function OldSignatureInfo({ lastUsed }: { lastUsed?: string | null }) {
  return (
    <div className="space-y-1.5">
      <p>
        For runners from before 0.23, which sign a result without the id of its
        run. Somebody who copies such a result could send it for another run of
        this target.
      </p>
      {lastUsed && (
        <p>
          Last used <TimeCell iso={lastUsed} />
        </p>
      )}
      <a
        href={docsUrl("features/automation-targets/#new-signature")}
        target="_blank"
        rel="noreferrer"
        className="link"
      >
        How to change a runner
      </a>
    </div>
  )
}
