---
icon: lucide/import
---

# Import from NetBox

Copy the data of a NetBox into one tenant in Danbyte. You can run it again: what is already here is left alone unless you say otherwise.

## Run it {#from-the-ui}

You need to be a tenant administrator.

1. In NetBox, make an API token that can read.
2. In Danbyte, open **Import → NetBox**, fill in the address and the token, and press **Test connection**. For an internal address, [allow it first](external-sync.md#turning-it-on).
3. Leave **Dry run** on and start. Everything is read and counted, and nothing is saved.
4. Look at the report, then press **Run for real**.

| Option | At first | |
|---|---|---|
| **Dry run** | On | Only shows what would happen |
| **Update existing objects** | Off | **Overwrites what you changed in Danbyte** with NetBox's values |
| **Download images** | Off | Pictures of device types and floor plans. Takes longer |

It runs in the background. **Recent imports** has the earlier ones. The token is deleted when it is done.

## Read the report {#reading-the-report}

| Count | It means |
|---|---|
| Failed | Danbyte tried and couldn't. The reason is in the table below |
| Skipped | Left out on purpose, for example because what it belongs to is missing. The notes say why |
| Existing | It was here already |

Correct the source and run it again. Only what is missing is added.

## What is copied {#coverage}

| Area | |
|---|---|
| Organization | Regions, sites, locations, contacts, tags, custom fields |
| IPAM | Aggregates, prefixes, ranges, addresses, VLANs, VRFs, route targets, ASNs, services, FHRP groups |
| DCIM | Racks, device types, devices, modules, all ports, cables, stacks, MAC addresses, inventory items |
| Power, circuits, VMs | Panels and feeds, providers and circuits, clusters and VMs |
| Floor plans | From the plugin [netbox-map](https://github.com/danbyte-net/netbox-map), with positions, labels and links |

| Not copied | |
|---|---|
| Not yet | Tunnels, IPsec, L2VPNs, wireless networks, config contexts and templates, attached images, journal, webhooks, cables to circuits |
| Danbyte has no such thing | Site groups, rack reservations, VLAN translation, custom links, saved filters, data sources, scripts, event rules |

- **Tenants:** all goes in one Danbyte tenant. NetBox's tenant is kept in the custom field `netbox_tenant`.
- **Old numbers:** NetBox's id is in `netbox_id`, and search finds it. Both fields are hidden at first.
- **Addresses without a prefix:** Danbyte needs one, so it makes it from the address's own mask.
- **Keys of FHRP groups** go to the [secret store](../access/secret-store.md). Without one they are left out, and the report says so.

## From the server {#from-the-cli}

For a very large NetBox, or one that only the server can reach:

```bash
cd /opt/danbyte/danbyte
sudo -u danbyte .venv/bin/python manage.py import_netbox \
    --url https://netbox.example.com --token <token> --tenant default --dry-run
```

| Option | |
|---|---|
| `--tenant`, `--org` | The short name of the tenant, and the organization if two are the same |
| `--only`, `--skip` | Types to take or leave out, with commas |
| `--insecure` | Doesn't check the certificate |
| `--update-existing`, `--with-images` | As above |
| `--report <file>` | Writes the report as JSON |

How it works inside: [Integrations: how it works](../architecture/integrations.md#netbox).
