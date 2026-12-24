---
icon: lucide/package-search
---

# Rules on software

A governance rule can look at what is on a host: a package or program, accepted software, a service, an open port, a Windows role
or the last update. It then
shows the hosts where something is that you don't allow, or where something is missing.

[Discovery](../discovery.md) reads the packages, programs and ports. To put a tag on those hosts instead, see
[Automatic tags](../automatic-tags.md).

## TeamViewer is not allowed

You need *add* on compliance rules, and *view* on installed software.

1. Open **Governance → Compliance** and press **Add rule**.
2. Enter a name, such as "No TeamViewer".
3. Under **Object types**, choose **Device** and **Virtual machine**.
4. Under **Must match**, choose **Package or program**, then **is not installed**.
5. Type `team` in the name and choose **TeamViewer** from the list. The list shows how many hosts have each program.
6. Look at **Preview**: it counts the hosts that fail and the hosts that are not checked.
7. Press **Create rule**.

The rule's **Results** tab lists each host with what was found, such as "TeamViewer 15.62.4, first seen 2026-12-21". Press the
text to open the host's packages.

## What you can look for

| Field | You can ask for |
|---|---|
| **Package or program** | Name, version, publisher, first seen in the last … days |
| **Software** | Name, version, application, application group |
| **Service** | Name, port, protocol, monitored or not |
| **Open port** | Port, product, version, protocol, has a service in Danbyte or not |
| **Windows role or feature** | Name, such as `Web Server (IIS)` or `Hyper-V` |
| **Last update** | How many days ago the newest Windows update was installed |

The first choice is on the row. **More** adds the others. All of them must fit the same program, service or port.

**Windows role or feature** is for Windows Server. With **If not read, all open** you name ports that count instead, on hosts
where Danbyte could not read the roles.

**Package or program** is what Danbyte read on the host. **Software** is what somebody accepted or added on the host's
**Software** tab.

### Names

- Capitals make no difference.
- `*` stands for any text: `TeamViewer*` also finds "TeamViewer Host". Without it, the whole name must be the same.
- Separate several names with a comma. One of them is enough.

## Versions

Choose how to compare beside the name, then enter a version or choose one that is installed.

| Choice | With 11 it finds | It doesn't find |
|---|---|---|
| **Version is** | 11, 11.4 | 12.0 |
| **Older than** | 10.9 | 11.0 |
| **This or older** | 11, 11.4, 10.9 | 12.0 |
| **Newer than** | 12.0 | 11.4 |
| **This or newer** | 11.0, 12.0 | 10.9 |
| **Between** 11 and 14 | 11.0, 14.7 | 15.0 |

Danbyte compares as many parts as you enter. "Older than 11.2" finds 11.1.9 and not 11.2.5. For Linux packages you can enter the
whole version, such as `3.0.2-0ubuntu1.15`. It is then compared the way the package manager does it.

Some versions are not numbers, such as "2019 SP1" or "R2". Danbyte doesn't guess: those hosts are **Not checked**.
**Version unknown** finds them.

## Not checked {#not-checked}

"Is not installed" is only true for a host that was read. The other hosts are on the **Not checked** list of the rule's
**Results** tab, with the reason, such as "Never read" or "Last read 74 days ago". They neither fail nor pass.

| Field | A host is checked when |
|---|---|
| **Package or program** | Its packages were read lately, and the login could read all programs |
| **Software** | The same, or it has software on its **Software** tab |
| **Service** | A scan of open ports reached it lately, or it has a service |
| **Open port** | A scan of those ports reached it lately |
| **Windows role or feature** | Its roles were read lately. With ports named, a scan of those ports is enough |
| **Last update** | Its updates were read lately, and at least one has a date |

"Lately" is the last 30 days. For a discovery profile that runs less often than every 15 days, it is twice its interval: a host
read every 90 days is checked for 180 days.

On Windows, Danbyte reads the programs that are installed for all users. A program that a user installed only for themselves is
not seen, and neither are apps from the Microsoft Store.

Windows Server gives the names of its roles in its own language. Choose the name from the list, and it is the one your hosts
have. A ready-made rule looks for the English names, so a server in another language is **Not checked** there.

A program that was found counts, also when the login could not read everything.

## Look for something else at the same time

Add more conditions as in every [compliance rule](checks.md#scope-and-conditions). Two examples:

- Servers need Defender: under **Only objects where**, choose **Device role** *is any of* Server. Under **Must match**, choose
  **Package or program** *is installed* `*Defender*`.
- Telnet is closed: under **Must match**, choose **Open port** *is not open* `23`.

## Who sees what

You need *view* on installed software to make a rule on packages or software, on services for services, and on IP addresses for
open ports. Without it you see which hosts fail, but not what was found on them.

Use the API: [Compliance API](../../reference/api/compliance.md#has).
