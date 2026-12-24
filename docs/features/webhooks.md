---
icon: lucide/webhook
---

# Webhooks

Webhooks let Danbyte notify an external system whenever your data changes. When an
object you care about is created, updated, or deleted, Danbyte sends an HTTP
request carrying the details to a URL you choose - so you can trigger automation,
sync to another tool, or feed an event pipeline.

Webhooks live under **Integrations → Webhooks** in the sidebar.

## Create a webhook

1. Go to **Integrations → Webhooks** and click **Add webhook**.
2. Fill in the form:

   | Field | What it does |
   |---|---|
   | **Name** | A label for the webhook. |
   | **Enabled** | Turn delivery on or off without deleting the webhook. |
   | **Object types** | Which object types fire this webhook. Choose specific types or **All object types**. |
   | **Triggers** | Which events fire it - **Create**, **Update**, **Delete**, **Import finished** (any combination). |
   | **Method** | The HTTP method to send: `POST`, `PUT`, or `PATCH`. |
   | **Payload URL** | The endpoint Danbyte sends the request to. |
   | **Content type** | The content type of the request body. |
   | **Secret** | Optional signing key (see below). Write-only - once saved, the value is never shown again. |
   | **Additional headers** | Extra headers, one `Name: value` per line. They usually carry an API key, so the API never returns them: a saved webhook shows which header names are set, a blank box keeps them, and **Remove stored headers** clears them. |
   | **Verify TLS** | Whether to verify the server's TLS certificate. |

3. Save.

## What gets delivered

When a matching change happens, Danbyte sends the request with a JSON body that
identifies the event and the object that changed, including the object's data.
Every delivery also carries:

| Header | Meaning |
|---|---|
| `X-Danbyte-Event` | The event that fired (`created`, `updated`, `deleted` or `import_finished`). |
| `X-Danbyte-Delivery` | A unique ID for this individual delivery. |
| `X-Danbyte-Signature` | The signature, when a secret is set (see below). |

!!! note "Deliveries are best-effort and off the request path"
    Webhooks are sent in the background, so saving an object is never slowed down
    or blocked by a webhook. If the destination is unreachable, the delivery
    simply fails and is logged - it can never break the change that triggered it.

At most a third of the background workers send one tenant's webhooks at a time;
after a large import the rest [wait their turn](jobs.md#one-tenants-follow-ups).

A delivery is queued only once the change is committed. A change that is rolled
back, such as a failed request or a failed import row, sends nothing.

### Import finished

An import sends a message for every object it creates or changes, like any other
change. **Import finished** adds one for the whole file, whatever its size -
also for types that send none per object, such as interfaces. To hear only
about imports, tick it and none of the others.

```json
{"event": "import_finished", "model": "device", "object_id": "<run id>",
 "webhook": "CMDB", "data": {"state": "done", "file": "hall-2.csv", "total": 5000,
 "created": 4950, "updated": 0, "failed": 50, "detail": "", "started_by": "maja"}}
```

`state` is `done`, `failed` (it stopped, and `detail` says why) or `cancelled`.
`object_id` is the [background run](../reference/api/import-export.md#from-a-script)'s id, empty
for a small file that was imported directly. A check sends nothing, and an import
that stops and is continued sends one message each time it ends.

The messages of a background run are kept with its rows until they are queued,
so none is lost when a worker dies. One may then arrive twice.

## Verify the payload with a secret

If you set a **secret**, Danbyte signs each request body and sends the signature
in the `X-Danbyte-Signature` header in the form `sha512=<hex>`. The receiving
service can recompute an HMAC-SHA512 of the raw body using the same secret and
compare - if they match, the request genuinely came from your Danbyte instance
and wasn't tampered with.

!!! tip "Keep the secret safe"
    The secret is write-only: the list and form show only whether a secret is set,
    never its value. Store your copy securely on the receiving end.

Changing the URL to another host, or turning certificate checks off, asks for
the additional headers again: they often carry a token. Clearing them works too.

## Test a webhook

Each webhook in the list has a **Send test** action. It fires a sample delivery
right away and shows you the result - the response status code, or the error if it
failed - so you can confirm the URL, headers, and TLS settings are correct before
relying on it.

## Bulk changes

Tick rows in the webhook list - with the `change` or `delete` grant - to reveal
the bulk bar:

- **Enable** and **Disable** switch every selected webhook on or off.
- **Export** downloads the selected webhooks as CSV, Excel or JSON. The signing
  secret and the additional headers are write-only and never in the file.
- **Edit** sets **Enabled** and the **On create / On update / On delete /
  On import** triggers on every selected webhook. The URL, secret and headers stay per
  webhook.
- **Delete** first shows what would happen, then deletes the webhooks.

| Endpoint | Needs |
|---|---|
| `POST /api/webhooks/bulk-update/` | `webhook.change`; `{ids, fields}` with `enabled`, `on_create`, `on_update`, `on_delete`, `on_import` |
| `GET /api/webhooks/bulk-edit-fields/` | `webhook.change` |
| `POST /api/webhooks/bulk-delete/` | `webhook.delete`; `{ids, dry_run}` |

## Permissions and audit

Webhooks are managed by users with the **Integrations** permission group, and
every create, edit, and delete is recorded in the [change log](change-log.md).
