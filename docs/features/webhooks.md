---
icon: lucide/webhook
---

# Webhooks

A webhook tells another system when something changes in Danbyte. It sends an HTTP request to an address of yours when an object is added, changed or deleted.

## Add one {#create-a-webhook}

1. Open **Integrations → Webhooks** and press **Add webhook**.
2. Pick the **Object types** and when to send: **Create**, **Update**, **Delete**, **Import finished**.
3. Fill in the **Payload URL**, and a **Secret** if the other side checks it.
4. Save, and use **Send test** in the list. It shows the answer.

| Field | Worth knowing |
|---|---|
| **Additional headers** | One `Name: value` on each line. Their values are never shown again |
| **Verify TLS** | Keep it on |
| **Enabled** | Turns it off without deleting it |

An internal address must be [allowed first](external-sync.md#turning-it-on). When you change the address to another host, you must type the headers again.

## What is sent {#what-gets-delivered}

JSON with the event, the object and its data, and these headers:

| Header | |
|---|---|
| `X-Danbyte-Event` | `created`, `updated`, `deleted` or `import_finished` |
| `X-Danbyte-Delivery` | An id of its own for each request |
| `X-Danbyte-Signature` | `sha512=<hex>`, if there is a secret |

It is sent in the background, after the change is saved. A receiver that is down never stops anybody's work.

!!! warning "A request that fails isn't sent again"
    If you can't miss any, compare with Danbyte now and then.

### Check the signature {#verify-the-payload-with-a-secret}

Make an HMAC-SHA512 of the body, exactly as received, with your secret. It must be the same as in the header:

```python
import hashlib, hmac
good = "sha512=" + hmac.new(SECRET.encode(), body, hashlib.sha512).hexdigest()
ok = hmac.compare_digest(good, headers["X-Danbyte-Signature"])
```

### After an import {#import-finished}

An import sends a request for each object, like any change. **Import finished** sends one more for the whole file. To hear only of imports, tick just that.

```json
{"event": "import_finished", "model": "device", "object_id": "<run id>",
 "webhook": "CMDB", "data": {"state": "done", "file": "hall-2.csv", "total": 5000,
 "created": 4950, "updated": 0, "failed": 50, "detail": "", "started_by": "maja"}}
```

`state` is `done`, `failed` or `cancelled`. In rare cases one arrives twice.

## Many at once {#bulk-changes}

Tick rows to enable, disable, edit, export or delete them. An export never has the secret or the headers.

You need *add*, *change* or *delete* on webhooks. How it works inside: [Automation: how it works](../architecture/automation.md#webhooks).
