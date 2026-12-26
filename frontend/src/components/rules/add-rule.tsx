import { useState } from "react"
import { Link } from "@tanstack/react-router"
import type { LinkProps } from "@tanstack/react-router"
import { useQuery } from "@tanstack/react-query"
import { ChevronRight, ListChecks, ShieldCheck, Tag } from "lucide-react"

import { api } from "@/lib/api"
import type { ReadyMade } from "@/lib/api"
import { useMe } from "@/lib/use-me"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"

const Strong = ({ children }: { children: React.ReactNode }) => (
  <strong className="font-medium text-foreground">{children}</strong>
)

/** Add rule: first what the rule is for, then its form. Leaves out what the person may
 * not add. */
export function AddRule({ onPack }: { onPack: () => void }) {
  const { canDo } = useMe()
  const [open, setOpen] = useState(false)
  const mayTag = canDo("tag", "change")
  const mayCheck = canDo("compliancerule", "add")
  if (!mayTag && !mayCheck) return null
  return (
    <>
      <Button size="sm" onClick={() => setOpen(true)}>
        Add rule
      </Button>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent
          size="xl"
          className="gap-0 p-0"
          aria-describedby={undefined}
        >
          <DialogHeader className="border-b border-border px-6 pt-6 pb-5">
            <DialogTitle>What should the rule do?</DialogTitle>
          </DialogHeader>
          <div className="divide-y divide-border">
            {mayTag && (
              <Choice
                icon={Tag}
                title="Find hosts and tag them"
                to="/tag-rules/new"
                lines={[
                  <>
                    You say what a host <Strong>has</Strong>.
                  </>,
                  "Hosts with SQL Server get the tag Database.",
                ]}
              />
            )}
            {mayCheck && (
              <Choice
                icon={ShieldCheck}
                title="Check that something is right"
                to="/compliance-rules/new"
                lines={[
                  <>
                    You say what <Strong>must</Strong> be true. What doesn't fit
                    is listed under Compliance.
                  </>,
                  "Every PC must have an antivirus. No PC may have TeamViewer.",
                ]}
              />
            )}
            {mayTag ? (
              <ReadyMadeChoice packs={mayCheck} />
            ) : (
              <Choice
                icon={ListChecks}
                title="Start from a ready-made one"
                onClick={() => {
                  setOpen(false)
                  onPack()
                }}
                lines={[
                  "The rule pack has checks on what is missing or wrong in your data.",
                  "It shows what each one would find before you add it.",
                ]}
              />
            )}
          </div>
        </DialogContent>
      </Dialog>
    </>
  )
}

function ReadyMadeChoice({ packs }: { packs: boolean }) {
  // The page it leads to asks the same.
  const q = useQuery({
    queryKey: ["tag-rules-ready-made"],
    queryFn: () => api<ReadyMade>("/api/tag-rules/ready-made/"),
    refetchOnWindowFocus: false,
  })
  const uses = q.data?.uses
  const fit = uses?.filter((u) => u.hosts).length
  return (
    <Choice
      icon={ListChecks}
      title="Start from a ready-made one"
      to="/tag-rules/ready-made"
      lines={[
        `${uses ? `${uses.length} rules` : "Rules"} on programs, updates and ports${packs ? ", and the rule pack" : ""}.`,
        fit === undefined
          ? q.isError
            ? "Each one shows the hosts it fits."
            : "Counting what fits your hosts…"
          : fit
            ? `${fit} of them ${fit === 1 ? "fits" : "fit"} something on your hosts now.`
            : "None of them fits something on your hosts now.",
      ]}
    />
  )
}

function Choice({
  icon: Icon,
  title,
  lines,
  to,
  onClick,
}: {
  icon: React.ComponentType<{ className?: string }>
  title: string
  lines: React.ReactNode[]
  to?: LinkProps["to"]
  onClick?: () => void
}) {
  const cls =
    "flex w-full items-center gap-3.5 px-6 py-3.5 text-left last:rounded-b-lg hover:bg-muted focus-visible:bg-muted focus-visible:outline-none"
  const body = (
    <>
      <Icon className="h-4 w-4 shrink-0 text-muted-foreground" />
      <span className="min-w-0 flex-1">
        <span className="block text-sm font-medium">{title}</span>
        {lines.map((l, i) => (
          <span
            key={i}
            className="mt-0.5 block text-[13px] text-muted-foreground"
          >
            {l}
          </span>
        ))}
      </span>
      <ChevronRight className="h-4 w-4 shrink-0 text-muted-foreground" />
    </>
  )
  return to ? (
    <Link to={to} className={cls}>
      {body}
    </Link>
  ) : (
    <button type="button" onClick={onClick} className={cls}>
      {body}
    </button>
  )
}
