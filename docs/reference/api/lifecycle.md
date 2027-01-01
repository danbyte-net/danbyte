---
icon: lucide/calendar-clock
---

# Lifecycle API

The endpoints behind [Lifecycle](../../features/lifecycle-overview.md),
[end-of-life data](../../features/end-of-life-data.md), [support contracts](../../features/support-coverage.md) and the
[SBOM](../../features/sbom.md). Every field with its type is in the [OpenAPI reference](../api.md) on your own Danbyte.
This page has the rules and limits that one can't say.

## The lifecycle list {#lifecycle}

| Call | What it does |
|---|---|
| `GET /api/lifecycle/` | A row for each object and source. 100 on a page |
| `GET /api/lifecycle/summary/` | The counts for each window. Takes `source` and `site` |
| `GET /api/lifecycle/versions/` | Devices and VMs for each platform and version. `site`, `platform` and `role` take ids, or `none`. `on_target` is false when one of them is off target; `on_target_count` and `off_target_count` say how many |

- `source` is `hardware`, `os`, `coverage`, `software` or `module`. `undated=1` adds rows without a date.
- `f_window` is `past`, `90`, `180`, `365`, `later` or `none`. In the answer they are `past`, `d90`, `d180`, `y1`,
  `later` and `none`.
- `days_left` is negative when the end has passed.

On `GET /api/devices/` and `GET /api/virtual-machines/`:

| Parameter | Values |
|---|---|
| `software_target` | `on`, `off`, `unknown`. Unknown is without a version or without a target |
| `effective_platform` | For devices: the id of a platform, their own or their type's |
| `software_version` | An exact version |
| `software_version_source` | `manual`, `import`, `snmp`, `virtualization`, `oxidized`, `catalyst`, `discovery`, `none` |
| `eol` | `supported`, `ending`, `eol`, `unknown` |
| `coverage`, `support_contract` | For devices: `covered`, `expiring`, `expired`, `none`, or the id of a contract |

`lifecycle` on `/api/device-types/` and `/api/platforms/` is `eol`, `security_ended`, `eos`, `supported` or `none`.

In each device and VM, `software_target` is `{"version", "state", "platform", "matches"}`, or null without a target.
`matches` lists what the target names: `device_type`, `role`, `site`. Empty means the platform's own.

Writing `software_version` makes its source `manual`, and no sync changes it any more. Write an empty text to give it
back.

`effective_end` on a platform is the date that counts, and `effective_source` says whether it was `entered` or fetched.

## End-of-life data {#eol}

All but the settings and the custom products answer 404 while it is off.

| Call | What it does |
|---|---|
| `/api/eol/settings/`, `POST /api/eol/refresh/`, `POST /api/eol/import/` | For administrators of all tenants. Everybody can read `enabled` and `warning_days` |
| `GET /api/eol/products/`, `GET /api/eol/products/<source>/<name>/` | The products and their cycles. With `platform` or `application`, also `suggestions`, the best first. `clear` is true for the one that is certain, at most one |
| `/api/eol/platforms/<id>/` | `PUT` with `product` and `cycle`, or `DELETE` |
| `/api/applications/<id>/eol/` | `PUT` with `product`, or `DELETE` |
| `/api/eol/custom-products/` | Your own. `releases` is the whole list of cycles. 409 when you delete one in use |

`source` is `endoflife_date` when you leave it out, or `custom`.

## Support contracts {#support}

| Call | What it does |
|---|---|
| `/api/support-contracts/` | `cost` and `currency` are missing without *view cost* |
| `/api/support-coverage/` | One row for each device under a contract |
| `POST /api/support-coverage/bulk-add/` | `contract_id`, with `device_ids` or `serials`. The answer has `unmatched` and `ambiguous` |
| `POST /api/support-coverage/bulk-remove/` | `contract_id` and `device_ids` |
| `GET /api/devices/<id>/coverage/` | One device. `hidden_contracts` counts those you can't see |
| `GET /api/devices/coverage-summary/` | Counts, for a `site` or `manufacturer` |

## SBOM {#sbom}

`GET /api/sbom/` answers with the file. The filters are `site`, `tag`, `role`, `device` and `virtual_machine`. Several
values of one mean any of them.

- `site` takes an id, a name or a slug. A name that fits no site you may view gives an empty file, so read
  `danbyte:hosts`.
- `vex=1` adds the known vulnerabilities.
- For a long list, send the filters as JSON with `POST`. A read-only token can only use `GET`.

```sh
curl -H "Authorization: Token $TOKEN" -o sbom.cdx.json \
  "https://danbyte.example.com/api/sbom/?site=ams&tag=proxmox"
```

| In `metadata.properties` | |
|---|---|
| `danbyte:hosts`, `danbyte:components` | How many |
| `danbyte:components_without_license`, `danbyte:unlicensed` | How many have no licence, and their names |
| `danbyte:vulnerabilities` | How many, with `vex=1` |

### Example: installed packages from Ansible {#sbom-ansible}

This reads the packages of each host, adds them to the catalog and records the installs. The token needs *add* on
applications and on installed software.

```yaml
- hosts: all
  gather_facts: false
  vars:
    danbyte: https://danbyte.example
    headers:
      Authorization: "Token {{ lookup('env', 'DANBYTE_TOKEN') }}"
    # The packages to report; leave it out to report all of them.
    report: [openssh-server, nginx, postgresql-16]
  tasks:
    - name: Read the installed packages
      ansible.builtin.package_facts:

    - name: Find the host in Danbyte
      ansible.builtin.uri:
        url: "{{ danbyte }}/api/devices/?search={{ inventory_hostname | urlencode }}&picker=1"
        headers: "{{ headers }}"
      register: host
      delegate_to: localhost

    - name: Add the applications to the catalog
      ansible.builtin.uri:
        url: "{{ danbyte }}/api/applications/"
        method: POST
        headers: "{{ headers }}"
        body_format: json
        body: { name: "{{ item }}", slug: "{{ item }}" }
        status_code: [201, 400]   # 400: already in the catalog
      loop: "{{ report | intersect(ansible_facts.packages.keys()) }}"
      delegate_to: localhost
      run_once: true

    - name: Look up the application ids
      ansible.builtin.uri:
        url: "{{ danbyte }}/api/applications/?search={{ item }}&picker=1"
        headers: "{{ headers }}"
      loop: "{{ report | intersect(ansible_facts.packages.keys()) }}"
      register: apps
      delegate_to: localhost

    - name: Record what is installed
      ansible.builtin.uri:
        url: "{{ danbyte }}/api/installed-software/"
        method: POST
        headers: "{{ headers }}"
        body_format: json
        body:
          application_id: >-
            {{ (item.json.results | selectattr('slug', 'equalto', item.item)
                | first).id }}
          device_id: >-
            {{ (host.json.results | selectattr('name', 'equalto', inventory_hostname)
                | first).id }}
          version: "{{ ansible_facts.packages[item.item][0].version }}"
        status_code: [201, 400]   # 400: this version is already recorded
      loop: "{{ apps.results }}"
      delegate_to: localhost
```

For VMs, search `/api/virtual-machines/` and send `virtual_machine_id`. Danbyte answers 400 for a version that is
already recorded, so you can run it again.
