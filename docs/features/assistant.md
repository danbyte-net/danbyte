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
| **OpenAI-compatible** | An API key, and the address for a gateway such as OpenRouter |
| **Azure OpenAI** | A model in your own Azure subscription. See [Azure OpenAI](#azure) |
| **Local model** | Ollama or LM Studio on your network, such as `http://127.0.0.1:11434` |

!!! warning "Your data goes to the provider"
    Your question, the conversation and what was looked up for it are sent to the provider you chose. With a local model, nothing leaves your network.

## Azure OpenAI {#azure}

You need an Azure OpenAI or Foundry resource, and a model in it that can call tools.

| Model | Works |
|---|---|
| gpt-4.1-mini | Yes. Microsoft stops it in April 2027 |
| gpt-5.4, gpt-5.5, gpt-5.6 | Yes |
| gpt-6-sol, gpt-6-luna, gpt-6.1-terra | Yes, but without reasoning |
| gpt-6-astra, gpt-6.1-sol, gpt-6.2-astra, gpt-6.2-sol, gpt-6.3-astra | No. Azure offers tools for these models only in another API |

This is what Microsoft wrote in December 2026. **Test connection** shows if your model works.

With a free Azure account you can use gpt-4.1-mini, but not the newer models. It is a small model, so check what it answers.

**Sign in with Entra ID** (recommended):

1. In Microsoft Entra ID, make an app registration, and a client secret for it. Copy the *value* of the secret now: Azure shows it only once.
2. Open the resource in the Azure portal. Under **Access control (IAM)**, give the application the role *Cognitive Services OpenAI User*. It can take 5 minutes before this works.
3. In Danbyte, choose **Azure OpenAI** and enter the **Server address**, such as `https://name.openai.azure.com`, and the **Deployment name**.
4. Enter the **Directory (tenant) ID**, the **Application (client) ID** and the **Client secret**.
5. Save, and press **Test connection**.

Use an application of its own, not the one of [Key Vault](../access/secret-store.md#azure-key-vault). The assistant needs no access to your secrets.

**Sign in with an API key:** set **Sign-in** to **API key**, and enter a key of the resource.

If you change an address or an ID later, enter the secret again.

**Private endpoint:** an internal address works if the name ends in `.openai.azure.com`, `.services.ai.azure.com` or `.cognitiveservices.azure.com`. Danbyte must get the internal address from your DNS.

## What it can do {#what-it-can-and-cannot-do}

| | |
|---|---|
| Look things up | Everything you may see, up to a limit of rows. It says when there was more. If it finds one object, that is shown as a card under the answer |
| Show the way | "Where do I change …?" gives a link to the setting |
| Change something | Only with **Agent access: allow writes** on, and only what you may change. For more than two changes at once it asks you first. The change log has your name and *Via: Assistant*. Tags are added and removed by name, and the other tags stay. If a tag doesn't exist, press **Create tag "…"** under the answer: that makes the tag and adds it |
| Delete something | It shows you the names and asks. Nothing goes until you pick **Delete** there: typing *yes* isn't enough |
| Make a [compliance rule](compliance.md) or a rule for [automatic tags](automatic-tags.md) | It shows the rule and how many hosts it is about, and asks before it saves. **Open in the form** goes on by hand |
| Write a [blueprint](blueprints.md) | It saves it, or shows it to copy. You deploy it yourself |
| Write a [script](scripts.md) | It shows it to copy. You save and run it yourself |

It can't change users, permissions, credentials, connections or [other things that only a person does](agent-access.md#by-hand). It says where you can.

If assistants may only [propose](change-sets/propose.md), its changes go in a change set for you to review. It never sees stored passwords: in what it looked up, they read `•••`.

## On a form {#on-a-form}

The forms of a compliance rule and of an automatic tag have a sparkles icon at the top right. Press it and say what you want, such as *Gi1/0/1 must be up and in VLAN 10*.

1. The assistant fills in the form and says what it assumed. What it changed gets a ring for a moment, and is listed under the field. Click a name there to go to it.
2. Read the form and the preview. **Undo** takes back the last answer.
3. Say what else you want, such as *also in VLAN 20*. It goes on from the form as it is, with what you typed yourself.
4. Save the form as always. The assistant never saves it.

**A tag you don't have yet:** press **Create tag "Old-os"** under the answer. The tag is made and put in the rule. **Create all** makes all of them. Without the right to add tags there is no button. If you have a tag with nearly the same name, such as *Old OS*, the assistant uses that one and says so.

It asks only if a wrong guess would hit other hosts, for example when a name fits several sites. Click one of the answers. **Stop** ends an answer, and the form stays as it was. Press Escape or the icon to close the field.

The icon is there when the assistant is on for the tenant and you may save the form. **Allow writes** isn't needed for it.

## Check what it says {#check}

A model can be wrong. Check what matters on the page itself.

## If it doesn't work {#troubleshooting}

| You see | Reason |
|---|---|
| No chat button | It is off for the tenant |
| No sparkles icon on a form | It is off, you may not save the form, or the assistant may not see these rules under [**Agent access**](agent-access.md) |
| No model is configured | Step 1 is missing |
| The sign-in at Entra ID failed | The message says what is wrong, such as an expired secret |
| The application has no access to this resource | The role is missing, or you gave it less than 5 minutes ago |
| There is no deployment named … | Enter the name of the deployment, not of the model |
| … didn't call a tool, or can't look anything up | Choose another model |
| Azure's content filter stopped this answer | Ask in another way, or change the filter in Azure |
| The provider refused the API key | The key is wrong or has expired |
| Could not reach … | The address is wrong, or the local model isn't running |
| … is not a public address | An internal address only works with the local model and a private endpoint of Azure |
| … answered with a redirect | Use the address it leads to |
| You have 4 answers running already | Wait until one is done. Other tabs and forms count too |
| Not connected | `danbyte-ws` isn't running, or your proxy doesn't pass on `/ws/` |

How it works inside: [Automation: how it works](../architecture/automation.md#assistant).
