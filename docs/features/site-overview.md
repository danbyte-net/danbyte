---
icon: lucide/layout-list
---

# Sites overview

All sites on one page, the worst first. Open **Organization → Sites → Sites** and choose **Overview**.

## The columns

| Column | What it counts |
|---|---|
| **Risk** | High, Medium or Low, see [below](#risk). Click it for the reasons |
| **CVEs** | Different open CVEs on devices and VMs, with those to [fix first](vulnerabilities.md) |
| **Devices**, **Racks** | Installed ones |
| **Capacity** | Used rack units |
| **Arriving** | Planned devices and parts, and how many are late |
| **Address space** | The site's largest prefixes and how much is given out, by [prefix role](prefix-crud.md#prefix-roles). Opens the [address plan](prefix-crud.md#address-plan) |
| **In stock** | [Spare parts](../dcim/stock.md) |
| **Open alerts** | Without those that are explained by another device that is down |
| **Ending soon** | Support, warranty and end-of-life dates within 90 days |
| **Open tasks** | [Tasks](planning.md) for the site |
| **Software version known** | How many devices have one |

A number is a link when the list it opens shows the same number.

A dash means that you may not view it. The risk is then worked out without it.
{ #what-you-see }

## Risk

The worst reason decides.

| Level | Any of these |
|---|---|
| **High** | A CVE to fix first, a critical alert, equipment past its end of support |
| **Medium** | A CVE with high priority, a critical compliance problem, support that ends within 90 days or has ended, racks over the red level |
| **Low** | None of these |
| **No data** | Vulnerability checks are off, there are no devices, or under half of them have a known software version |

## Planned equipment

A device, rack or part with a status marked **Planned** is on its way. It only counts under **Arriving**.

No status is marked until you do it. Press **Mark a status…** on this page, or tick **Planned** on the status under [**Customize → Statuses**](catalogs-and-settings.md#statuses). It needs *change* on statuses.

The same figures are on the [Sites dashboard](dashboard.md#the-built-in-sites-dashboard).
{ #on-a-dashboard }

Use the API: [Sites and places API](../reference/api/sites.md#overview).
