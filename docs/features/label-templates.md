---
icon: lucide/printer
---

# Label templates

A label template prints a label for a device, rack, cable, address or another object, with a QR code if you like.

## Make a template {#create-a-template}

1. Open **Customize → Label templates** and add one.
2. Type a **Name**, pick the **Object type**, and set the size in millimetres.
3. Tick **Include a QR code** if you want one.
4. Under **Content**, pick a field or type a text, and press **Add**. Or write the HTML yourself.
5. The preview shows the label with a real object.
6. Save. **Default for this object type** makes it the first choice when printing.

You need *add* on label templates.

**Applies to** limits it to some device types and roles. A device can have several labels.

## Print {#printing}

1. Open the object and choose **Export → Print label**. For several devices, tick them in the list and press **Print labels**.
2. Pick the template and the paper.
3. A PDF opens. Print it.

| Paper | For |
|---|---|
| **Label roll** | A label printer. Each page is one label |
| **A4 sheet**, **Letter sheet** | A normal printer. The labels are at their real size, with lines to cut |

!!! tip "The label is too large"
    The print window has made it fit the page. Choose **Actual size** there, or use an **A4 sheet**.

**Copy text** and **Export to Excel** in the same menu are for the software of your label printer.

## Write the HTML {#fields}

Fields are written as in [export templates](export-templates.md), with `{{ }}`. The **Fields** list has all of them.

| Write | You get |
|---|---|
| `{{ device.name }}`, `{{ rack.name }}` | A field |
| `{{ device.site.short_name }}` | The short name of the site, or its name |
| `{{ url }}`, `{{ short_url }}` | The address of the page, long or short |
| `{{ short_id }}` | The [number](object-numbers.md) of the object |
| `{{ short_hex }}` | The first eight characters of its id |
| `<div class="qr"></div>` | The QR code |
| `{{ a }}`, `{{ b }}`, `{{ a_port_name }}`, `{{ b_port_name }}` | The two ends of a cable |

**QR content** sets what the code holds. Empty is the short address of the object. Scanning it opens the object, in the right tenant, for a user who can view it.

## Good to know

- The clock on a template's row shows its older versions. **Restore this version** brings one back.
- With [site separation](../access/local-catalogs.md), a site can have templates of its own. For one from all sites, use **Make a local copy**.
- A label shows only what the user who prints it can view.
- Scripts and links to files in the HTML are removed.
- A picture can come from the web, up to 2 MB. One on a server in your own network must be in [**Allowed addresses**](../reference/app-settings.md#network-allowed) first.
