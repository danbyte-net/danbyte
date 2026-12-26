---
icon: lucide/file-cog
---

# Config contexts

A config context gives many devices and VMs the same values, such as DNS and NTP servers. You write them once and say for which sites, roles or platforms they are. [Config templates](config-templates.md) and [Ansible](iac-runner.md) then use them.

## Add one {#create-a-config-context}

1. Open **Customize → Config contexts** and press **Add config context**.
2. Type the values as JSON under **Data**:

    ```json
    { "ntp_servers": ["192.0.2.1", "192.0.2.2"], "domain": "example.com" }
    ```

3. Under **Assignment criteria**, pick regions, sites, device roles, platforms or tags.
4. Set the **Weight**. If two contexts have the same key, the higher one counts.
5. Save.

### Which devices it is for {#how-matching-works}

- With a site **and** a platform, a device must have both.
- With three sites, one of them is enough.
- What you leave empty doesn't matter.
- A region includes the regions below it.

Use a tag for the few devices that need something else, with a higher weight than the rest.

!!! warning "Deleting a tag can make a context wider"
    A context that has no tag left is for all devices that fit the rest.

## Which value counts {#how-the-merge-works}

All contexts that fit are put together, from the lowest weight to the highest. An object inside the JSON is merged key by key. A list is **replaced**, not added to.

| Context | `ntp_servers` |
|---|---|
| All devices, weight 10 | `["192.0.2.1"]` |
| Site Aarhus, weight 100 | `["198.51.100.1"]` |
| A device in Aarhus gets | `["198.51.100.1"]` |

For values of one device only, fill in **Local context data** on its form, under **Config context**. It always counts last.
{ #local-context-data }

The **Config** tab of a device or VM has the result, and which contexts it came from.
{ #see-it-on-a-device-or-vm }

You need *add*, *change* or *delete* on config contexts. The calls are on [Automation API](../reference/api/automation.md#config-contexts).
