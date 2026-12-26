---
icon: lucide/plug
---

# API: how it works

Behind the [REST API](../reference/api.md). The viewsets are in `api/viewsets.py` and beside each area, the paths in `api/api_urls.py`.

The schema is made by drf-spectacular from the viewsets and serializers, with its pages in the installation, so it needs no internet access. Endpoints that aren't viewsets need `@extend_schema`, or they are missing in it.

## Tokens

A token is tied to one tenant and ignores the tenant of the session. It never moves to another when that one is gone: a script would then write in the wrong place. A token can't make tokens, since one that leaked could otherwise live on.

The sign-in and password endpoints are plain JSON views with a session and CSRF. They aren't in the schema and refuse a token.

## Lists

- **Every order is total.** Rows that are equal are also sorted by id. Otherwise a row could come on two pages and another on none.
- **Ids first.** A page reads its ids with the filters and the sort, then those rows in full. So the last page of 400,000 costs about as much as the first.
- **The cursor** is a place and not a number. It has a hash of the filters, list, tenant and working site, so it can't be used with others. The rows are still those the account may see at that moment.
- **Counts of a filter** use all the *other* filters, so choosing one doesn't hide the rest of its choices. Those most used come first, then by name, so the order is always the same.
- **Unknown parameters** are refused, because `?device_id=…` once answered every address of a tenant. The list notes what it reads on that request. A parameter that only counts together with another one is therefore unknown without it. The names in the header are cut at 64 bytes, 20 names and 512 bytes in all.
- The app's own calls are checked against the lists by `api/tests_frontend_query_params.py`.

## Fields that describe themselves

`/api/editable-fields/` comes from the list that `bulk-update` enforces and from the models. `/api/list-fields/` comes from the serializer of the list. Neither is written by hand, so they can't be wrong. Both are limited to what the caller may change or see.

## Writes

`bulk-update` checks each value as a `PATCH` would, also rules between fields, and each row where that matters. It is one transaction. In the background, each part is one of its own.

**ETag.** It covers what can be edited: fields, tags, links and custom fields. Counts, *last seen* and `updated_at` don't change it, or a page that is open would be old after each check. Danbyte never answers 304, since objects have values that are worked out when they are read. A proxy may put `W/` in front. An upgrade that adds a field makes older tags stale.

## Errors

A person reads `detail`. It has the first line of what a remote server said, without paths. An error nobody expected is written to the log (`danbyte.errors`) and answers a sentence that points there. A body that isn't an object, a wrong number, or a NUL byte is a 400 and never a 500.
