---
icon: lucide/paperclip
---

# Documents

You can add files and links to an object: a datasheet, a contract, a page in your wiki.

## Add one {#adding-a-document}

1. Open the object and its **Documents** tab. On a device it is under **Records**.
2. Press **Add file** or **Add link**.
3. Type a name, and pick a category. You can make a new one there.
4. Save.

You need *add* on documents, and *view* on the object.

| Objects with documents | |
|---|---|
| Equipment | Devices, device types, module types, racks, cabinets, power panels, power feeds |
| Places | Sites, locations |
| Network | Prefixes, IP addresses, aggregates, VLANs, VRFs, circuits, providers, provider networks |
| Virtualization | Clusters, virtual machines |
| Organization | Tenants, contacts, support contracts |

!!! tip
    Add a manual to the **device type**. Every device of that type then shows it.

- **New version**: add the new document and mark which one it supersedes. The old one stays, behind *show older*.
- **Links** are tried once a day. One that doesn't work gets a **broken** mark.

## Which files {#file-types}

At most 50 MB each.

| Kind | Endings |
|---|---|
| Text and office | `pdf txt text csv md rst log json yaml yml rtf doc docx xls xlsx ppt pptx odt ods odp` |
| Pictures | `png jpg jpeg gif webp bmp tiff` |
| Archives | `zip tar gz tgz 7z` |
| Configuration | `lcf cfg conf cnf rsc ini xml toml` |
| Captures and drawings | `pcap pcapng vsd vsdx drawio` |
| Mail | `eml msg` |
| Certificates | `crt cer pem` |

A tenant administrator can allow at most 50 more under
[**Settings → General → Document file types**](../reference/app-settings.md#general-file-types). Programs, scripts and web pages, such as `exe`, `ps1`, `js`, `html` and
`svg`, are never allowed.

!!! warning "No private keys"
    A certificate file with a private key in it is refused. Everyone who can view the object can read its documents. Use
    [certificates](../monitoring/certificates.md) for keys.

## Who sees them {#access-safety}

Who can view the object can view its documents. A file can only be downloaded by someone who is signed in. A link must lead to a public address.
