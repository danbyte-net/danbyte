---
icon: lucide/messages-square
---

# Ask Danbyte (in-app chat)

A chat panel in the top bar, next to the docs button, that answers
questions about your own network: "which devices are at Aarhus and are any
of them down?", "what changed on this switch yesterday?", "what goes end of
support next year?".

It reads through the same tools the [agent access](agent-access.md)
endpoint uses, as **you**, so it sees exactly what you see on the pages -
no more. Every lookup it makes is shown in the answer, so you can check it
rather than take it on trust.

**It is off until you turn it on**, and it needs a model connection.

## What leaves your network

This is the honest part, and the reason for the local option.

Unlike agent access, where your own editor talks to a model you chose,
**Danbyte itself calls the model here**. Your question, the conversation so
far, and whatever the tools read on your behalf are sent to the provider a
deployment admin configured. With Anthropic or an OpenAI-compatible
service, that means your inventory data goes to that company.

Choose the **local** provider - Ollama or LM Studio on your own network -
and nothing leaves the building. That option exists precisely so an
airgapped install can use the feature.

## Turning it on

Two steps, deliberately at different levels.

**1. Connect a model** (deployment admin, **Settings → Integrations → Assistant →
Assistant model**):

| Provider | For |
|---|---|
| **Anthropic** | Claude, through the Messages API. Needs an API key. |
| **OpenAI-compatible** | OpenAI, Azure OpenAI, Groq, OpenRouter and most gateways. Needs a key and, for a gateway, its endpoint. |
| **Local model** | Ollama or LM Studio on your own network. No key. Endpoint like `http://127.0.0.1:11434`. |

**Test connection** asks the model for one word, so a wrong key or a
stopped Ollama is obvious here rather than in the chat.

The key is stored encrypted and never returned by the API. Only a
deployment admin can set any of this: it decides where your data goes, so
a tenant admin must not be able to change it.

**2. Turn the chat on** (tenant admin, **Settings → Integrations → Assistant →
Assistant chat**). The top-bar button appears for everyone in that
tenant.

## Using it

Open it from the top bar or press ⌘J (Ctrl+J). Type a question, Enter to
send, Shift+Enter for a new line.

- **Lookups are shown.** Each answer lists what it read - `list · 12 rows` -
  and expanding one shows exactly what was asked. A password or key in it
  reads `•••`, on screen and in the stored conversation; the change itself uses
  the real value. A key you type into a question stays in your own text.
- **New conversation** starts a fresh thread. **Past conversations** lists
  the ones you have had.
- Conversations are **private to you**. Nobody else sees them, not other
  members and not an administrator. Delete one from the list, or all of
  them at once.

## Asking it for a script

Some questions want the same answer next month, not once. Ask for a
[script](scripts.md) - "write a script that lists devices with no serial
number", "check every month which circuits have no terminations" - and it
writes one against the same SDK you would use by hand, saves it and links
to it.

It **cannot run a script**. You open the script, read the code, fill in
its parameters and run it yourself; the run log and any files it wrote are
on the script's page. Saving a script needs writes on and the script
permission; without either, it shows you the code to paste in.

## Asking it for a blueprint

Ask for a [blueprint](blueprints.md) - "make a blueprint for a branch
office with a router and two switches", "a wiring closet I can deploy per
floor" - and it reads `blueprint_guide` first: the schema's kinds and
fields, parameter types, placeholders and limits, read off the code, with
short rules for a blueprint that is pleasant to deploy (labelled settings
with defaults, names from `{{ site.short_name }}`, `from` for prefixes,
addresses and VLAN IDs, `existing` for what the site has, `count`, `when`
and includes) and worked examples from these docs. It checks its YAML with
`blueprint_check`, the same check as saving, as you - another tenant's
blueprints, and ones you may not view, are not found as includes - and
fixes it until it is clean.

It then saves the blueprint and links to it, or, without writes or *add*
on blueprints, shows the YAML to paste at **Add blueprint**. It **never
deploys**: you review and deploy from the blueprint's page.

## What it can and cannot do

- It runs with **your** permissions. A site-scoped account's chat only sees
  that site.
- Results are **capped** at the row limit on the Agent access page, and it
  is told when a result was cut short.
- **A search that finds nothing is not taken as "none exist".** A query of
  several words matches as one phrase; when that finds nothing, the search
  tool tries each word on its own and hands back the rows that matched some
  of them, marked as partial with the words each one matched. A `list` or
  `count` emptied by a filter names the filter. The assistant is told to
  broaden a search before saying there are none, and never to say what else
  exists unless a lookup in that answer showed it.
- **"Where do I change X?"** is answered from the settings catalog rather
  than from memory, so the link it gives you is a page that exists.
- **Cabling and circuits** have their own tools: it cables two ports by
  name, and lands a circuit's A and Z ends at their sites, rather than
  assembling the payload by hand.
- It **cannot change anything** unless *Agent access: allow writes* is on.
  With writes off it says so plainly. With writes on, a change follows your
  own permissions and lands in the change log with **Via: Assistant** and
  your own name in the User column. It
  asks first when it would be guessing, and otherwise makes the change you
  asked for. It can't save `•••` as a password or key.
- Where assistants may only [propose](change-sets.md#propose-only), it puts its
  changes in a change set, one per conversation, and answers *I've put this in
  change set … for review* with the link. The card under the answer says
  **proposed** and links there too. While you work in a change set it adds to that
  one. Scripts and blueprints can't be proposed, so it shows you those to paste.
- Every lookup is recorded on **Integrations → Agent access → Recent
  calls**, with the client shown as `chat`.
- It stops after several rounds of looking things up, so a confused model
  cannot loop.

## Troubleshooting

| What you see | Why |
|---|---|
| No button in the top bar | The chat is off for this tenant. |
| "No model is configured" | Nobody has connected a model under **Settings → Integrations → Assistant → Assistant model**. |
| "The model provider refused the API key" | Wrong or expired key. |
| "Could not reach …" | The endpoint is wrong, or a local model server is not running. |
| "… is not a public address" | A public provider was pointed at an internal host. Use the local provider for a model on your own network. |
| "… answered with a redirect" | The base URL redirects somewhere else. Danbyte does not follow redirects to a public provider; set the base URL to the final address. |
| "Not connected" under the composer | The WebSocket did not open. Check that the `danbyte-ws` service is running and that your reverse proxy passes `/ws/`. |

The chat streams over the WebSocket service rather than the API, because a
long answer would outlast an ordinary HTTP request. A deployment that
proxies `/api/` but not `/ws/` gets the whole product except this panel.
