---
icon: lucide/printer
---

# Label templates

Label templates let you design a **printable label** for any object - a device
asset tag, a rack label, an IP or cable tag - with your own HTML and an optional
QR code, then print it for one object or a whole selection.

You author the label once with **Jinja2 + HTML** (the same templating language as
[export templates](export-templates.md)), size it in millimetres, and Danbyte
renders it against live data. Templates live under **Customize → Label
templates**.

## Create a template

1. Go to **Customize → Label templates** → **New template**.
2. Set the **name**, the **object type** it labels (Device, Rack, IP address, …),
   and the physical **width / height / margin** in millimetres.
3. Write the **label HTML**. Reference the object's fields with `{{ … }}` - e.g.
   `{{ device.name }}`, `{{ device.serial }}`, `{{ rack.name }}`. The **Fields**
   panel lists every available token for the chosen type (including custom
   fields) - click one to insert it.
4. To include a **QR code**, tick *Include a QR code* and drop a
   `<div class="qr"></div>` where it should appear. By default the QR encodes the
   object's own page URL, so scanning it opens the object in Danbyte; set **QR
   content** to any Jinja expression (e.g. `ASSET:{{ device.name }}`) to encode
   something else.
5. The **live preview** renders your label against a real object of that type at
   its true size as you type.
6. Optionally mark it the **default** for that object type - it's preselected
   when printing.

Special tokens always available: `{{ url }}` (the object's absolute page URL),
`{{ qr }}` (the resolved QR value), and `{{ obj }}` (the object under a generic
name). Cable labels also get each end: `{{ a }}` / `{{ b }}` (the devices),
`{{ a_port }}` / `{{ b_port }}` (the port, rendered with its device), and
`{{ a_port_name }}` / `{{ b_port_name }}` (the bare port name, for short
labels).

Short names keep a label narrow: `{{ device.site.short_name }}` and
`{{ device.location.short_name }}` (or `{{ site.short_name }}` and
`{{ location.short_name }}`) print the site's or location's **Short name**,
e.g. *KBH*, and fall back to the full name when none is set. `.code` is the
short name alone, empty when not set.

## Versions

The clock icon on a template's row opens its **Versions**: every saved HTML
body from the change log, a diff between any two, and **Restore this
version**, which saves the old HTML as a new version through a normal edit.
See [Versions and restore](export-templates.md#versions-and-restore).
`POST /api/label-templates/validate/` runs the save-time syntax check on a
draft without saving it.

## Bulk changes

Tick rows in **Customize → Label templates** - with the `change` or `delete`
grant - to reveal the bulk bar:

- **Export** downloads the selected templates as CSV, Excel or JSON.
- **Edit** turns the **QR code** on or off or sets the **Description** on every
  selected template. Size, markup and the default flag stay per template.
- **Delete** first shows what would happen, then deletes the templates.

`POST /api/label-templates/bulk-update/` needs `labeltemplate.change`,
`POST /api/label-templates/bulk-delete/` needs `labeltemplate.delete`.

## Printing

A **Print label** entry appears in an object page's **Export** menu (and a
**Print label** button in the list **bulk bar** for a multi-select) whenever a template exists for that type - no
per-page configuration. Pick a template and Danbyte opens a **PDF** whose page
is sized exactly to the label (one label per page), rendered server-side. Your
browser's PDF viewer previews it and prints it to any office or dedicated label
printer.

Choose a layout from the **Print label** menu:

- **Label roll (exact size)** - one label per page, the page sized to the
  label. Best for a dedicated label printer with matching media.
- **A4 sheet** / **Letter sheet** - labels tiled at true size on an office
  sheet, with dashed cut guides. Best for an ordinary printer: the PDF page
  already matches the paper, so it prints at real size with nothing to scale.

!!! tip "If a label prints too big on a normal printer"
    That's the print dialog scaling a small label-roll page up to fill A4/Letter.
    Either pick the **A4/Letter sheet** layout above, or in the print dialog set
    **Scale → Actual size** (not "Fit to page"). A browser can't be forced to
    print at an exact physical size from CSS - the paper size and scale are
    dialog-controlled - which is why Danbyte bakes the size into a PDF and offers
    a sheet layout that matches office paper.

Currently wired on **devices** and **racks**; the same action drops onto any
detail page or bulk bar with one line, so more object types are easy to add.

The PDF is produced by [WeasyPrint](https://weasyprint.org/) from the same
sanitized label HTML, with the QR composited server-side. On container/bare
deploys this needs the Pango/cairo/GDK-PixBuf system libraries (baked into the
Docker image and installed by `install.sh`).

## Short id and QR links

A full UUID is long and makes for a dense QR. Every object also has a
**per-tenant human number** (`numid`, e.g. `27`) - enable it with
**Show object numbers** under [**Settings → General → Object numbers**](../reference/app-settings.md#general-object-numbers). Labels can use:

- `{{ short_id }}` - the human number, to print alongside the name. An
  object with no number yet gets its `short_hex` here instead.
- `{{ short_hex }}` - the first eight characters of the object's UUID
  (`d4d9c41c`): reads as an identifier and is unique across tenants.
- `{{ short_url }}` - a compact link, `…/l/<tenant>/<type>/<number>`, that
  resolves to the object's page.

Whichever id is on the flag finds the object again: typing the number or the
hex prefix into any list's search box matches it (a number matches `numid`
exactly, six or more hex characters match the start of the UUID), and every
list endpoint of a numbered type takes `?numid=<n>`.

The default QR now encodes `short_url` (falling back to the full URL when an
object has no number), so scanned codes are smaller. Scanning opens
`/l/<tenant>/<type>/<number>`, which looks the object up and redirects to it.

!!! info "Which tenant a scan opens"
    The short link includes the tenant, because the human number is only unique
    within a tenant. When you scan a label, Danbyte switches your active tenant
    to the one on the label (only if you're allowed to see that object - an
    unknown or forbidden code just 404s) and then opens the object. On a
    single-tenant install this is invisible; on a multi-tenant one it means a
    label always opens the right object regardless of which tenant you were in.

## Targeting device types and roles

By default a template applies to **every** object of its type. For device (and
virtual-machine) templates you can narrow that in the editor's **Applies to**
section:

- **Device types** - only devices of the chosen types offer this label.
- **Roles** - only devices/VMs with the chosen roles offer it.

Leave both empty to apply to everything. Restrictions are additive: a device
must match a named device type **and** a named role (when each is set). Because
several templates can match one device, a single device can carry **more than
one label** - the **Print label** menu lists every applicable template. The
device page filters the menu to exactly the labels that apply to that device.

## Local and global templates

With [enhanced site separation](../access/site-separation.md#local-vs-global-catalog-entries)
on, a template is **Global** or **Local - \<site\>**, shown in the list's
**Scope** column and in the **Print label** menu. A site editor creates
templates for their own site and changes only those; a global template offers
**Make a local copy** in its row menu instead of **Edit**. A local template
targets only global device types and roles or its own site's.

**Default** is per scope: a site's local default and the global default can
both exist, and a site's own default is listed first. A device's or rack's
**Print label** menu offers global templates and its site's own, each local
one with its badge. Promoting or re-homing a
template clears its default flag, so it never replaces another scope's default
by itself.

A template renders as the person printing it: a site's template never reads
more than its reader may view.

## Copy text and Excel export

For an external label printer's own software (Phoenix Contact, Weidmüller, DYMO,
…) you often want the label *text*, not a PDF. Each entry in the **Print label**
menu offers:

- **Copy text** - copies the label's rendered plain text to the clipboard (one
  label per block), ready to paste into another program.
- **Export to Excel** - downloads an `.xlsx` with one row per object: the full
  label text plus each line split into its own column, so it maps straight onto
  an import template.

Both work from a single object's page and from the **device list bulk bar** -
tick the devices you want, choose a template, and export them all at once.

## Safety

Label HTML is rendered in a **sandboxed** Jinja environment with autoescaping on,
so a field value containing markup is escaped rather than injected, and templates
can't reach code-executing attributes. The rendered HTML is then run through an
HTML sanitizer (`nh3`) that strips scripts, event handlers, and unsafe URLs from
the template author's own markup. The editor preview additionally renders inside
a scriptless `<iframe sandbox>` as defence in depth. Every object is re-checked
for your view permission before its label renders, and all queries are
tenant-scoped. The sandbox is the export templates' one, with the
[same fence](export-templates.md): a relation hands out only your tenant's
rows that you may view, and accounts, groups and the tenant show a name at
most. A field the API hides from the person printing - a contract's cost
without *view cost*, SLA credits without *view credits* - renders empty.
