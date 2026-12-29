---
icon: lucide/blocks
---

# Automation API

The endpoints behind [automation](../../automation/index.md). Every field with its type is in the [OpenAPI reference](../api.md) on your own Danbyte. This page has the rules that one can't say.

## Inventory {#inventory}

`GET /api/inventory/ansible/` answers an Ansible inventory. Filter with `status`, `site`, `role`, `has_primary_ip=1` and `kind=device` or `kind=vm`. `GET /api/devices/<id>/inventory/` has one device.

Each host has `ansible_host`, `config_context` and `danbyte`, with its `id`, `kind`, `role`, `custom_fields`, `interfaces`, `application_groups` and `applications`. A VM also has its cluster, host, vCPUs, memory and disk. Names should be used once: if a device and a VM have the same, the device is taken.

## Config and drift {#drift}

| Call | What it does |
|---|---|
| `POST /api/devices/<id>/config-state/` | Sends the config a device has: `actual_config`, `source`, and `template` (an id), or `intended_config` if you make it yourself. Answers `status` (`in_sync`, `drift`, `unknown`), and `diff` if you may see the config (`view_config`) |
| `GET /api/config-states/?status=drift` | The devices with drift |
| `GET /api/config-snapshots/?device=<id>` | The history |
| `GET /api/devices/<id>/render/` | The config from its own template |
| `…/render/?template=<id>`, `?bundle=<slug>`, `?bundle=role` | From another one, or a bundle. `&archive=tar` gives the files |
| `GET /api/devices/render/?bundle=role&role_slug=leaf` | For many devices, at most 500. `hashes=1` leaves out the text. `skipped` says which don't have the bundle |
| `GET /api/virtual-machines/<id>/render/?template=<id>`, `GET /api/clusters/<id>/render/?template=<id>` | For a VM or a cluster |

A template that makes several files answers `files` with a path for each. It can't be used with `config-state`.

### Say what was pushed {#pushed}

`POST /api/devices/<id>/config-pushed/` needs *change* on the device:

```json
{"files": [{"path": "/etc/frr/frr.conf", "sha256": "…", "output": "…"}],
 "bundle": "leaf-files", "source": "ansible", "note": "change 4711"}
```

At most 50 files in a call. The text is kept up to 1 MB. Renders of that path then also have `pushed`, `drift` and `diff`.

## Templates {#templates}

| Call | What it does |
|---|---|
| `GET /api/export-templates/<id>/render/`, `…/preview/` | The file, or `{output}`. `?object=<id>` for one object |
| `POST /api/export-templates/validate/` | Checks `{template_code}`: `{ok, error: {message, line}}` |
| `POST /api/export-templates/<id>/lint/` | Checks the commands in `{output}` |
| `GET /api/export-templates/<id>/versions/`, `…/versions/<vid>/` | Older texts. `?against=<vid>` or `current` adds a `diff` |
| `POST /api/export-templates/<id>/versions/<vid>/restore/` | Saves one again |

The versions are also under `/api/label-templates/` and `/api/scripts/`. The checks take 120 calls a minute from each user.

## Config contexts {#config-contexts}

`/api/config-contexts/` takes the criteria as `region_ids`, `site_ids`, `device_role_ids`, `platform_ids` and `tag_ids`. A device's own data is `local_context_data`.

`GET /api/devices/<id>/config-context/`, also for VMs, has the result in `rendered` and where it came from in `sources`.

## Deploy {#deploy}

| Call | What it does |
|---|---|
| `POST /api/devices/<id>/deploy/` | `target_id` or `pipeline_id`, and `dry_run` |
| `POST /api/virtual-machines/<id>/provision/` | The same, for an intended VM |
| `POST /api/deploy-pipelines/<id>/deploy/` | `device_ids`, `dry_run` |
| `GET /api/deploy-runs/<id>/` | One run: `status`, and for AWX `job_id`, `job_url`, `asked_at`, `last_answer`, `next_ask_at` |
| `POST /api/deploy-runs/<id>/retry/` | Again, for a `failed` or `cancelled` one |
| `POST /api/deploy-runs/<id>/set-result/` | `{"status": "succeeded"}` or `"failed"`, only for an [`unknown`](../../features/automation-targets.md#unknown) one |
| `POST /api/deploy-runs/<id>/result/` | The runner [reports back](../../features/automation-targets.md#reporting-the-outcome-from-a-webhook-runner). Signed, without a token |
| `POST /api/deploy-pipeline-runs/<id>/cancel/`, `…/rerun/` | |
| `GET /api/deploy-pipelines/<id>/export/`, `POST /api/deploy-pipelines/import/` | A pipeline as JSON, with names in place of ids |

`status` is `queued`, `launched`, `running`, `unknown`, `succeeded`, `failed` or `cancelled`. `running`, `unknown` and `cancelled` are new in 0.24. `finished_at` of a job in AWX is empty until it has ended.

What a runner gets:

```json
{"tenant": "acme", "event": "manual", "object_type": "device",
 "device_ids": ["<id>"], "limit": "<id>", "run_id": "<id>", "dry_run": false}
```

- `event` is `manual`, `bulk`, `auto`, `drift` or `provision`. The target's extra vars are added.
- In a pipeline it also has `pipeline_run_id`, `pipeline`, `step` (from 1) and `steps`: the earlier ones with `status` and the `url` of their files.
- **Result:** `status` is `running`, `succeeded` or `failed`. `detail` is up to 2,000 characters. `log` is a list of lines, at most 256 KB for a run.
- **Signature:** `X-Danbyte-Signature: sha512=<hex>`, the HMAC-SHA512 of `<run id>.` and the raw body, with the target's secret. The run id is as in the address, in lower case. Posts with `running` are signed the same way.
- `accept_old_signature` on a target also allows the HMAC of the body alone, for a [runner from before 0.23](../../features/automation-targets.md#new-signature). It can't be turned on when you create a target. A body with the `run_id` of another run is refused. `old_signature_at` is when it was last used.
- A post with `running` that is sent twice adds its lines twice.
- A wrong signature, or a target without a secret, is a 403. A run that is already done is a 409, so an answer that is sent twice changes nothing.

A provision also has `virtual_machines` and `represents_device_ids`:

```json
{"id": "<vm id>", "name": "edge-r1", "intended": true, "vmid": 120,
 "cluster": "pve-a", "node": "pve1", "cpu_type": "host", "sockets": null,
 "vcpus": 2, "memory_mb": 2048, "disk_gb": 16,
 "image": "local:import/debian-13.qcow2", "storage": "ceph-vm",
 "hypervisor_options": {"onboot": 1},
 "represents_device": {"id": "<device id>", "name": "edge-r1"},
 "interfaces": [{"name": "eth0", "index": 0, "model": "virtio", "bridge": "vmbr0",
                 "firewall": null, "mac_address": "", "mtu": 9000, "vlan": null,
                 "enabled": true, "kind": ""}],
 "disks": [{"key": "scsi0", "name": "", "size_gb": 16, "storage": "ceph-vm",
            "controller": "scsi", "disk_format": ""}]}
```

## Many at once {#bulk}

`bulk-update/` with `{ids, fields}` and `bulk-delete/` with `{ids, dry_run}` work for:

| Under `/api/` | `fields` |
|---|---|
| `automation-targets/` | `enabled`, `auto_on_change` |
| `config-bundles/` | `description` |
| `config-contexts/` | `is_active`, `weight`, `description` |
| `export-templates/` | `as_attachment`, `description` |
| `scripts/` | `enabled`, `description` |
| `webhooks/` | `enabled`, `on_create`, `on_update`, `on_delete`, `on_import` |

## Agent access {#agent-access}

`/api/mcp/` speaks MCP over HTTP, with an API token. A request has at most 256 KB, and 20 messages.

| Tools | |
|---|---|
| `types`, `explain` | What the token can read, and the fields of a type |
| `search`, `list`, `count`, `get` | Finding things |
| `where_is`, `monitoring_status`, `changes`, `lifecycle` | Place, status, history, end of support |
| `find_setting` | Where a setting is |
| `script_guide`, `blueprint_guide`, `blueprint_check` | For writing scripts and blueprints |
| `rule_guide`, `rule_check` | For compliance rules and tag rules. `rule_check` tests a rule on your hosts and gives a `draft`, kept for a day |
| `rule_save` | Saves such a draft. Only when writing is allowed |
| `create`, `update`, `delete`, `connect`, `terminate` | Only when writing is allowed. `connect` cables two ports, `terminate` puts a circuit's end at a site |

`create`, `update` and `delete` refuse [some types](../../features/agent-access.md#by-hand), whatever the token may do. `explain` says so under `by_hand`.

`create` and `update` refuse a field the type does not take, and then save nothing. `create` takes tag names in `tags`. `update` takes them in `add_tags` and `remove_tags`, and leaves the other tags.
