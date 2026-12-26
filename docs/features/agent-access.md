---
icon: lucide/bot
---

# Agent access

Lets an AI tool of your own, such as Claude Code, Cursor or VS Code, read Danbyte. It uses the Model Context Protocol (MCP) and an API token, and can do only what the token may. For a chat inside Danbyte, see [Assistant](assistant.md).

## Turn it on {#turning-it-on}

A tenant administrator does this under [**Settings → Integrations → Assistant**](../reference/app-settings.md#integrations):

| Switch | What it allows |
|---|---|
| **Agent access (MCP)** | Reading |
| **Agent access: allow writes** | Also adding, changing and deleting |

To have a person check every change, choose [**Propose only**](change-sets/propose.md) for assistants under [**Settings → Changes**](../reference/app-settings.md#changes-write-mode). The changes then wait in a change set.

## Connect a tool {#connecting-a-client}

1. Make a **read-only** token under [**Preferences → Sign-in & keys → API tokens**](../reference/app-settings.md#prefs-api-tokens). Best use an account of its own that sees only what the tool needs.
2. Open **Integrations → Agent access**. It has the lines for your tool with your own address. For example:

=== "Claude Code"

    ```bash
    claude mcp add --transport http danbyte https://danbyte.example.com/api/mcp/ \
      --header "Authorization: Token <your-token>"
    ```

=== "Claude Desktop"

    In `claude_desktop_config.json`. It needs the helper `mcp-remote`:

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

    In `.vscode/mcp.json`. It asks for the token:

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

!!! warning "The token is readable in the tool's settings"
    Most tools keep it as plain text. Don't put that file in git. If the token gets out, revoke it: the tool is cut off at once.

## What a person does {#by-hand}

With writes on, a tool can add and change devices, prefixes, tags, rules and the rest of your network. These it can only read, in a change set too:

- users, groups, permissions, sign-in providers and tenants
- scripts, automation targets, deployments, pipelines, model packs, outpost releases and backups
- credentials, SSH host keys, SNMP profiles, check templates, and connections to other systems
- certificate issuers and requests
- webhooks, notification channels, and who gets an SLA report

The answer says where in Danbyte to do it.

!!! note "New in 0.22"
    Before, a tool could write these when its token could. If yours did so on purpose, such as adding users, call the [API](../reference/api/access.md) itself with the token instead of MCP.

## Limits and log {#limits}

On **Integrations → Agent access**:

- **Rows per answer** is 50 unless you change it. The tool is told when there was more.
- **Object types** limits it to some types. Empty means all that the token may see.
- **Recent calls** has each call, with the token, the type and errors. Passwords read `•••`.

A token can make 120 calls a minute.

## If it doesn't work {#troubleshooting}

| You see | Reason |
|---|---|
| Not enabled | The first switch is off |
| This Danbyte allows agents to read only | The second switch is off |
| … can only be changed by a person | See [What a person does](#by-hand) |
| This API token is read-only | Make one that can write, if you want that |
| Nothing is found | The account may not see that type |
| More than 120 calls a minute | Wait a minute |
| Nothing under **Recent calls** | The tool never reached Danbyte. Check the address and the certificate |

### The certificate isn't trusted {#a-self-signed-certificate}

Most of these tools stop with `DEPTH_ZERO_SELF_SIGNED_CERT` when Danbyte signed its certificate itself. Best give Danbyte [one that is trusted](../monitoring/certificates/site.md). Or let the tool trust this one:

```bash
openssl s_client -connect danbyte.example.com:443 -showcerts </dev/null 2>/dev/null \
  | openssl x509 > ~/danbyte-ca.pem
export NODE_EXTRA_CA_CERTS=~/danbyte-ca.pem
```

Set the variable where the tool starts, and start it again.

!!! danger "Don't use `NODE_TLS_REJECT_UNAUTHORIZED=0`"
    It turns off the check for every connection of that program.

The tools it offers are on [Automation API](../reference/api/automation.md#agent-access). How it works inside: [Automation: how it works](../architecture/automation.md#assistant).
