---
icon: lucide/calendar-clock
---

# Lifecycle: how it works

How [Lifecycle](../features/lifecycle-overview.md), [end-of-life data](../features/end-of-life-data.md),
[coverage](../features/support-coverage.md) and the [SBOM](../features/sbom.md) are built, and why. For developers of
Danbyte.

## One date from several places {#the-effective-os-date}

Three things say how old a system is, and none overwrites another:

| Where | Who writes it |
|---|---|
| Dates on the device type or platform | Users, or a model pack |
| The mapping to an end-of-life product | The daily refresh, copied from the catalog |
| Contracts and `warranty_end` | Users |

For an operating system, `effective_release` and `effective_end` take the entered date first, else the one of the cycle,
field by field. A user may have bought longer support than the public date says. `effective_source` says which was used.

Statuses are worked out when they are read. *Support ending* then moves with the calendar, and nothing has to run at
midnight.

## The list {#list}

The rows come from a database view over devices, VMs, installs and the modules with a `replace_by` date, so they are never stale. The date, the window and the
status are worked out in SQL. The page reads one page at a time, and its counts come from their own call. Before, it
loaded all rows: 31 MB with 50,000 devices.

The windows are the same for all sources, so that a contract and a chassis can be compared. The *status* follows each
source's own limit.

## End-of-life sources {#more-sources}

A source is a class registered with `compliance.eol_sources.register_source()`. It fetches through `core.ssrf` and
returns products with cycles. A plugin can add one. The key `custom` belongs to the tenant's own products.

- The catalog is a copy of public data for the whole installation. Mappings are per tenant.
- A mapping is written only when a fact changes, so that the change log shows changes and not refreshes.
- Installs of one application on one cycle share a mapping. It goes when the last install does.

## When a product is clear {#clear-products}

`ClearProducts` in `compliance/eol.py` answers the one product a name stands for, or none. Discovery sets and proposes
only those, and the card *End of life* offers them as *Suggested*.

- An application: its name or slug is in the list of known programs (`discovery/known_software.py`), or is the same as
  the name, label or alias of a product.
- A platform: the name ends in a version, the rest is the same as a product, and the version is one of its cycles.
- Two products that fit, also the tenant's own one beside the one from the source, are not clear.

The ranking in `suggest_products` is loose: *OpenSSH server* also gives *Apache HTTP Server*. It is only for the list
that somebody picks from. The API marks the clear one, so that the browser doesn't decide it.

## Whose version counts {#where-the-running-version-comes-from}

`api/software_versions.py` decides who may write `software_version`:

1. A version typed or imported by a user is never overwritten.
2. Discovery beats the other automatic sources. It reads what the system itself says. The others read a banner, a
    configuration or what a guest agent claims.
3. Among the others the last reading wins, except:
    - the same version from another source changes nothing, so that two sources don't take turns;
    - a shorter version never replaces a longer one that begins with it. A configuration only says `17.9`.

So an upgrade from `17.9.4a` to `17.9.5` that shows only in a configuration isn't seen until SNMP reports it.

A **Version pattern** is tried on the first 512 characters of `sysDescr` and the first 200 lines of a configuration,
before the built-in readers. A Linux `sysDescr` gives nothing, because the kernel's version isn't that of the system.

## Which target counts {#targets}

`api/software_target.py`. A `PlatformTarget` names a device type, a role, a site, or more of them. Of the ones that fit,
the order is by device type, then role, then site. A version that doesn't run on a model is worse than one that isn't the
site's choice, so the hardware goes first. The order is strict: a target for the type alone goes before one for role and
site. There is one target per combination, so no two are equal.

- Lists, filters, counts and compliance use one subquery (`annotate`). The rows of a page look their target up in what one
  query read (`Targets`). `api/tests_platform_software.py` compares the two for every combination.
- A target is deleted with its site, role or type. With the field emptied, it would count for more devices.
- `PlatformTarget.version` is text, like `Platform.target_version`: a target can be set before the version is in the list.
- A type of checksum isn't stored. Its length says it.
- Versions and targets have the rights of their platform. A target for a site that the reader can't see is left out.

## SBOM {#the-document}

- A device is a `device`, a VM a `platform`. The operating system and each install are components inside it.
- What isn't known is left out, never guessed. The gaps are counted in `metadata.properties`.
- A template with a missing value writes nothing. Half an identifier would match the wrong thing in a scanner.
- Values are escaped where they land: percent-encoded in a package URL, with a backslash in a CPE.
- The name of a site you may not view isn't in the file or its name. It reads like an unknown id.
- With `vex=1` there is one entry for each CVE and analysis. An exception gives its own analysis, else it is
  `exploitable` in KEV and `in_triage` otherwise.
- Matches from packages and Windows builds are left out, since those aren't components of the file
  (`vulnerabilities/vex.py`).
