---
icon: lucide/paperclip
---

# Documents

Attach **documents** to any object - a device, rack, site, circuit, prefix, or
any other record. A document is either an **uploaded file** (a datasheet, a
contract, a router configuration) or an **external link** (a wiki page, a vendor
portal). Both live together on the object's **Documents** tab, whose count
shows how many are attached.

On a **device**, the Documents tab also holds the device's
[images](../dcim/devices.md#images), in their own section above the documents;
the tab's count covers both. Racks, cabinets, rooms, sites and locations keep
their image gallery on the Overview.

## Where the Documents tab is

| Area | Objects |
| --- | --- |
| DCIM | devices, device types, module types, racks, cabinets, sites, locations |
| Power | power panels, power feeds |
| Circuits | circuits, providers, provider networks |
| IPAM | prefixes, IP addresses, aggregates, VLANs, VRFs |
| Virtualization | clusters, virtual machines |
| Organization | tenants, contacts, support contracts |

The API takes a document on any object type under permissions
(`object_type` as an `app.model` label such as `api.circuit`, or the bare
type such as `circuit`); the table lists the pages that show the tab.

## Adding a document

On an object's detail page, open the **Documents** tab:

- **Add file** - upload a file with a name, an optional description, and a
  category. A file may be up to 50 MB and must be one of the
  [allowed file types](#file-types).
- **Add link** - record an external URL instead of a file. The URL is validated
  when you save (it must resolve to a public address - internal/loopback URLs are
  refused), and a background check flags it if it later goes dead.

## File types

Uploads are checked against an allow-list by their extension. Built in:

| Kind | Extensions |
| --- | --- |
| Documents and text | `pdf` `txt` `text` `csv` `md` `rst` `log` `json` `yaml` `yml` `rtf` `doc` `docx` `xls` `xlsx` `ppt` `pptx` `odt` `ods` `odp` |
| Images | `png` `jpg` `jpeg` `gif` `webp` `bmp` `tiff` |
| Archives | `zip` `tar` `gz` `tgz` `7z` |
| Configuration | `lcf` (LANCOM) `cfg` `conf` `cnf` `rsc` (MikroTik) `ini` `xml` `toml` |
| Packet captures | `pcap` `pcapng` |
| Diagrams | `vsd` `vsdx` `drawio` |
| Mail | `eml` `msg` |
| Certificates | `crt` `cer` `pem` |

**Certificates are public certificates only.** A `crt`, `cer` or `pem` file that
holds a private key (`-----BEGIN … PRIVATE KEY-----`) is refused, and key
stores (`key`, `p12`, `pfx`, `jks`) are not built in: a document is readable
by everyone who can view its object, which is the wrong place for a key.

A tenant admin can allow more under **Settings → General → Document file types** (`document_extra_extensions` on the tenant settings, a list of
lowercase letters and digits, at most 50). Some types are **never allowed**,
listed there or not, because an operating system, a shell, an interpreter or a
browser runs them: executables and installers (`exe`, `dll`, `msi`, `com`,
`scr`, `apk`, `dmg`, `deb`, `rpm`, …), scripts (`bat`, `cmd`, `ps1`, `sh`,
`js`, `vbs`, `py`, `php`, `jar`, …) and web pages (`html`, `htm`, `svg`,
`xhtml`, `mht`, …). The full lists live in `api/document_files.py`.

Every download is an attachment the browser saves, never a page it opens: it
carries `X-Content-Type-Options: nosniff` and a sandboxing
`Content-Security-Policy`, and only PDFs, images and plain text keep their own
content type - everything else is served as `application/octet-stream`.

## Device-type documents carry to every device

A document attached to a **device type** (its own Documents tab) shows up
read-only on every device of that type, under **From device type** - attach a
hardware manual or datasheet once and every unit carries it. Editing or
superseding it happens on the type.

## Categories

Group documents with your own **categories** (e.g. *Runbook*, *Warranty*,
*Diagram*). Categories are an editable catalog - create them inline from the
add/edit dialog. There are no built-in categories; you define the vocabulary
that fits your organization.

A [model pack](../dcim/model-packs/format.md#meta) that links vendor documents to a
device or module type creates the categories those links need (*Datasheet*, *Install
guide*, *EoL notice*, …) the first time one is needed, or uses yours of the
same name. They are ordinary categories: rename or delete them as you like.
The same goes for the vendor links a device-type library file carries in its
`comments`: importing a device or module type turns them into link documents
([Vendor links in comments](../dcim/device-catalog/import.md#importing-from-the-netbox-devicetype-library)),
and `manage.py description_links` does it for types imported before.

## Versioning

When a document is replaced, add the new version and mark it as **superseding**
the old one. The list shows the current version; older versions fold away behind
a *show older* toggle, so the history stays without cluttering the view.

## Dead-link checking

External links are re-checked on a daily schedule. A link that stops responding
(or starts returning an error) is flagged with a **broken** badge and the time
it was last checked, so stale references surface on their own instead of rotting
silently. The check fetches through Danbyte's outbound guard, so it can't be used
to probe internal addresses.

## Access & safety

- Documents are **tenant-scoped** and follow the object they're attached to:
  you can only attach a document to - or see, rename, replace or delete a
  document on - an object you're allowed to view. A site-limited grant limits
  documents to its sites whether enhanced site separation is on or off. The
  object must belong to the active tenant, superusers included.
- Uploaded files are served through an **authenticated download** endpoint, not a
  public media URL, so a file can't be pulled by guessing its address.
- Managing documents needs the **Documents** permission (view / add / change /
  delete), grantable like any other object type.
- Every create, change, and delete is recorded in the [change log](change-log.md).

## Related

- [Journals](journals.md) - free-text notes on an object (documents are files and
  links; journals are prose).
- [Permissions & access](permissions.md) - grant the Documents permission.
