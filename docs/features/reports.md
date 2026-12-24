---
icon: lucide/file-text
---

# PDF reports

A PDF report prints devices, prefixes, addresses or a topology map as clean tables. You choose what is in it. A **spec sheet** is a ready-made datasheet of one device or VM.

| Report about | Start it from |
|---|---|
| One device, prefix or address | **Export → PDF report…** on its page |
| A list | **Import / Export → PDF report…**. It has the rows that your filters show |
| Some rows | Tick them, then **Export → PDF report…** in the bar |
| A map | **Export → PDF report…** on the [topology](topology.md) |
| Several saved maps | Tick them under **Maps → Topology** |
| One device, VM or stack, ready-made | **Export → Spec sheet**, see [below](#spec-sheets) |
| Parts in stock | [Inventory report](../dcim/stock.md#inventory-report) |

## Make a report {#what-you-can-choose}

1. Choose **PDF report…**.
2. Set the title, the paper and the [sensitivity label](#sensitivity-label).
3. Under **List columns**, tick the columns and drag them in order.
4. Tick **Details for each device** to get a block for each, and pick its sections.
5. Look at the line at the bottom. It says how large the report is.
6. Press **Download** or **Print**.

A large report takes a while. Keep the dialog open until it is done.

![The PDF report dialog with paper, columns, grouping and what to include](../assets/lists/pdf-report.png){ width="560" }

| Option | What it does |
|---|---|
| **Group by** | A table for each status, site or role. Prefixes are grouped by VRF, with the smaller ones indented |
| **Summary** | Counts by status, role and site |
| **Show IPs** | The addresses below each prefix |
| **Journal and change log entries** | How many of the latest, at most 200 |
| **Include cover page** | A title page with your logo |

A section that you can't view is left out, with a note. You see only what the lists show you. A topology report needs *view* on devices.

### Limits {#limits}

| | At most |
|---|---:|
| Objects | 2,000 |
| Objects with details | 50 |
| Rows in a section of one object | 500 |
| Rows in all sections | 20,000 |
| Columns | 40 |
| Maps | 20 |

If it is still too large, the dialog says what to leave out.

## A topology report {#topology-report}

It has the map as it is drawn, and tables of the devices, addresses and cables on it. What is hidden on the map is not in the tables.

For several saved maps, choose **One PDF** with a chapter for each, or a **ZIP of PDFs**. A PDF with chapters begins with a list of contents.


## Sensitivity labels {#sensitivity-label}

A label such as *Internal* says who may read the report. It stands at the top and bottom of every page and on the cover. Danbyte comes with *Public*, *Internal*, *Confidential* and
*Restricted*.

Change them under **Customize → Sensitivity labels**. **Default for reports** is the one that is picked from the start. You need *add* or *change* on sensitivity labels, and a user can
only use a label they can view.

## The cover {#cover-page}

Type a **Cover title** and **Subtitle**, and pick the **Background**: waves, a plain color, your own image or none.

### The look for the whole tenant {#report-cover-settings}

A tenant administrator sets it under [**Settings → General → Report cover**](../reference/app-settings.md#general): the background, three colors and an image (PNG, JPEG or SVG, at most
2 MB). The logo is the one of the sign-in page, under **Settings → General → Identity**.

## Spec sheets {#spec-sheets}

Open the device, VM or [virtual chassis](../dcim/virtual-chassis.md) and choose **Export → Spec sheet**.

| Sheet | What is on it |
|---|---|
| **Spec sheet** | Pictures of the front and rear, facts, port use, modules, interfaces with their cables, comments and photos |
| **Hardware sheet** | Processors, memory, disks and other parts, with slot and serial number. For devices only |
| **All in one** | Both. For devices only |

You need *view* on the object. Without *view* on interfaces or parts, those tables say so.

Use the API: [Reports API](../reference/api/reports.md). How it works inside: [Reports: how it works](../architecture/reports.md).
