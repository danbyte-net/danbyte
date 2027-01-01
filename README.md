<div align="center">

<img src="https://danbyte.net/readme/danbyte-logo.png" alt="Danbyte" width="360">



**A customizable IPAM / DCIM platform - one place for your IP space, your physical gear, and how it all connects.**

[![Version](https://img.shields.io/github/v/tag/danbyte-net/danbyte?label=version&color=0ea5e9)](https://github.com/danbyte-net/danbyte/releases)
[![Live demo](https://img.shields.io/badge/live_demo-danbyte.net%2Fdemo-0ea5e9)](https://danbyte.net/demo)
[![Discord](https://img.shields.io/badge/Discord-join-5865F2?logo=discord&logoColor=white)](https://discord.gg/sDuzc6pufU)
[![Reddit](https://img.shields.io/badge/Reddit-r%2Fdanbyte-FF4500?logo=reddit&logoColor=white)](https://www.reddit.com/r/danbyte)
[![Docs](https://img.shields.io/badge/docs-read-0ea5e9)](docs/index.md)
[![License](https://img.shields.io/badge/license-Apache_2.0-0ea5e9)](LICENSE)
[![OpenSSF Best Practices](https://www.bestpractices.dev/projects/18965/badge)](https://www.bestpractices.dev/projects/18965)
[![Django](https://img.shields.io/badge/Django-5.2_LTS-092e20)](https://www.djangoproject.com/)
[![Python](https://img.shields.io/badge/Python-3.13-3776ab)](https://www.python.org/)

<picture><source media="(prefers-color-scheme: dark)" srcset=".github/readme/dashboard_dark.webp"><img src=".github/readme/dashboard.webp" alt="The Danbyte dashboard" width="900"></picture>

</div>
<img width="1920" height="1080" alt="image" src="https://github.com/user-attachments/assets/30eec411-54e0-4529-a92d-3a10eb599399" />

---

## What is Danbyte?

Danbyte tracks your network the way you actually run it: the subnets and
addresses (IPAM), the racks, devices, and cabling (DCIM), and everything that
ties them together - VLANs, VRFs, circuits, power, floor plans, and live
health.

Its one guiding idea is **no demo inventory**. Danbyte ships the *models*, not
someone else's data - no sample devices, sites, or prefixes to delete before you
start. A first run seeds only the minimal operational catalogs the app needs to
function (a small set of IP statuses and roles, and the RBAC groups); everything
that describes *your* network - device types, custom statuses and roles,
compliance rules, and custom fields - you define yourself, so the system mirrors
your network instead of a template.

## Try it - no install

Spin up a private, throwaway Danbyte in your browser at
**[danbyte.net/demo](https://danbyte.net/demo)** - a full instance seeded with a
real sample network (sites, racks, cabling, IP space, monitoring), yours for
30 minutes. No sign-up, nothing to install.

## Highlights

- **IPAM** - prefixes, IP addresses, VLANs, VRFs and aggregates, with use and
  free space worked out for you. Overlapping networks are fine, one per VRF.
- **DCIM** - devices, modules, racks, cabinets, cables, patch panels, power and
  cooling.
- **3D** - devices, racks and rooms in 3D, with models from the device library.
  Click a port to follow its cable.
- **Maps** - floor plans, a map of your sites, and a topology map of how it all
  connects.
- **Monitoring** - checks, alerts, SLAs, SNMP and certificates. Danbyte shows
  where the network differs from what you wrote down, and you decide what to do.
- **On-call and problems** - who is on call now and next, and a simple way for
  people to report that something is broken.
- **Planning** - tasks, a calendar, maintenance and deliveries. Change sets
  collect changes that you review before they go live.
- **Lifecycle and security** - end of life, support contracts, known
  vulnerabilities and your own compliance rules.
- **Virtual machines** - synced from Azure, vCenter, Cloud Director and Proxmox.
- **Works with the rest** - Zabbix, PRTG, Oxidized, ServiceNow, Windows DNS and
  DHCP, webhooks, an API, and import from NetBox.
- **Sign-in and access** - OIDC, SAML and LDAP beside local accounts, API tokens,
  and rights down to one site.
- **Made yours** - custom fields, tags, statuses, roles, dashboards and labels
  with QR codes.

## See it in action

<table>
<tr>
<td width="50%" valign="top"><picture><source media="(prefers-color-scheme: dark)" srcset=".github/readme/prefixes_dark.webp"><img src=".github/readme/prefixes.webp" alt="List of prefixes"></picture><br><sub><b>Prefixes</b> - status, use and availability in one list</sub></td>
<td width="50%" valign="top"><picture><source media="(prefers-color-scheme: dark)" srcset=".github/readme/prefix-map_dark.webp"><img src=".github/readme/prefix-map.webp" alt="Map of a prefix"></picture><br><sub><b>Free space</b> - what is used and free, for every subnet size</sub></td>
</tr>
<tr>
<td width="50%" valign="top"><picture><source media="(prefers-color-scheme: dark)" srcset=".github/readme/device_dark.webp"><img src=".github/readme/device.webp" alt="A switch with its front panel"></picture><br><sub><b>Devices</b> - live port status on the front of the switch</sub></td>
<td width="50%" valign="top"><picture><source media="(prefers-color-scheme: dark)" srcset=".github/readme/device-3d_dark.webp"><img src=".github/readme/device-3d.webp" alt="A switch in 3D on its page"></picture><br><sub><b>Devices in 3D</b> - turn it and look at every side</sub></td>
</tr>
<tr>
<td width="50%" valign="top"><picture><source media="(prefers-color-scheme: dark)" srcset=".github/readme/rack_dark.webp"><img src=".github/readme/rack.webp" alt="A rack seen from front and rear"></picture><br><sub><b>Racks</b> - front and rear, with power, cooling and weight</sub></td>
<td width="50%" valign="top"><picture><source media="(prefers-color-scheme: dark)" srcset=".github/readme/rack-3d_dark.webp"><img src=".github/readme/rack-3d.webp" alt="A rack in 3D with its cables"></picture><br><sub><b>Racks in 3D</b> - the same rack with devices and cables</sub></td>
</tr>
<tr>
<td width="50%" valign="top"><picture><source media="(prefers-color-scheme: dark)" srcset=".github/readme/floor-plan_dark.webp"><img src=".github/readme/floor-plan.webp" alt="Floor plan of a server hall"></picture><br><sub><b>Floor plans</b> - rooms, racks, cooling and access points</sub></td>
<td width="50%" valign="top"><picture><source media="(prefers-color-scheme: dark)" srcset=".github/readme/site-map_dark.webp"><img src=".github/readme/site-map.webp" alt="Map with sites and their links"></picture><br><sub><b>Site map</b> - your sites and the circuits between them</sub></td>
</tr>
<tr>
<td width="50%" valign="top"><picture><source media="(prefers-color-scheme: dark)" srcset=".github/readme/sla_dark.webp"><img src=".github/readme/sla.webp" alt="An SLA with its availability"></picture><br><sub><b>SLAs</b> - what you promised, and what was measured</sub></td>
<td width="50%" valign="top"><picture><source media="(prefers-color-scheme: dark)" srcset=".github/readme/certificates_dark.webp"><img src=".github/readme/certificates.webp" alt="List of certificates"></picture><br><sub><b>Certificates</b> - who issued them and when they expire</sub></td>
</tr>
<tr>
<td width="50%" valign="top"><picture><source media="(prefers-color-scheme: dark)" srcset=".github/readme/on-call_dark.webp"><img src=".github/readme/on-call.webp" alt="On-call schedule"></picture><br><sub><b>On-call</b> - who has the phone now, and who is next</sub></td>
<td width="50%" valign="top"><picture><source media="(prefers-color-scheme: dark)" srcset=".github/readme/problems_dark.webp"><img src=".github/readme/problems.webp" alt="List of reported problems"></picture><br><sub><b>Problems</b> - people report what is broken, the right team gets it</sub></td>
</tr>
<tr>
<td width="50%" valign="top"><picture><source media="(prefers-color-scheme: dark)" srcset=".github/readme/planning_dark.webp"><img src=".github/readme/planning.webp" alt="Board with planned work"></picture><br><sub><b>Planning</b> - tasks linked to the devices they are about</sub></td>
<td width="50%" valign="top"><picture><source media="(prefers-color-scheme: dark)" srcset=".github/readme/change-set_dark.webp"><img src=".github/readme/change-set.webp" alt="Review of a change set"></picture><br><sub><b>Change sets</b> - collect changes, review them, then merge</sub></td>
</tr>
<tr>
<td width="50%" valign="top"><picture><source media="(prefers-color-scheme: dark)" srcset=".github/readme/compliance_dark.webp"><img src=".github/readme/compliance.webp" alt="Compliance rules and results"></picture><br><sub><b>Compliance</b> - your own rules, checked against your data</sub></td>
<td width="50%" valign="top"><picture><source media="(prefers-color-scheme: dark)" srcset=".github/readme/lifecycle_dark.webp"><img src=".github/readme/lifecycle.webp" alt="End of life of hardware and software"></picture><br><sub><b>Lifecycle</b> - what runs out of support, and when</sub></td>
</tr>
<tr>
<td width="50%" valign="top"><picture><source media="(prefers-color-scheme: dark)" srcset=".github/readme/azure_dark.webp"><img src=".github/readme/azure.webp" alt="Virtual machines from Azure"></picture><br><sub><b>Virtual machines</b> - synced from Azure, VMware or Proxmox</sub></td>
<td width="50%" valign="top"><picture><source media="(prefers-color-scheme: dark)" srcset=".github/readme/bgp_dark.webp"><img src=".github/readme/bgp.webp" alt="List of BGP sessions"></picture><br><sub><b>Routing</b> - BGP sessions, OSPF and IS-IS</sub></td>
</tr>
</table>

The company in the pictures is made up. **[Try the live demo](https://danbyte.net/demo)**
to click around yourself.

## A device library in 3D

Danbyte has its own [device library](https://github.com/danbyte-net/device-library)
with ports, modules, photos and 3D models that you add with a few clicks.

<table>
<tr>
<td width="50%" valign="top"><picture><source media="(prefers-color-scheme: dark)" srcset=".github/readme/render-module_dark.webp"><img src=".github/readme/render-module.webp" alt="A network module halfway out of a router"></picture><br><sub>Modules go in and out of their bays</sub></td>
<td width="50%" valign="top"><picture><source media="(prefers-color-scheme: dark)" srcset=".github/readme/render-rack_dark.webp"><img src=".github/readme/render-rack.webp" alt="Patch panels and switches with cables"></picture><br><sub>Patch panels, switches and cables</sub></td>
</tr>
<tr>
<td width="50%" valign="top"><picture><source media="(prefers-color-scheme: dark)" srcset=".github/readme/render-uplinks_dark.webp"><img src=".github/readme/render-uplinks.webp" alt="Optics and fibre between two switches"></picture><br><sub>Optics and fibre</sub></td>
<td width="50%" valign="top"><picture><source media="(prefers-color-scheme: dark)" srcset=".github/readme/render-fibre_dark.webp"><img src=".github/readme/render-fibre.webp" alt="Fibre plugs in a row of SFP ports"></picture><br><sub>Every SFP port is its own part</sub></td>
</tr>
</table>

<sub>Rendered from the models in the device library. In Danbyte, the same models are
drawn live in your browser.</sub>

## Quick start

Every release ships a **self-contained bundle** - Python, Node, all
dependencies, and the prebuilt frontend baked in. On a fresh Ubuntu/Debian box,
**one line** installs everything (service user, database, secrets, nginx + TLS):

```bash
curl -fsSL https://danbyte.net/install.sh | bash -s -- --host danbyte.example.com
```

It resolves the latest release, verifies the bundle's SHA-256, and runs the
installer (flags after `--` pass through). Pin a version with
`DANBYTE_VERSION=<x.y.z>`, or download the bundle manually - see the
[installation guide](https://docs.danbyte.net/getting-started/installation/).

It prints the generated admin password when it finishes - open
`https://danbyte.example.com/`, sign in as `admin`, and change it under
**User → Preferences**.

> **Requirements:** Linux, PostgreSQL 15+ (17/18 recommended), and Redis.
> Everything else is bundled - a fresh box needs nothing else, and the bundle
> works fully offline.

### In Azure

[![Deploy to Azure](https://aka.ms/deploytoazurebutton)](https://portal.azure.com/#create/Microsoft.Template/uri/https%3A%2F%2Fraw.githubusercontent.com%2Fdanbyte-net%2Fdanbyte%2Fmain%2Fdeploy%2Fazure%2Fazuredeploy.json)

Installs Danbyte on one server in your own Azure subscription. Azure bills you
for it. See the [Azure guide](docs/getting-started/azure.md).

### Other ways

Prefer containers? A production **Docker / Podman** compose stack ships too.
Building from source or setting up a dev checkout? See the
**[installation guide](https://docs.danbyte.net/getting-started/installation/)**.

## Tech stack

Python 3.13 · Django 5.2 LTS · Django REST Framework · PostgreSQL · Redis + RQ
workers · a React / TanStack single-page frontend, served behind nginx and run
as rootless systemd services.

## Documentation

The full docs live in **[`docs/`](docs/index.md)** - installation, every
feature, the data model, the API, and the architecture notes. A few good
starting points:

- [installation guide](https://docs.danbyte.net/getting-started/installation/)
- [IPAM objects](https://docs.danbyte.net/ipam/) · [Device catalog](https://docs.danbyte.net/dcim/device-catalog/)
- [NetBox import](https://docs.danbyte.net/features/netbox-import/)
- [Permissions & access](https://docs.danbyte.net/features/permissions/)




## Status

Danbyte is preparing its **first public preview**. It's already running real
infrastructure, but expect some rough edges and moving parts while the public
release settles. Feedback and issues are welcome.

A mobile app, [**Danbyte Scout™**](https://danbyte.net/scout), is planned for
Danbyte 1.0.0.

> [!CAUTION]
> NEVER run vx.y.z-dev builds in PROD. (Pre-releases)
> They are not tested for security, bugs, or general install / upgrade flows.
> Dev builds are made to let others see new features, and help testing / finding bugs. 
> 

## Community

Join the [Danbyte Discord](https://discord.gg/sDuzc6pufU) to talk with other
users, ask questions, share your setup and ideas, and follow the development.

## Contributing

Issues and pull requests are welcome - see [CONTRIBUTING.md](CONTRIBUTING.md)
for the setup, the branch to target and what a review checks. Report security
problems privately as described in [SECURITY.md](SECURITY.md).

## License

Danbyte is licensed under the **Apache License, Version 2.0** - see
[LICENSE](LICENSE) and [NOTICE](NOTICE). You may use, modify, and distribute
it (including commercially) under the terms of that license.

Danbyte™, Danbyte Outpost™ and Danbyte Scout™ are trademarks of the Danbyte
project. [TRADEMARK.md](TRADEMARK.md) says how you may use the names and logos.

---

<p align="center">
  <img src="docs/assets/brand/danbyte-logo-light.svg" alt="Danbyte" height="16">
  &nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;
  <a href="https://github.com/danbyte-net/danbyte-outpost"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/assets/brand/outpost-logo-dark.svg"><img src="docs/assets/brand/outpost-logo-light-black.svg" alt="Danbyte Outpost" height="16"></picture></a>
  &nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;
  <a href="https://danbyte.net/scout"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/assets/brand/scout-logo-dark.svg"><img src="docs/assets/brand/scout-logo-light-black.svg" alt="Danbyte Scout" height="16"></picture></a>
</p>
