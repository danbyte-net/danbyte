---
icon: lucide/plug
---

# REST API

Everything that the pages of Danbyte do can also be done by a program, under `/api/`.

| To | See |
|---|---|
| Find an endpoint, its fields, and try it | `/api/docs/` on your own Danbyte |
| Read about the calls of one area | [API by area](#areas) |
| Sort and filter long lists | [Filter and sort lists](api/list-filters.md) |
| Use Python inside Danbyte | [Scripts](../features/scripts.md) |
| Get told about changes | [Webhooks](../features/webhooks.md) |

## Your first call {#authenticating}

1. Make a token under [**Preferences → Sign-in & keys → API tokens**](app-settings.md#prefs-api-tokens).
2. Send it with each call:

    ```bash
    export DANBYTE=https://danbyte.example.com TOKEN=<your token>
    curl -s -H "Authorization: Token $TOKEN" "$DANBYTE/api/devices/?page_size=5"
    ```

| Choose | The token can |
|---|---|
| **Read only** | Only read. Best for reports and inventories |
| **Propose only** | Change things in a [change set](../features/change-sets/propose.md), which somebody reviews |
| Neither | Change what you may change yourself |

- A token is for one tenant. If you lose access to that, it answers 401.
- You can have 25. A token can't make or delete tokens, nor change passwords.

`/api/schema/` has the OpenAPI schema, for making a client. All of it works without internet access. To write the schema to a file:

```bash
.venv/bin/python manage.py spectacular --file schema.yaml --validate
```

## Read a list {#pagination}

```json
{"count": 41600, "next": "https://…/api/interfaces/?page=2", "previous": null, "results": []}
```

A list answers 100 rows. Ask for up to 2,000 with `page_size`, and follow `next` until it is `null`:

```bash
url="$DANBYTE/api/interfaces/?cursor=&page_size=1000"
while [ "$url" != "null" ]; do
  page=$(curl -s -H "Authorization: Token $TOKEN" "$url")
  echo "$page" | jq -c '.results[]'
  url=$(echo "$page" | jq -r '.next')
done
```

Use `cursor=` as here when you need every row, for example to compare with another system. With `page=`, rows can be missed or come twice when somebody deletes or adds some meanwhile.
{ #cursor }

| | `page=2` | `cursor=` |
|---|---|---|
| Order | Your choice, with `ordering` | By id. Another one is a 400 |
| `count` | Always | With `count=true`, on that call |
| Other filters, tenant or site in between | Allowed | 400. Begin again |

- `limit` and `offset` don't work. Use `page_size`.
- More than 1,000 rows at a time: a user can load two such pages at once. The next is a 429, with the seconds to wait in `Retry-After`.
- Tags, statuses, IP roles and zones always answer 500 rows. Results of checks and learned MAC addresses have pages of their own, see the schema.

### Filter {#filtering-by-tag}

The filters of each list are in the schema, such as `?site=<id>&status=<id>`. Devices, addresses and prefixes take `tag=<slug>`. Repeat it to ask for objects that have all of them.

A parameter that a list doesn't know is a 400, with the name you probably meant:
{ #unknown-query-parameters }

```json
{"detail": "Unknown query parameter: device_id (did you mean device?). …",
 "unknown": ["device_id"], "hint": {"device_id": "device"}, "allowed": ["device", "…"]}
```

With `strict=0` it is ignored, and named in the header `X-Danbyte-Unknown-Params`. An administrator can make that [the default](settings.md#drf).

## Write {#write}

```bash
curl -X PATCH -H "Authorization: Token $TOKEN" -H "Content-Type: application/json" \
     -d '{"serial_number": "FCW2140L0AB"}' "$DANBYTE/api/devices/<id>/"
```

- Refer to other objects with `<name>_id`, such as `site_id`. Lists end in `_ids`.
- A field that the type doesn't have is **ignored without a word**, so check the answer. For IPsec profiles it is named in `X-Danbyte-Unknown-Fields`, or refused with `?strict=1`.
- In catalogs such as platforms and roles, a name can be used once, whatever the case. Without a `slug` it is made from the name.

### Don't overwrite somebody else's change {#edit-versions}

An object comes with its version in the header `ETag`. Send it back as `If-Match`:

```bash
curl -X PATCH -H "Authorization: Token $TOKEN" -H 'If-Match: "kJ3x.f0Qp…"' \
     -H "Content-Type: application/json" -d '{"serial_number": "FCW2140L0AB"}' "$DANBYTE/api/devices/<id>/"
```

If somebody has changed the object since, nothing is written and you get a 412 with:

| Key | |
|---|---|
| `current`, `version` | The object now, and its version |
| `fields` | What differs: `field`, `label`, `changed` (`theirs`, `yours`, `both`), and `yours`, `theirs`, `merged` when both changed it |
| `changed_by`, `changed_at` | Who and when |

Then send only the fields you want to change, with the new version. Without `If-Match` a write always goes through. The [Script SDK](scripts-sdk.md#versions) does this for you.

## Change many at once {#bulk-calls}

| Call | Body |
|---|---|
| `POST /api/<list>/bulk-update/` | `{"ids": […], "fields": {…}}` |
| `POST /api/<list>/bulk-delete/` | `{"ids": […], "dry_run": true}` shows what would go |

- One wrong value refuses the call, and nothing is written. The error names the row.
- Ids that you may not see are left out. A wrong id is a 400.
- A delete answers `skipped`, with the reason for each that was kept, and `impact`: what else goes.
- With `versions`, `{"<id>": "<etag>"}`, rows that changed since are left alone.
- `custom_fields` changes only the keys you send. `null` empties one.

At most 1,000 ids in a call. For up to 100,000, add `"background": true`. The answer is 202 with `run`, and [`GET /api/background-runs/<id>/`](api/import-export.md#from-a-script) says how far it is. Parts that were done stay done, also when a later one is refused.

`GET /api/<list>/bulk-edit-fields/` says which fields can be changed, where a list has it.

## Errors {#error-text}

| Status | It means |
|---|---|
| 400 | Something in your call is wrong. The keys are the fields, or `detail` |
| 401 | The token is wrong or has expired, or its tenant is gone |
| 403 | You may not do this. `code` says more, for example `proof_required` |
| 404 | It doesn't exist, or you may not see it |
| 409 | It clashes with something, such as somebody saving it right now. Try again |
| 412 | [Somebody else changed it](#edit-versions) |
| 429 | Too many. Wait for the seconds in `Retry-After` |
| 503 | An upgrade or a restore is running |

Errors in a list inside a call have the position, from 0: `{"steps": {"1": {"timeout_minutes": ["…"]}}}`.
{ #malformed-input }

## Lists of choices {#asking-the-api-what-it-accepts}

| Call | Answers |
|---|---|
| `GET /api/dcim/choices/` | Interface and cable types, speeds, airflow and more, with `value` and `label` |
| `GET /api/editable-fields/?model=interface` | The fields you can change, their kind, and where to find the choices |
| `GET /api/list-fields/?path=/api/devices/` | The fields that a list has |

## By area {#areas}

[Applications](api/applications.md) · [Automation](api/automation.md) · [Blueprints](api/blueprints.md) · [Cables and interfaces](api/cabling.md) · [Certificates](api/certificates.md) · [Change sets](api/change-sets.md) · [Compliance](api/compliance.md) · [Configurations](api/configs.md) · [Dashboard](api/dashboard.md) · [Device catalog](api/device-catalog.md) · [Device library](api/model-packs.md) · [Device profiles](api/device-profiles.md) · [Devices](api/devices.md) · [Discovery](api/discovery.md) · [Floor plans](api/floor-plans.md) · [Import and export](api/import-export.md) · [Integrations](api/integrations.md) · [Inventory](api/inventory.md) · [Jobs](api/jobs.md) · [Lifecycle](api/lifecycle.md) · [Lists](api/lists.md) · [Logins](api/logins.md) · [MAC addresses](api/macs.md) · [Maintenance](api/maintenance.md) · [Monitoring](api/monitoring.md) · [Planning](api/planning.md) · [Power and cooling](api/facilities.md) · [Prefixes](api/prefixes.md) · [PRTG](api/prtg.md) · [Racks](api/racks.md) · [Reports](api/reports.md) · [Routing](api/routing.md) · [Site map](api/site-map.md) · [Sites](api/sites.md) · [SLAs](api/sla.md) · [SNMP](api/snmp.md) · [Stacks and stations](api/stacks-and-stations.md) · [Tags and custom fields](api/tags-and-custom-fields.md) · [Topology](api/topology.md) · [Users and permissions](api/access.md) · [Virtual machines](api/virtual-machines.md) · [VPN](api/vpn.md) · [Vulnerabilities](api/vulnerabilities.md)

How it works inside: [API: how it works](../architecture/api.md).
