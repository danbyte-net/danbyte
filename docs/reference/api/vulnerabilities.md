---
icon: lucide/shield-alert
---

# Vulnerabilities API

The endpoints behind [Known vulnerabilities](../../features/vulnerabilities.md). Every field with its type is in the
[OpenAPI reference](../api.md) on your own Danbyte. This page has the rules and limits that one can't say.

All answer 404 while vulnerability data is off, and follow the reader's sites and permissions. Vulnerabilities found
through an application, a package or a Windows build also need *view* on installed software.

## Lists {#lists}

| Call | What it does |
|---|---|
| `GET /api/vulnerabilities/` | One row for each CVE |
| `GET /api/vulnerabilities/matches/` | One row for each CVE on each host, the worst priority first |
| `GET /api/vulnerabilities/facets/`, `GET /api/vulnerabilities/matches/facets/` | The counts for each filter |
| `GET /api/vulnerabilities/<id>/` | One CVE with the first 1,000 affected. The id can be a CVE, an OSV id or an alias. 404 when the tenant has nothing to do with it |
| `GET /api/devices/<id>/vulnerabilities/` | One device. The same for `virtual-machines`, `platforms` and `applications` |
| `GET /api/vulnerabilities/summary/` | The counts for each priority, KEV and new this week |

Filters. Separate several values with a comma, or repeat the parameter:

| Parameter | Values |
|---|---|
| `status` | `open` (default), `resolved`, `all` |
| `excepted` | `false` (default) leaves out what has an exception, `true` gives only those, `all` both. One CVE's own page uses `all` |
| `priority` | `fix_first`, `high`, `medium`, `low` |
| `severity`, `kev`, `epss_min`, `cve`, `q` | |
| `confidence` | `exact`, `range`, `partial`, `banner`. Those by version only (`banner`) are left out of all lists and counts unless you ask for them here |
| `via` | `platform`, `application`, `package`, `os_build` |
| `device`, `virtual_machine`, `platform`, `application`, `mapping`, `site` | Ids |

- `ordering` takes a column, with `-` for the other way. An unknown one is a 400.
- The filters of the page are `f_<name>`, such as `f_first_seen=7d` or `f_epss=0.5..`.
- `version_only` counts those by version only, on lists, the summary and hosts.
- `first_seen_at` is when a row appeared. `last_seen_at` is when Danbyte last found it.

On `GET /api/devices/` and `GET /api/virtual-machines/`:

| Parameter | Lists the hosts |
|---|---|
| `vuln_priority` | With this worst priority. `none` for hosts with nothing open |
| `vuln_kev` | With one in KEV, or `false` without |
| `cve_severity` | With an open one of this severity |

With `view=table`, and on one device or VM, each row has `vulnerability_summary`: `open`, `worst_severity`, `max_cvss`,
`fix_first` and `kev`. It is `null` while the feature is off.

## Mappings {#mappings}

| Call | What it does |
|---|---|
| `/api/vulnerabilities/mappings/` | List, add, change, delete. One of `platform`, `device_type` or `application`, and an `identifier`. Without one, the object's own is used |
| `GET /api/vulnerabilities/mappings/suggestions/` | Suggestions, with where each comes from. `nvd=true` also asks NVD |
| `POST /api/vulnerabilities/mappings/bulk-create/` | Up to 500 rows. If one is wrong, none is created |
| `GET /api/vulnerabilities/coverage/` | For each mapping how many were compared, matched, or have a version that can't be read. `not_compared` says how many records couldn't be compared, and why |
| `GET /api/vulnerabilities/cpe/search/?q=` | Finds CPE names. 30 searches a minute for each user, then 429 |

## Exceptions {#exceptions}

`/api/vulnerability-exceptions/` lists, adds, changes and deletes. `bulk-delete/` deletes many, and `scopes/` says which
ones you may add.

- Send `vuln_id`, `status` (`not_applicable` or `risk_accepted`), `reason` and `owner_id`.
- The scope is one of `device_id`, `virtual_machine_id`, `platform_id` or `application_id`. Without any it is the whole
  tenant.
- `expires_on` is required for `risk_accepted`, from today to 365 days ahead.

| Field for the SBOM | Values |
|---|---|
| `analysis_state` | `not_affected` or `false_positive` for not applicable, `exploitable` for risk accepted |
| `analysis_justification` | Only with `not_affected`: `code_not_present`, `code_not_reachable`, `requires_configuration`, `requires_dependency`, `requires_environment`, `protected_by_compiler`, `protected_at_runtime`, `protected_at_perimeter`, `protected_by_mitigating_control` |
| `analysis_response` | A list of `can_not_fix`, `will_not_fix`, `update`, `rollback`, `workaround_available` |

## Settings and data {#import}

| Call | What it does |
|---|---|
| `GET /api/vulnerabilities/policy/`, `PATCH /api/vulnerabilities/policy/` | The tenant's limits for priorities and its messages. Changed by a tenant administrator |
| `GET /api/vulnerabilities/settings/`, `PATCH /api/vulnerabilities/settings/` | The source of the data. Works while the feature is off. Everybody signed in can read `enabled`, the rest is for administrators of all tenants |
| `POST /api/vulnerabilities/import/` | `file` and `kind`: `nvd`, `osv`, `msrc`, `kev` or `epss` |
| `POST /api/vulnerabilities/refresh/` | The server gets the data now. 409 when the source is another |
| `GET /api/vulnerabilities/sync/<run>/` | How a run is going, until `status` is `ok` or `failed` |

- An import and a refresh answer 202 with the run. A second one while it runs is a 409. A run that says nothing for two
  hours is given up.
- `nvd_api_key` is write-only. `nvd_api_key_clear: true` deletes it.

## What a webhook gets

`{"event": "vulnerabilities_matched"}` with `count`, `records`, `hosts`, `url` and the first 200 in `matches`. In each,
`kind` is `new`, or `kev` when CISA added it later.
