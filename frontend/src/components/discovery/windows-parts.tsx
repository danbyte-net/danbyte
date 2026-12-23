import type {
  HostOsFact,
  WindowsHotfix,
  WindowsPart,
  WindowsPartName,
} from "@/lib/api"
import { docsUrl } from "@/lib/docs"
import { InfoTip } from "@/components/ui/info-tip"

// What a read of a Windows host has of its hotfixes, roles, architecture and
// programs, and what the account was not allowed to read. "None" is only said
// when Windows said so.

const DOCS = "features/discovery-windows/#what-a-standard-account-can-read"

const LABEL: Record<WindowsPartName, string> = {
  hotfixes: "Hotfixes",
  features: "Roles and features",
  architecture: "Architecture",
  programs: "Programs",
}

const plural = (n: number, one: string, many: string) =>
  `${n.toLocaleString()} ${n === 1 ? one : many}`

export const hotfixName = (h: WindowsHotfix) =>
  h.id || `${h.description} ${h.build ?? ""}`.trim()

export function WindowsParts({ os }: { os: HostOsFact }) {
  const parts = os.windows_parts
  return (
    <>
      <Hotfixes rows={os.hotfixes} part={parts.hotfixes} />
      {os.features.length > 0 ? (
        <span className="flex items-center gap-1">
          {plural(os.features.length, "role or feature", "roles and features")}
          <InfoTip>{os.features.join(", ")}</InfoTip>
        </span>
      ) : (
        parts.features && <NotRead name="features" part={parts.features} />
      )}
      {!os.architecture && parts.architecture && (
        <NotRead name="architecture" part={parts.architecture} />
      )}
      {parts.programs && <NotRead name="programs" part={parts.programs} />}
    </>
  )
}

function Hotfixes({
  rows,
  part,
}: {
  rows: WindowsHotfix[]
  part?: WindowsPart
}) {
  if (!rows.length) {
    if (part && part.state !== "read")
      return <NotRead name="hotfixes" part={part} />
    if (!part)
      return (
        <span className="flex items-center gap-1">
          Hotfixes: not known
          <InfoTip>
            Danbyte did not note yet whether it may read them. The next read of
            this host says it.
          </InfoTip>
        </span>
      )
  }
  const registry = part?.source === "registry"
  return (
    <span className="flex items-center gap-1">
      {rows.length ? plural(rows.length, "hotfix", "hotfixes") : "No hotfixes"}
      {registry && " from the registry"}
      {(rows.length > 0 || registry) && (
        <InfoTip>
          <div className="space-y-2">
            {rows.length > 0 && (
              <p className="font-mono">{rows.map(hotfixName).join(", ")}</p>
            )}
            {registry && (
              <p>
                WMI did not answer this account, so the list comes from the
                registry. A cumulative update has its build there and no KB
                number. <More />
              </p>
            )}
          </div>
        </InfoTip>
      )}
    </span>
  )
}

/** A part that was not read, and what to do about it. */
function NotRead({ name, part }: { name: WindowsPartName; part: WindowsPart }) {
  if (part.state === "read" || part.state === "not_applicable") return null
  const some = name === "programs"
  return (
    <span className="flex items-center gap-1 text-amber-700 dark:text-amber-400">
      {LABEL[name]}:{" "}
      {part.state === "refused"
        ? some
          ? "the account may not read all of them"
          : `the account may not read ${name === "architecture" ? "it" : "them"}`
        : "could not be read"}
      <InfoTip>
        {some
          ? "The account may not read some of the Uninstall keys in the registry, so programs can be missing."
          : part.state === "refused"
            ? "Over SSH and WinRM only administrators may ask WMI by default. An administrator can give this one account the right to."
            : "Windows gave an error. The next read tries again."}{" "}
        <More />
        {part.error && (
          <span className="mt-1 block font-mono">{part.error}</span>
        )}
      </InfoTip>
    </span>
  )
}

function More() {
  return (
    <a
      href={docsUrl(DOCS)}
      target="_blank"
      rel="noreferrer"
      className="text-foreground underline underline-offset-2"
    >
      What a standard account can read
    </a>
  )
}
