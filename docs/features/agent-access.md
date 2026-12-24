---
icon: lucide/bot
---

# Agent access (MCP)

Danbyte can answer questions from an AI assistant: "which hosts in this
prefix are down, and where are they physically?", "what changed on this
device in the last 48 hours?", "which hardware goes end of support next
year?". The assistant reaches Danbyte directly, so the correlations that
make the data useful - health, location, lifecycle, history - stay
together instead of being copy-pasted apart.

It speaks the **Model Context Protocol**, which Claude Desktop, Claude
Code, Cursor and VS Code all support, and it runs entirely on your box.
No cloud service, no model shipped by us, nothing sent anywhere.

**It is off until you turn it on**, like the other integrations. For a chat
inside Danbyte instead of your own client, see
[Ask Danbyte](assistant.md).

## Turning it on

[**Settings → Integrations → Assistant**](../reference/app-settings.md#integrations) has two switches:

| Switch | What it does |
|---|---|
| **Agent access (MCP)** | Opens `/api/mcp/` for this tenant. Reading only. |
| **Agent access: allow writes** | Also lets an assistant create, edit and delete. |

With the first switch off, the endpoint answers "Integration not enabled"
and the **Agent access** page is hidden; opened by link, it says agent
access is off. Both are per tenant, and both
need a tenant admin.

With writes on, [**Settings → Changes → Changes by tokens, scripts and assistants →
Assistants**](../reference/app-settings.md#changes-write-mode) can keep them to **Propose only**: what an assistant changes goes into
a [change set](change-sets.md#propose-only) for a person to review and merge.

Turning the first one on adds **Integrations → Agent access**, where you
connect a client, set limits and read the call log.

## Connecting a client

Make an API token first, under [**Preferences → Sign-in & keys → API
tokens**](../reference/app-settings.md#prefs-api-tokens). A
**read-only** token is the right default: it cannot write even if writes
are on and the assistant is asked to. A **propose-only** token writes into a change
set, never live, also where assistants may write live.

The Agent access page prints the exact snippet for each client with this
deployment's own URL. In short:

=== "Claude Code"

    ```bash
    claude mcp add --transport http danbyte https://danbyte.example.com/api/mcp/ \
      --header "Authorization: Token <your-token>"
    ```

=== "Claude Desktop"

    Claude Desktop speaks stdio, so it reaches an HTTP server through the
    `mcp-remote` shim. In `claude_desktop_config.json`:

    ```json
    {
      "mcpServers": {
        "danbyte": {
          "command": "npx",
          "args": ["-y", "mcp-remote", "https://danbyte.example.com/api/mcp/",
                   "--header", "Authorization: Token <your-token>"]
        }
      }
    }
    ```

=== "Cursor"

    In `.cursor/mcp.json`:

    ```json
    {
      "mcpServers": {
        "danbyte": {
          "url": "https://danbyte.example.com/api/mcp/",
          "headers": { "Authorization": "Token <your-token>" }
        }
      }
    }
    ```

=== "VS Code"

    In `.vscode/mcp.json`, with the token prompted for rather than stored:

    ```json
    {
      "servers": {
        "danbyte": {
          "type": "http",
          "url": "https://danbyte.example.com/api/mcp/",
          "headers": { "Authorization": "Token ${input:danbyte_token}" }
        }
      },
      "inputs": [{ "id": "danbyte_token", "type": "promptString",
                   "description": "Danbyte API token", "password": true }]
    }
    ```

Keep the token out of anything you commit. Revoking it cuts the assistant
off at once.

## What an assistant can do

| Tool | Answers |
|---|---|
| `types` | What this token can read, with counts. Where an assistant starts. |
| `search` | The same ranked search as the palette, including narrowing tokens such as `type:device site:aarhus`. |
| `get` | One object in full, by id or exact name. |
| `list` | Rows of one type with the usual filters, paged. |
| `count` | How many of a type, optionally grouped by a field. |
| `explain` | A type's fields and what this token may do with it. |
| `where_is` | Site, location, rack and unit, cluster and host, primary address. |
| `monitoring_status` | Check state, last seen and open alerts. |
| `changes` | Change-log entries for one object: who, what, when. |
| `lifecycle` | Device types past or approaching end of sale or support. |
| `script_guide` | The script SDK and the fields a script row takes, so an assistant can write a [script](scripts.md) that runs against the same API. |
| `blueprint_guide` | The [blueprint](blueprints.md) schema read off the code (kinds, fields, parameter types, placeholders, limits), rules for a good blueprint and worked examples. Says whether it may save one. |
| `blueprint_check` | Checks blueprint YAML as the caller, like saving does, without saving: `ok`, each error with its entry and line, and what it makes. `site` holds includes to that site's scope. |
| `find_setting` | Where a setting is configured, read from the same catalog the settings sidebar, hub and search are built from - so the path it answers with exists. |

With writes on, five more: `create`, `update`, `delete`, `connect` and
`terminate`. A delete has to name the object it removes, so a mistaken
instruction cannot take the wrong row.

`connect` cables two ports by their device and port names, and `terminate`
lands a circuit's A or Z end at a site by name. Both exist because the
payloads behind them take ids and nested shapes that an assistant gets
wrong; naming the things a person would name removes the guesswork, and a
wrong port name is answered with the ports the device actually has. A
circuit end is named by its circuit and its side ("A" or "Z"), since it
has no port name of its own.

## What keeps it safe

- **It is the token's access, not a new one.** Every call goes through the
  same API, serializers, permissions and site scoping as the browser. A
  site-scoped account's assistant sees one site. An object the token
  cannot see reads as "not found", never "forbidden", so the endpoint
  never confirms that something exists.
- **Tokens only.** Session cookies are refused, so there is no way to ride
  a logged-in browser session.
- **Read-only means read-only.** A read-scope token is refused before any
  tool runs.
- **Propose only means propose only.** Each tool that writes puts it in a change
  set, or is refused. The answer never says created, updated or deleted: it names
  the change set and gives the assistant the sentence to pass on.
- **Secrets never leave.** Credentials are write-only in the API already;
  on top of that, anything the secret classifier recognises is stripped
  from every answer.
- **Answers are capped** at the row limit you set, and an assistant is
  always told when a result was cut short, so it does not conclude it saw
  everything.
- **Everything is logged.** Recent calls shows the tool, the object type,
  the account and token, the row count and any error, 25 at a time and
  newest first. That is how you answer "what has it actually read". The
  arguments are kept too, with anything that looks like a credential - a
  password, token, key or secret at any depth of a payload, and the
  fields the secret classifier marks for that type - stored as `•••`.
  Upgrading to 0.17.2 masks calls logged before it the same way.
- **Rate limited** to 120 calls a minute per token. Every message in a
  JSON-RPC batch counts, a batch carries at most 20 messages, and a
  request body is at most 256 KB.
- Writes land in the **change log** under the token's account, with the
  same before-and-after detail as any other change.

An honest note: an assistant with a broad token can read broadly, exactly
as the person could. The narrowing that matters is the token's own
permissions - give an assistant a purpose-made account rather than your
own.

## Limits

On the Agent access page:

- **Rows per answer** - the cap for every list and search. Default 50.
- **Object types** - restrict agents to a subset (say devices, IPs and
  prefixes). Empty means every type the token already allows. It holds
  for every tool, `search` included: hits of other types are dropped, its
  total counts only listed types, and a `type` outside the list is refused.

## Troubleshooting

| What you see | Why |
|---|---|
| The client cannot connect, "not enabled" | The first switch is off for this tenant. |
| "This Danbyte allows agents to read only" | Writes are off. |
| "This API token is read-only" | The token's scope is read; make a full-scope one, or leave it and read only. |
| Empty results everywhere | The token's account has no permissions for that type. |
| "More than 120 calls a minute" | The rate limit; every message in a batch counts. It clears within a minute. |
| "A batch may carry at most 20 messages" | One JSON-RPC batch held more; split it. |
| "Request body larger than 256 KB" | One request was too big; send less at a time. |
| `DEPTH_ZERO_SELF_SIGNED_CERT`, or the client says the certificate is not trusted | Your Danbyte serves a self-signed certificate and the client refuses it. See below. |

Calls and their errors are on the Agent access page, which is the first
place to look. A failure that never reaches Danbyte leaves nothing there -
if the log is empty, the client never connected.

### A self-signed certificate

Most MCP clients run on Node, which refuses a certificate it cannot chain
to a trusted root and reports `DEPTH_ZERO_SELF_SIGNED_CERT` before the
request leaves the machine. Danbyte is answering fine; the client never
asks. `curl -k https://your-danbyte/api/mcp/` returning **401** confirms
that: alive, listening, wanting a token.

Best fix: give Danbyte a certificate the client already trusts - one from
your internal CA, or Let's Encrypt if the host is reachable. Then nothing
needs configuring on the client at all.

Otherwise, trust that one certificate rather than turning verification
off. Export it:

```bash
openssl s_client -connect your-danbyte:443 -showcerts </dev/null 2>/dev/null \
  | openssl x509 > ~/danbyte-ca.pem
```

and point Node at it with `NODE_EXTRA_CA_CERTS=/path/to/danbyte-ca.pem` in
the environment your client starts in, then restart the client.

Do not reach for `NODE_TLS_REJECT_UNAUTHORIZED=0`. It disables
verification for every connection that process makes, not just the one to
Danbyte.

### Keep the token out of shared files

Most clients store the token in plain text in their own config, which is
readable by anything running as you. Two things make that survivable: give
the assistant a **read-only** token, and give it a narrow account rather
than your own. Then a leaked token reads a subset of your inventory
instead of changing it. Revoke it under [Preferences →
Sign-in & keys → API tokens](../reference/app-settings.md#prefs-api-tokens) the moment you suspect it.
