---
icon: lucide/git-compare-arrows
---

# Config drift

Shows which devices have another config than they should. Danbyte knows how it should be. A tool of yours, such as Ansible, reads how it is and sends that to Danbyte.

| | Danbyte | Your runner |
|---|---|---|
| Knows | How it should be, from [config contexts](config-contexts.md) and [templates](config-templates.md) | The logins of the devices |
| Does | Compares, and shows the difference | Reads the config, and changes the device |

Somebody who breaks into Danbyte this way still can't change your devices.

## Set it up {#the-flow}

1. Put common values, such as NTP servers, in a [config context](config-contexts.md).
2. Write a [config template](config-templates.md) for the devices, and choose it on their platform or role.
3. Make an API token for the runner under [**Preferences → Sign-in & keys → API tokens**](../reference/app-settings.md#prefs-api-tokens).
4. Let the runner read each device and send its config, now and then. There is a [playbook for Ansible](../automation/runner-examples.md#ansible).
{ #where-do-i-click-orientation }

If somebody stored a config by hand on the device's **Config** tab, it is compared until the next report. See [Stored configs](../architecture/configs.md#stored).

## Read the result {#where-it-shows-up}

**Integrations → Config drift** lists all devices. The **Config** tab of a device has the difference:

```diff
--- intended
+++ actual
-ntp server 192.0.2.99
+ntp server 192.0.2.1
```

A line with `-` is missing on the device, one with `+` is too much.

- **To change the device:** let the runner push the config, for example with [**Deploy**](automation-targets.md).
- **To change how it should be:** change the config context. All devices that don't have the new value then show as drift, after the runner's next report.

## What a runner can read {#step-3-the-two-endpoints-a-runner-needs}

`GET /api/inventory/ansible/` gives Ansible its inventory: devices and VMs with address, interfaces, custom fields and config context. They are in groups you can use at once:

| Group | From |
|---|---|
| `role_leaf`, `site_AMS`, `region_…` | Role, site, region |
| `platform_ios`, `status_active`, `tag_…` | Platform, status, tags |
| `cf_<name>` | Devices with that yes/no custom field on |
| `cluster_…`, `all_devices`, `all_vms` | VMs, and everything |

The device's **Config** tab shows what a runner sees of it. The calls are on [Automation API](../reference/api/automation.md#inventory).
{ #groups-and-interfaces-network-automation }

## Let Danbyte start the check {#scheduled-drift-checks}

Instead of a timer on the runner, Danbyte can start [automation targets](automation-targets.md) on a schedule, for every device of the tenant.

1. Make sure the target's job only reads the devices and reports. A job that writes config would write it to every device, each time.
2. Edit the target and turn on **Use for scheduled drift checks**.
3. Turn on [**Settings → Monitoring → Checks → Config drift**](../reference/app-settings.md#monitoring-drift). The card lists the targets it starts.

The job is told that it is a check: it gets `"event": "drift"` and `"dry_run": true`. A webhook also gets the header
`X-Danbyte-Event: deploy.drift`.

!!! warning "AWX: set the template to Check"
    Danbyte asks AWX for the job type **Check**, but only a template with **Prompt on launch** for the job type accepts that. Otherwise the
    template's own type runs. The deploy run says which one it was.

    In check mode Ansible also skips the `uri` tasks that report to Danbyte. Give those `check_mode: false`.

A script that runs as "the person who runs it" fails here, since there is no person.

How it works inside: [Automation: how it works](../architecture/automation.md#config-drift).
