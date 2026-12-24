---
icon: lucide/file-code
---

# Config templates

A config template makes the config of a device from its data in Danbyte. You see it on the device's **Config** tab, and your [runner](iac-runner.md) can fetch it. Danbyte never sends it to the device.

## Make one {#config-template-bindings}

1. Make an [export template](export-templates.md#create-a-template) with the object type *device*:

    ```jinja
    hostname {{ device.name }}
    {% for s in config_context.ntp_servers | default([]) %}
    ntp server {{ s }}
    {% endfor %}
    {% for i in interfaces %}
    interface {{ i.name }}
    {% for ip in ip_addresses if ip.assigned_interface_id == i.id %}
     ip address {{ ip | host }} {{ ip | netmask }}
    {% endfor %}
    {% endfor %}
    ```

2. Choose it as **Config template** on the platform, the device role or a single device.
3. Open a device and its **Config** tab.

If several have one, the device's counts first, then the role's, then the platform's. The variables are in [Variables in templates](../reference/template-variables.md#device), and whole routers in [Routing templates](routing-templates.md).

A VM can use a template too, and so can a cluster: add `?object=<id>` to the [call](../reference/api/automation.md#templates).
{ #rendering-one-vm }

### Warnings for typing errors {#cli-check}

For Cisco IOS and IOS-XE, the preview marks commands it doesn't know, such as `snmp-server comunity`. It compares with a short list and with the configs that you already have. It is only a warning. Turn it off or choose words to leave out under **CLI check**.

Only the lines at the left are checked, not those below an `interface`.

## Several files {#bundles-every-file-a-device-needs}

A router often needs more than one file. Put the templates in a **config bundle**:

1. Give each template a **Target path**, such as `/etc/frr/frr.conf`.
2. Open **Customize → Config bundles**, add a bundle, and pick the templates and the device roles.

The **Config** tab then has all the files, and **Download .tar** gets them at once.

### One file for each interface {#several-files-from-one-template}

End the **Target path** with `/`, such as `/etc/systemd/network/`. Each `{% file %}` block then makes a file there:

```jinja
{% for i in interfaces %}
{% file "%02d-%s.link" % (10 + loop.index0, i.name) %}
[Match]
OriginalName={{ i.name }}
{% endfile %}
{% endfor %}
```

A name can't have `/` in it and must be used once. Text outside the blocks is refused, because it mostly means that a block was forgotten. At most 256 files.

## See what changed since the last push {#what-was-last-pushed}

Your runner can tell Danbyte [what it sent](../reference/api/automation.md#pushed). The **Config** tab then says for each file *Matches last push*, *Changed since last push* or *Never pushed*, and **Diff vs last push** shows the lines.

This isn't the same as [drift](iac-runner.md), which compares with what the device really has.

## Passwords {#secrets-in-a-render}

A config never has a key in it, only its name. Your runner puts in the real one:

| In the config | What to put there |
|---|---|
| `<keychain:NAME>` | The key of the [keychain](routing/policies.md#keychains) with that name |
| `<fhrp-key:ID>` | The key of the FHRP group with that id |

It can read them from Danbyte with a [token that is allowed to](../access/prove-its-you.md#api-tokens), or have its own.

## Read a config {#the-file-viewer}

In the viewer, ++slash++ searches, and the **Outline** jumps to an interface. Drag the bar below to make it higher. **Full screen** uses the whole window.

You need *view* on export templates and on the device. How it works inside: [Automation: how it works](../architecture/automation.md#templates).
