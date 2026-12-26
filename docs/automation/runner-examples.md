---
icon: lucide/square-terminal
---

# Runner examples

Complete examples of a runner that uses Danbyte. All need the address of Danbyte and an [API token](../reference/app-settings.md#prefs-api-tokens):

```bash
export DANBYTE_URL=https://danbyte.example.com
export DANBYTE_TOKEN=dbt_xxxxxxxxxxxxxxxxxxxxxxxx
```

## Check drift with Ansible {#ansible}

`inventory.py` gives Ansible the devices of Danbyte. Make it executable:

```python
#!/usr/bin/env python3
import os, sys, urllib.request
req = urllib.request.Request(f"{os.environ['DANBYTE_URL']}/api/inventory/ansible/",
        headers={"Authorization": f"Token {os.environ['DANBYTE_TOKEN']}"})
print("{}" if "--host" in sys.argv else urllib.request.urlopen(req).read().decode())
```

`drift_check.yml` reads the config of each device and sends it. Danbyte makes the intended one from the template and [compares them](../features/iac-runner.md):

```yaml
- hosts: all
  gather_facts: false
  vars:
    base: "{{ lookup('env','DANBYTE_URL') }}"
    tok:  "{{ lookup('env','DANBYTE_TOKEN') }}"
  tasks:
    - name: Find the template by its name
      ansible.builtin.uri:
        url: "{{ base }}/api/export-templates/?page_size=200"
        headers: { Authorization: "Token {{ tok }}" }
      delegate_to: localhost
      register: ets
    - ansible.builtin.set_fact:
        template_id: "{{ (ets.json.results | selectattr('name','equalto','baseline-config') | list | first).id }}"

    - name: Read the running config
      ansible.builtin.raw: show running-config
      register: running
      changed_when: false

    - name: Send it to Danbyte
      ansible.builtin.uri:
        url: "{{ base }}/api/devices/{{ danbyte.id }}/config-state/"
        method: POST
        headers: { Authorization: "Token {{ tok }}" }
        body_format: json
        body:
          actual_config: "{{ running.stdout }}"
          template: "{{ template_id }}"
          source: ansible
        status_code: [200, 201, 202]
      delegate_to: localhost
```

```bash
ansible-playbook -i inventory.py drift_check.yml
```

Run it with cron or a systemd timer.

## Use the interfaces {#interfaces}

Each host has its interfaces with addresses in `danbyte.interfaces`:

```yaml
- hosts: role_leaf
  gather_facts: false
  tasks:
    - ansible.builtin.debug:
        msg: "{{ item.name }} → {{ item.ip_addresses | map(attribute='cidr') | join(', ') }}"
      loop: "{{ danbyte.interfaces | selectattr('ip_addresses') | list }}"
      loop_control: { label: "{{ item.name }}" }
```

## Switch something on per device {#custom-field}

A yes/no [custom field](../features/tags-and-custom-fields.md#custom-fields) on devices can decide what a playbook does. Somebody who doesn't know Ansible then ticks a box, and the change log says who.

1. Add a custom field with the key `install_btop`, of the type boolean, for devices.
2. Tick it on some devices.
3. They are now in the group `cf_install_btop`:

```yaml
- hosts: cf_install_btop
  become: true
  tasks:
    - ansible.builtin.package: { name: btop, state: present }
```

To also remove it where the box isn't ticked:

```yaml
- hosts: all
  become: true
  tasks:
    - ansible.builtin.package:
        name: btop
        state: "{{ 'present' if danbyte.custom_fields.install_btop | default(false) else 'absent' }}"
```

Fields of other types make no group. Read them with `danbyte.custom_fields.<key>`. For values that many devices share, use a [config context](../features/config-contexts.md).

## Use an address in Terraform {#terraform}

Terraform reads the address that Danbyte has for a device, and builds a container with it:

```hcl
terraform {
  required_providers {
    docker = { source = "kreuzwerker/docker" }
    http   = { source = "hashicorp/http" }
  }
}
variable "danbyte_url" { default = "https://danbyte.example.com" }
variable "danbyte_token" {
  type      = string
  sensitive = true
}
variable "device_id" { type = string }

data "http" "ips" {
  url             = "${var.danbyte_url}/api/devices/${var.device_id}/ips/"
  request_headers = { Authorization = "Token ${var.danbyte_token}" }
}
locals { device_ip = jsondecode(data.http.ips.response_body).results[0].ip_address }

resource "docker_network" "lan" {
  name    = "danbyte-lan"
  driver  = "macvlan"
  options = { parent = "eno2" }
  ipam_config {
    subnet  = "192.0.2.0/24"
    gateway = "192.0.2.1"
  }
}
resource "docker_container" "device" {
  name  = "edge-fw-demo"
  image = "danbyte-netdev:demo"
  networks_advanced {
    name         = docker_network.lan.name
    ipv4_address = local.device_ip
  }
}
```
