---
icon: lucide/shield-alert
---

# Vulnerabilities: how it works

How [Known vulnerabilities](../features/vulnerabilities.md) is built, with the numbers and the reasons. For developers
of Danbyte. The modules are in `vulnerabilities/`.

| Module | What it does |
|---|---|
| `imports.py`, `sources.py`, `streaming.py`, `store.py` | Reads files and answers, one record at a time, and stores them |
| `fetch.py`, `browser_sync.py` | The server gets the data, or takes it from a browser |
| `cvss.py`, `versions.py`, `identifiers.py`, `known_products.py` | Scores, versions, names and suggestions |
| `evaluate.py`, `matching.py`, `msrc_products.py` | Compares it with the inventory |
| `priority.py`, `exceptions.py`, `notifications.py`, `maintenance.py`, `vex.py` | One subject each |
| `record_stats.py`, `host_stats.py` | Stored counts |
| `jobs.py`, `signals.py` | When matching runs |

## What is stored {#what-is-stored}

The records are public, so all tenants share them. Mappings, matches and exceptions are per tenant.

Only records that name a mapped product are kept, or a package or Windows release that Discovery found. One year of NVD
names tens of thousands of products.

There is one row for each CVE id. An OSV advisory over one CVE is filed under that CVE, so KEV and EPSS apply to it.
That goes for an alias and for what Debian, Ubuntu and Alpine say about a CVE (`DEBIAN-CVE-2023-38408`). An advisory
over several CVEs (a DSA or USN) keeps its own id, and matches only while one of its CVEs has no row. When several
sources describe a CVE, NVD's text and score win, then Microsoft's, then OSV's. Microsoft's fixed builds are kept beside
NVD's ranges, whichever came first.

Until 0.22 the distributions' records stood beside the CVE. The job *Vulnerability records by CVE* moves them, a
minute's work at a time, with matches, exceptions, *first seen* and what was notified. An old id still opens the CVE.
`danbyte-admin maintenance count-records` counts what is left and changes nothing.

### CVSS {#cvss}

- NVD's own score of the newest CVSS version is used, else the newest from the CVE's publisher.
- A 3.0 or 3.1 score is computed again from its vector. If it differs by more than 0.05 (`TOLERANCE`), it is dropped.
- The severity always comes from the score. The record's own label is ignored.
- Scores of 2.0 and 4.0 are kept as published and marked as not verified. OSV has only vectors, so those have no score
  there.

## Getting the data

A server that is offline must stay silent, so `upload` is the default, and each entry point reads the settings again
before it contacts anything. All requests go through `core.ssrf.SafeSession`: a public address, a pinned connection and
no redirects.

| Source | How it stays small |
|---|---|
| NVD | A product read less than 110 days ago asks only for changes since, with ten minutes overlap. NVD allows 120 days. The mark moves only when all pages arrived |
| OSV | A batch of 1,000 packages gives ids and dates. Only new or changed advisories are read |
| Microsoft | The months of the last twelve that were revised, never read, or read for fewer Windows releases than are known now. Old months are revised often |
| EPSS | Only CVEs without a score from yesterday or today, 100 in a call |
| KEV | One file, read whole |

- Whole products are asked for, never versions. So nobody outside learns what you run.
- NVD calls are 6.5 seconds apart without a key and 0.7 with one. EPSS 1, OSV 0.2 and Microsoft 2 seconds.
- A 403, 429 or 5xx is tried again after 30, 60 and 120 seconds, or `Retry-After` up to 5 minutes. Then the product is
  marked as failed and the run goes on.
- Progress is saved after each page. A run is resumed within 20 hours (`RESUME_WINDOW`).
- Searching CPE names shares NVD's limit. It is held to 2 calls in 30 seconds (20 with a key) and cached for a day, so
  that it can't starve a run.
- A distribution qualifier such as `distro=debian-12` is never sent. OSV answers nothing for it. The ecosystem and name
  are sent instead.

Danbyte's own advisories come with the [update check](upgrades.md#knowing-about-releases), whatever the source is
(`own_advisories.py`). They are stored as OSV records of `pkg:github/danbyte-net/danbyte`, and only when that package is
mapped. OSV itself has no answer for it.

Answers have a size limit: an NVD page 256 MB, an OSV batch 32 MB, KEV 64 MB, EPSS 4 MB and a Microsoft month 192 MB.
Files are read as a stream, so that a large feed doesn't have to fit in memory. Uploads wait in
`MEDIA_ROOT/vuln-imports/`, which isn't served, and are deleted after the run.

## Browser mode {#what-the-server-checks}

The browser posts each answer as it came. The server trusts the administrator to post it, as with a file, but none of
its content:

| Check | Limit |
|---|---|
| Who | An administrator of all tenants, with a session and CSRF token. An API token can't. Only the one who started the run |
| Size of a post | 8 MB for NVD and OSV, 1 MB for EPSS. Else 413 |
| NVD pages | 500 records, taken in order. A page twice writes nothing |
| Product | A record is kept only when it names the product the page was asked for |
| OSV | Only advisories the server asked for, at most 25 in a post |
| EPSS | Scores from 0 to 1, at most 30 days old, only for the CVEs of the batch |
| Per run | 200,000 NVD records and 100,000 EPSS rows |
| Per administrator | 20 posts in 10 seconds |

CISA and Microsoft send no CORS header, so a browser can't read them. The NVD key is typed on the page and never sent to
Danbyte. The key stored for the server is never sent to the browser.

Whether NVD accepts its key from a browser on another site could not be tested. If it refuses, the page pauses and says
so.

The calls are `POST /api/vulnerabilities/sync/` and, for a run, `nvd/`, `epss-plan/`, `epss/`, `osv-ids/`, `osv/` and
`finish/`.

## Messages {#messages}

Each match is told once (`notified_at`), so a run that is repeated sends nothing again. One that joins KEV later is told again, but
only when the KEV date is at most 30 days before that first message. An older date is a record that got its KEV data late, and no news.

## Matching {#how-matching-works}

`matching.recompute(tenant)` builds all matches in memory and compares them with the open rows. New ones are inserted,
gone ones resolved, and only changed ones written. A run that finds nothing new writes no row. The number of queries
doesn't grow with the inventory. A lock per tenant keeps two runs apart.

There are four ways to a match (`via`): platform, application, package and OS build.

NVD :   Each configuration is tested by itself, with its AND, OR and `negate`. Hardware in it holds when the device
type's mapping names it. Without such a mapping, and for all VMs, it is skipped and the match is *partial*. A bound that
the scheme can't read makes the configuration unusable. Rejected CVEs never match.

OSV :   The advisory lists the version (*exact*), or one of its `ECOSYSTEM` or `SEMVER` ranges covers it (*range*).
`GIT` ranges aren't used.

Linux packages :   OSV has an entry for each release, each with its own fixed version. The release comes from the
install's package URL, the platform's, the platform's name, or the host's version, in that order. When it isn't known, a
CVE matches only if all releases agree. Red Hat and its relatives are compared by major release.

Windows :   Microsoft names products, not builds. `msrc_products.py` places a host from its build, edition, installation
type and architecture. Builds are compared only in the same line. Updates are cumulative, so the lowest fixed build
counts, and hotpatches need nothing special.

A version that comes only from a banner gives the confidence `banner`. It is kept out of every count, because a
distribution corrects a fault without changing the number the program shows. When the banner has the package version,
the distribution's advisories decide for every CVE they name. `OpenSSH_for_Windows` is Microsoft's own build and is
always `banner`.

When a package on the host is linked to an application, the package decides (`_drop_covered`). A Debian
`3.0.11-1~deb12u2` has the fix, though the maker's range says that everything before 3.0.15 is affected.

### When it runs {#when-matching-runs}

| Event | What is matched again |
|---|---|
| New data | All tenants with a mapping for it, once per 60 seconds |
| A mapping, or the feature turned on | The tenant |
| A version, platform, device type or install changes | That host |
| Discovery read new packages or a new build | That host |
| An exception or the policy changes | Only the marks or priorities |

Changed hosts are written down (`ChangedHost`) and share a run. One starts at the first change, and the next takes what
came in the 30 seconds after. An import of 1,000 devices is then a few runs. A host stays on the list until its matches
are written, and a sweep every minute asks again. A failed run forgets nobody.

## Fast lists {#counts-on-a-large-tenant}

Counting open matches on each page took seconds with millions of rows. Three small tables stand in for it: counts for
each CVE, groups for the filters, and one summary for each host. They are built again from the matches, never adjusted,
so they can't drift. Only the rows that differ are written.

Only a reader who may see everything gets these numbers. A role with some sites counts the matches it may see. Both give
the same answer for the same rights.

Each match has its rank and score stored, so that the first page comes from an index.

A site changed directly in the database shows only after the next full run.

## Suggestions

`known_products.py` has about 60 well-known products. Each name was checked against NVD's dictionary. Only a suggestion
with high confidence is ticked. A bare word such as *IOS*, without its maker, is medium.

## Tests

`vulnerabilities/tests_*.py`, with trimmed answers in `testdata/`. Microsoft publishes no licence for its data, so the
files there have only facts: ids, builds, KB numbers and scores.
