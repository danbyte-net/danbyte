---
icon: lucide/link
---

# Vulnerabilities: map your products

A mapping says which public product one of your platforms, applications or device types is. *Our "IOS-XE 17" is
`cisco:ios_xe`.* Danbyte only looks for vulnerabilities in mapped products.

You need *change* on the platform, application or device type. Mappings belong to the tenant.

## Map many at once {#suggest-mappings}

1. Open **Vulnerabilities** and press **Suggest mappings**.
2. Look through the list. It has everything in use that isn't mapped, and how many devices or installs each covers. Sure
    suggestions are ticked.
3. Choose another product where the suggestion is wrong. **Pick…** searches for one, and **Search NVD** asks NVD when
    the server gets the data.
4. Press **Create N mappings**.

The list also says how many have **no version**. Fill those in, or they never match.

## Map one {#the-picker}

Open the platform, application or device type and press **Map product** on the **Vulnerability data** card.

A mapping that says **Automatic** was made by a discovery profile. See [Map software to its product](../discovery-findings.md#map-software).

| What you map | As | Example | Compared with |
|---|---|---|---|
| Platform | A CPE of an operating system, or a package URL | `cpe:2.3:o:cisco:ios_xe` | The running version of each device and VM |
| Application | A package URL, or a CPE of an application | `pkg:pypi/django` | The version of each install |
| Device type | A CPE of hardware | `cpe:2.3:h:cisco:catalyst_9300` | Nothing. It only makes matches more exact |

For an application, the best match is filled in, with the reason, such as *Named by the scan rule OpenSSH*. Otherwise type a few words, such as `ios xe`, and choose from the list. With **SBOM identifier** you use the CPE or package URL
the object already has. A version in the name is cut off.

Afterwards the card says how it went: *41 hosts compared, 38 affected · 3 with a version Danbyte can't read*.

When it warns that *records can't be compared with this version*, an empty list isn't an all-clear. The warning says what
to do. The tab **Vulnerabilities** has the same warning.



## What matches {#how-matching-works}

A device is listed when its version is in the range the CVE names. The column **Confidence** says how sure that is:

| Confidence | Means |
|---|---|
| *Exact* | The CVE names this version |
| *Range* | The version is between the first affected and the fixed one |
| *Partial* | The CVE also depends on hardware or an operating system that you haven't mapped, or on a Linux release that isn't known |

To turn *Partial* into a sure answer, map the device type too.

### Possible vulnerabilities {#version-only}

A fourth confidence, *Version only*, means that Danbyte knows the version only from what the program says on its port,
as in `OpenSSH_8.4p1`. Debian and Ubuntu correct faults without changing that number, so a host with every update can
look vulnerable.

- These stand apart as *2 possible*, with a link. They are in no count, priority, score or message.
- Where the text names the package, as SSH on Debian and Ubuntu does (`Debian-5+deb11u7`), the distribution's own advice
  decides instead.
- The page says when the advice of that distribution isn't loaded. Until then its corrected CVEs are listed here too.
- To be sure, let Discovery [read the packages](../discovery-packages.md) of the host.
- If you enter the version yourself, it counts like any other.

### When something is missing {#not-listed}

| Reason | What to do |
|---|---|
| The version is empty, or written in a way Danbyte can't read | Write it as the maker does, such as `17.9.4a` |
| The product isn't mapped, or the mapping is off | Map it |
| NVD hasn't analysed the CVE yet | Wait. It comes with a later update |
| The Linux release isn't known | See [Linux packages](#distro-packages) |
| The Cisco IOS version is of another train | Nothing. A range in 15.2E says nothing about 15.7M |

### How versions are read {#version-schemes}

**Version scheme** is *Automatic* unless you change it.

| Scheme | Reads | Automatic for |
|---|---|---|
| **Cisco IOS XE** | `17.9.4a`. `17.09.04a` is the same | `cisco:ios_xe` |
| **Cisco IOS** | `15.2(7)E8`. Compared only in the same train | `cisco:ios` |
| **Cisco NX-OS** | `9.3(10)`, `7.0(3)I7(9)` | `cisco:nx-os` |
| **Juniper Junos** | `21.4R3-S5` | `juniper:junos` |
| **Arista EOS** | `4.28.3M` | `arista:eos` |
| **Windows build** | `10.0.26100.4652`, all four parts. Compared only in the same build | Windows |
| **Plain numbers** | `7.2.5`, `15.07`. Not `10.1.6-h3`: a maker's suffix can mean before or after | All other systems and firmware |
| **Semantic versioning** | `1.24.0`, `16.4`, `1.1.1w`, `9.3p2` | Applications with a CPE, npm, Cargo and Go |
| **Python PEP 440** | Python packages | `pypi` |
| **Debian package**, **Alpine package** | `1:2.3-4+deb12u1`, `1.2.3-r0` | `deb`, `apk`. RPM packages have their own, only in *Automatic* |
| **Exact only** | Any version with a digit. Finds only the versions a CVE names one by one | Other packages, such as Maven |

## Linux packages {#distro-packages}

Packages that [Discovery](../discovery-packages.md) reads need no mapping. Their column **Via** says *Package*.

Debian, Ubuntu, Alpine, Rocky Linux, AlmaLinux, openSUSE Leap and Red Hat correct old versions themselves. A package is
therefore compared with the advice for its own release, not with the version of the maker. Danbyte takes the release
from the host, or from the platform's name, such as *Debian 12* or *Ubuntu 22.04 LTS*.

Packages you enter by hand as installs follow the same rules:

- Without a release, only CVEs that affect all releases match. Add it to the package URL:
  `pkg:deb/debian/openssl@{version}?distro=bookworm`.
- Debian and Ubuntu name the source package, `openssl`, and not `libssl3`. Map the source, or add `&upstream=openssl` to
  the package URL.

When an application and a package on the same host are the same software, link them with
[package names](../applications.md#package-names). The package then decides, so a correction by the distribution isn't
reported as vulnerable.

## Windows hosts {#windows-hosts-microsoft-data}

Windows hosts that [Discovery](../discovery-windows.md) reads need no mapping either. If the platform is mapped all the
same, the build decides, and each CVE is listed once for a host. Danbyte compares the host's exact
build with the build in which Microsoft fixed each CVE. **Via** says *OS build*, and the CVE's page lists the KB
numbers.

The packages tab says *OS build not matched* when Danbyte doesn't know which Windows product the host is, or the last
part of its build is missing. It never guesses. See
[Which product a host is](../discovery-windows.md#which-product-a-host-is).

Get the data with **Get Microsoft updates** when the server gets it, or [import](data.md#upload-airgapped-installs)
Microsoft's files.
