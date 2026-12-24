---
icon: lucide/messages-square
---

# Assistant

A chat in the top bar that answers questions about your network, such as "which devices in Aarhus are down?" or "what changed on this switch yesterday?" It sees only what you may see.

Press the chat button, or ⌘J or Ctrl+J. Below each answer you see what it looked up, so you can check it. Nobody else can read your conversations, not even an administrator.
{ #using-it }

## Turn it on {#turning-it-on}

1. An administrator of the installation chooses the model under [**Settings → Integrations → Assistant → Assistant model**](../reference/app-settings.md#integrations), and presses **Test connection**.
2. A tenant administrator turns on **Assistant chat** on the same page.

| Provider | What you need |
|---|---|
| **Anthropic** | An API key |
| **OpenAI-compatible** | An API key, and the address for a gateway such as Azure or OpenRouter |
| **Local model** | Ollama or LM Studio on your network, such as `http://127.0.0.1:11434` |

!!! warning "Your data goes to the provider"
    Your question, the conversation and what was looked up for it are sent to the provider you chose. With a local model, nothing leaves your network.

## What it can do {#what-it-can-and-cannot-do}

| | |
|---|---|
| Look things up | Everything you may see, up to a limit of rows. It says when there was more |
| Show the way | "Where do I change …?" gives a link to the setting |
| Change something | Only with **Agent access: allow writes** on, and only what you may change. The change log has your name and *Via: Assistant* |
| Write a [script](scripts.md) or a [blueprint](blueprints.md) | It saves it, or shows it to copy. You run or deploy it yourself |

If assistants may only [propose](change-sets/propose.md), its changes go in a change set for you to review. It never sees stored passwords: in what it looked up, they read `•••`.

A model can be wrong. Check what matters on the page itself.

## If it doesn't work {#troubleshooting}

| You see | Reason |
|---|---|
| No chat button | It is off for the tenant |
| No model is configured | Step 1 is missing |
| The provider refused the API key | The key is wrong or has expired |
| Could not reach … | The address is wrong, or the local model isn't running |
| … is not a public address | An internal address only works with the local model |
| … answered with a redirect | Use the address it leads to |
| Not connected | `danbyte-ws` isn't running, or your proxy doesn't pass on `/ws/` |

How it works inside: [Automation: how it works](../architecture/automation.md#assistant).
