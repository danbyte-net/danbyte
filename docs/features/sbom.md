---
icon: lucide/list-tree
---

# Software bill of materials (SBOM)

An SBOM is a file that lists the software on your devices and VMs, for a customer, an auditor or a scanner. Danbyte
writes it as CycloneDX 1.6, JSON.

## Export one {#export}

| For | Press |
|---|---|
| The devices or VMs in a list, as filtered | **Import / Export → SBOM (CycloneDX)** |
| One site | **Export → SBOM** on the site's page |
| A script | [`GET /api/sbom/`](../reference/api/lifecycle.md#sbom) |

You get the devices and VMs you may view. The applications also need *view* on installed software.

## What is in it {#where-the-software-list-comes-from}

What you have recorded in Danbyte at that moment:

- each host's platform, with its software version;
- the [applications installed](applications.md#installed-software) on it.

Packages that [Discovery](discovery.md) reads are not in it, unless you made applications of them.

To record many installs, [import](../reference/api/applications.md#import-files) a file, assign an
[application group](applications.md#application-groups), or let a tool such as Ansible send them to the
[API](../reference/api/lifecycle.md#sbom-ansible).

## Fill in licences {#licences}

Enter the **License** on the application, as an [SPDX](https://spdx.org/licenses/) name such as `MIT`, `Apache-2.0` or
`(MIT OR Apache-2.0)`. All its installs get it. An install can have another, for example a commercial one. The licence
of the operating system goes on the platform.

What has no licence is counted in the file under `danbyte:unlicensed`, with its name. Look there before you hand it in.

## Make it work with a scanner {#package-urls-and-cpes}

A scanner finds a component by its package URL (*purl*) or its CPE. Enter them on the application, and on the platform
for the operating system. `{version}` and `{os_version}` are filled in for each host:

```text
pkg:deb/debian/frr@{version}?arch=amd64&distro=debian-{os_version}
cpe:2.3:a:frrouting:frrouting:{version}:*:*:*:*:*:*:*
```

- `{version}` is the version of the install, or of the operating system on a platform. `{os_version}` is the host's
  software version.
- If the version is missing, nothing is written.
- Special characters in the version are escaped for you. The rest of the text you must write escaped.
- An install can have its own value. The columns **Package URL** and **CPE** on the tab **Installed** show the result.

## Add known vulnerabilities {#vulnerabilities-vex}

While [vulnerability data](vulnerabilities.md) is on, choose **SBOM with vulnerabilities**. The file then says for each
CVE which component it affects, and what you decided in an [exception](vulnerabilities/exceptions.md) (VEX).
Vulnerabilities found by Discovery aren't in it.
