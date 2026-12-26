import type { SlaAgreement } from "@/lib/api"
import { useDateFormat } from "@/lib/datetime"
import { docsUrl } from "@/lib/docs"
import { fmtSla } from "./sla-figure"

/** That a host which is down for long begins to count as down here, with the
 * figure before and after, so that nobody is surprised by it. */
export function SlaStaleChange({
  change: c,
}: {
  change: NonNullable<SlaAgreement["stale_change"]>
}) {
  const { formatDate } = useDateFormat()
  const now = c.now === null ? null : fmtSla(c.now)
  const then = c.then === null ? null : fmtSla(c.then)
  return (
    <p className="text-sm">
      {c.done
        ? `Since ${formatDate(c.from)}, down for long counts as down.`
        : `From ${formatDate(c.from)}, down for long counts as down.`}{" "}
      {now !== null &&
        (now === then
          ? "The figure stays the same."
          : c.done
            ? `Before: ${now}. After: ${then}.`
            : `This period: ${now}. With the new rule: ${then}.`)}{" "}
      <a
        href={docsUrl("features/sla/rules/#counting-rules")}
        target="_blank"
        rel="noreferrer"
        className="link"
      >
        Why
      </a>
    </p>
  )
}
