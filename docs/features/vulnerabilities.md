---
icon: lucide/shield-alert
---

# Known vulnerabilities

Danbyte can show which devices, VMs and applications run software with known vulnerabilities (CVE). It keeps a copy of
the public data and compares it with your versions on your own server. Your inventory is never sent out.

| To | See |
|---|---|
| Choose where the data comes from | [Get the data](vulnerabilities/data.md) |
| Say which product a platform or application is | [Map your products](vulnerabilities/mappings.md) |
| Find out why something is or isn't listed | [What matches](vulnerabilities/mappings.md#how-matching-works) |
| Accept a risk, or mark that a CVE doesn't apply | [Exceptions](vulnerabilities/exceptions.md) |
| Use the API | [Vulnerabilities API](../reference/api/vulnerabilities.md) |

## Turn it on {#turn-it-on}

It is off from the start. Steps 1 to 3 need an administrator of all tenants.

1. Open **Settings → Vulnerabilities & lifecycle → Vulnerability data** and turn on **Enabled**.
2. Choose the **Source**: [the server, your browser or files](vulnerabilities/data.md).
3. Save.
4. Open **Software & lifecycle → Vulnerabilities** and press **Suggest mappings**. Tick the products that are right and
    press **Create N mappings**.
5. Get the data: **Refresh now** for the server, **Sync in this browser**, or **Import file**.

The order matters. Danbyte only keeps vulnerabilities for products you have mapped, so a file you import before step 4
leaves nothing.

Each device needs its running version filled in. A device without a version never matches. [Discovery](discovery.md) can
read the packages of Linux hosts and the build of Windows hosts, and these need no mapping.

## Where you see it {#where-it-shows}

| Page | What it shows |
|---|---|
| **Vulnerabilities** in the menu | Everything in the tenant |
| Device, VM, platform or application, **Vulnerabilities** | What affects this one. A badge beside the name of a device or VM has the worst severity and score |
| The lists of devices and VMs | The columns **Vulnerabilities** and **CVE score**, and a filter for the worst priority |
| [Dashboard](dashboard.md) | The counts, in a widget |

You see a vulnerability when you may view the device or VM. For those found through an application or a package, you
also need *view* on installed software.

### The Vulnerabilities page {#the-vulnerabilities-page}

![The Vulnerabilities page: four CVEs with priority, severity, CVSS, KEV, EPSS and the number of devices](../assets/monitoring/vulnerabilities.png)

| View | One row for |
|---|---|
| **Records** | Each CVE, with how many devices, VMs and installs it affects |
| **By object** | Each CVE on each device or VM |
| **Exceptions** | Each [exception](vulnerabilities/exceptions.md) |

Filter on the left by priority, severity, site or platform. **Download** has all rows that match the filter, not only
the page you see.

Click a CVE for its description, score and references, and the versions that fix it. Its **Affected** tab lists the
hosts. Tick **Resolved** there for those that have been fixed.

### History {#match-history}

When you change the version to one that isn't affected, the row becomes *Resolved*. Resolved rows are deleted after 365
days. If the old version comes back, a new row is made.

A change of version, platform or application shows within about two minutes.

## Priority {#priority}

The priority says what to patch first. It uses three public figures:

| Figure | What it is |
|---|---|
| CVSS | How bad the vulnerability is, 0 to 10 |
| EPSS | How likely it is to be used in an attack in the next 30 days. 94 % in the lists is 0.94 in the settings |
| KEV | CISA's list of vulnerabilities that are used in attacks now |

| Priority | When |
|---|---|
| **Fix first** | It is in KEV, or EPSS is 0.5 or more and CVSS 9.0 or more |
| **High** | CVSS is 9.0 or more, or CVSS is 7.0 or more and EPSS 0.1 or more |
| **Medium** | CVSS is 4.0 or more |
| **Low** | All others. Without a score its severity counts, and without a severity it is low |

A tenant administrator can change the limits under
[**Settings → Vulnerabilities & lifecycle → Vulnerability priority**](../reference/app-settings.md#lifecycle-priority).

## Get a message {#notifications}

New vulnerabilities are sent to the tenant's [notification channels](../monitoring/notifications.md), in one message.
Each is told only once. A tenant administrator chooses which under
**Settings → Vulnerabilities & lifecycle → Vulnerability notifications**:

- **Fix first**: the priority is Fix first.
- **Critical CVSS**: the score is 9.0 or more.
- **CISA KEV**: it is in KEV, also when CISA adds it later.

Those that are only [possible](vulnerabilities/mappings.md#version-only) are never sent.

## Use it in compliance {#compliance-rule}

The check **Known vulnerabilities** in [compliance](compliance.md) fails a device or VM that has an open vulnerability.
You choose which count: those in KEV, those with priority Fix first, those with High or worse, or from a CVSS score.
Those with an exception don't count, and those that are only [possible](vulnerabilities/mappings.md#version-only) only if
you tick **Also possible ones**.

How it works inside: [Vulnerabilities: how it works](../architecture/vulnerabilities.md).
