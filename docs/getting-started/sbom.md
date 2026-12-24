---
icon: lucide/package-search
---

# Danbyte's SBOM

A list of the software that Danbyte itself is made of (a *software bill of materials*): each Python and npm package with version, licence and supplier. Use it to check licences or to feed a vulnerability scanner. For a list of what
runs on your devices, see [SBOM](../features/sbom.md).

| Where | What |
|---|---|
| Danbyte | **Settings → Updates → Versions → Download SBOM**. Needs an administrator of the installation |
| The [release](https://github.com/danbyte-net/danbyte/releases) | `danbyte-<version>.cdx.json` |
| The bundle and the server | `sbom.cdx.json` |
| The image `danbyte-app` | `/app/sbom.cdx.json` |

It is [CycloneDX](https://cyclonedx.org/) 1.6 in JSON. It doesn't list PostgreSQL, Redis, nginx, the operating system, or Python and Node themselves. When a package declares no licence, that field is empty.

An installation from source has none until you make it with `make sbom`. The button is hidden until then.

How it works inside: [Releases](../architecture/releases.md#sbom).
