import { Link } from "@tanstack/react-router"

import type { HostOsFact, WindowsPart, WindowsPartName } from "@/lib/api"
import { docsUrl } from "@/lib/docs"
import { useListSearch } from "@/lib/url-filters"
import { InfoTip } from "@/components/ui/info-tip"

// What a read of a Windows host has of its updates, roles, architecture and
// programs, and what the account was not allowed to read. "None" is only said
// when Windows said so.

const DOCS = "features/discovery-windows/#what-a-standard-account-can-read"

const LABEL: Record<WindowsPartName, string> = {
  hotfixes: "Updates",
  features: "Roles and features",
  architecture: "Architecture",
  programs: "Programs",
  framework: ".NET Framework",
  dotnet: ".NET",
  antivirus: "Antivirus programs",
  defender: "Microsoft Defender",
}

const plural = (n: number, one: string, many: string) =>
  `${n.toLocaleString()} ${n === 1 ? one : many}`

export function WindowsParts({ os }: { os: HostOsFact }) {
  const parts = os.windows_parts
  return (
    <>
      <Updates os={os} />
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
      {(["programs", "framework", "dotnet"] as const).map((name) => {
        const part = parts[name]
        return part && <NotRead key={name} name={name} part={part} />
      })}
    </>
  )
}

/** How many updates it has, as the way to their tab. */
function Updates({ os }: { os: HostOsFact }) {
  const search = useListSearch()
  const known = os.updates
  if (!known) return null
  const text = known.read_at
    ? plural(known.count, "update", "updates")
    : known.state === "refused"
      ? "Updates: the account may not read them"
      : known.state === "failed"
        ? "Updates: could not be read"
        : "Updates: not known"
  return (
    <Link
      to="."
      search={{ ...search, tab: "updates" } as never}
      className={
        known.read_at
          ? "text-foreground underline underline-offset-2"
          : "text-amber-700 hover:underline dark:text-amber-400"
      }
    >
      {text}
    </Link>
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
          : `the account may not read ${name === "hotfixes" || name === "features" ? "them" : "it"}`
        : "could not be read"}
      <InfoTip>
        {some
          ? "The account may not read some of the Uninstall keys in the registry, so programs can be missing."
          : part.state === "refused" &&
              (name === "framework" || name === "dotnet")
            ? "The account may not read its registry key or folder."
            : part.state === "refused"
              ? "Over SSH and WinRM only administrators may ask WMI by default. An administrator can give this one account the right to."
              : "Windows gave an error. The next read tries again."}{" "}
        <MayReadLink />
        {part.error && (
          <span className="mt-1 block font-mono">{part.error}</span>
        )}
      </InfoTip>
    </span>
  )
}

/** The page of the docs on it. */
export function MayReadLink() {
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
