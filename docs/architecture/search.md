---
icon: lucide/search
---

# Search and MAC addresses: how it works

How [search](../features/search.md) and the list of [MAC addresses](../ipam/mac-addresses.md) are built, with the numbers and the reasons. For developers of Danbyte.

## The search index

`api/search_index.py` writes every object to one table, `SearchEntry`. `SPECS` has one entry for each type: where its page is, what is in its text, and its weight.

- The name and the text are stored a second time in folded form: lowercase, without accents, and with `aa` as `a`. `fold()` in Python and `danbyte_fold()` in SQL must do the same. Nothing is folded while searching.
- The text is cut at 4,000 characters, so that long comments can't fill the index.
- Values of custom fields are in it too. An id from NetBox or an asset number then finds its object.
- `key:value` reads `facets`, the names and slugs of what the object belongs to.

### How it is kept up to date

Saving and deleting update it. Renaming a role also changes the rows of its devices: at once up to 2,000 rows (`_CASCADE_INLINE`), and in a job above that. A nightly job rebuilds it to catch bulk edits. An upgrade and a restore do too.

`manage.py rebuild_search_index` does it by hand, and `--type device` limits it. It reads 1,000 rows at a time and rewrites them in place, so search works meanwhile.

## How results are ranked

`_RANK_SQL` in `api/search_views.py`:

| Match | Points |
|---|---:|
| The short number of the object | 5 |
| The whole name | 4 |
| The name starts with it | 3 |
| A word in the name starts with it | 2.5 |
| The name has it | 2 |
| The text has it | 1 |

The likeness of the name (0 to 1), half the likeness of the text, and a tenth of the weight of the type are added.

- 300 candidates are ranked before the permissions are checked.
- One or two characters have no trigram, so no index helps. Names are then ranked first, and the text is read only when it could still change the list (#300).
- A MAC address in any notation is matched as hex digits. The port it is located on comes first (#284).

Every result is checked against the user's permissions for its type. A hit is also refused when it was found only through a related object that the user can't view. Otherwise the search would tell the name of a hidden device.

## Programs, packages and Windows updates {#programs}

A read brings thousands of packages for each host, so they aren't in the index. `discovery/search.py` answers for them with
one hit for each name, and hosts are counted only for the hits on the page.

- The names come from `PackageName`, the different names of a tenant. With a million packages and 17,000 names a search took
  5 to 45 ms in all. Looking in the packages themselves took up to a second for `microsoft`.
- The list only says where to look. A name is a hit when a host that the user can view has it now. A name that is left over
  is never shown.
- A read that finds a new package on a host adds the names of that host. Removed packages, the clean-up after 30 days and deleted hosts don't change the list. Deleting a
  tenant deletes its names.
- `rebuild_search_index` compares the list with the packages: every night, after an upgrade and after a restore. It adds what
  is missing and removes names that no host has.
- They get the same points as objects, without the points for the type. At the same match an object comes first.
- There is no near match for them: `sw-office` would find Microsoft Office.
- With a token such as `site:` they are left out, except with `type:`.

## The list of MAC addresses {#mac-list}

A MAC address can be in four tables: interfaces, VM interfaces, IP addresses and MAC objects. The list reads `MacSummary`, one row for each address, so that pages, filters and sorting run in SQL (#527). Before, each visit gathered all of them in Python: 90 MB at 200,000 addresses.

- The summary has what the filters need: counts, vendor and where it was learned. The rows on the page are read live, within what the user can view.
- `api/summary_hooks.py` marks what a write changed. After an upgrade it is built in the background, and at once for a tenant with at most 5,000. See [Data model](data-model.md#stored-list-summaries).
- For a user with permissions for some sites, the counts and filters are worked out from what they can view. An address whose port is on a hidden switch counts as *Not learned*.

Where an address is connected is decided in `monitoring/mac_location.py`. A port that isn't an uplink always wins.

## Vendors

`api/oui.py` finds the longest prefix that matches. At the same length, a range of the tenant wins over the IEEE. All addresses of a page are looked up in one query.

A free address in your own range is only an offer. Two users can get the same one, and the second to save is refused.

## Removing many

Clearing and unpairing take the same few queries for any number. Deleting MAC objects writes the change log, webhooks and the index for each one, so 2,000 objects take several thousand short queries in one transaction. That is why a call has at most 2,000.

When an interface is deleted, its MAC object stays unassigned. If an unassigned one for that address exists already, the object is deleted, because only one unassigned object for each address is kept.
