---
icon: lucide/message-square-plus
---

# Propose only {#propose-only}

An API token, a [script](../scripts.md) or an [assistant](../assistant.md) can be set so that it only proposes changes. They go into a
[change set](../change-sets.md), and a user reviews and merges it.

| Mode | A change is |
|---|---|
| **Write live** | Saved at once |
| **Propose only** | Added to a change set |
| **Read only** | Refused |

1. Pick the mode when you make the token, or under **API access** on the script.
2. To limit all of them in the tenant, open **Settings → Changes → Changes by tokens, scripts and assistants**. This counts more than the mode of a single one.

The change set is made with the first change, and named after what proposed it:

| From | One set for |
|---|---|
| A token | All its changes, until someone submits, merges or closes the set |
| A script | One run |
| The assistant | One conversation, or the set you work in |

- The owner of the token gets a message when a new set begins, and can't approve it.
- What a set [can't hold](../change-sets.md#types) is refused, such as imports and editing many at once.
- A trusted script can't be set to propose only, because it reaches the database directly.

For scripts, the answers of the API are on [Change sets API](../../reference/api/change-sets.md#propose).
