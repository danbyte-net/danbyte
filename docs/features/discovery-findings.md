---
icon: lucide/list-checks
---

# Discovery: findings

A finding is something Discovery saw that you haven't recorded: a service, some software, or a link between the two. You
accept it, and Danbyte records it. Or you let Danbyte accept them for you.

## Go through the findings {#findings}

1. Open **Monitoring → Discovery → Findings**.
2. Tick the ones you want and press **Accept**. Or press **Ignore** on a row.
   For all pages, tick the box at the top, then press **Select all**.
3. If you made a mistake, press **Undo** in the message.

What can't be accepted stays ticked, with the reason. More than 200 at a time run in the background.

Findings of one device or VM are also on its own page, on the tabs **Services** and **Software**, under
**Found, not accepted yet**.

The tab **Findings** of a profile or a run only has its own. A line there says how many more there are, with a link to
all of them.

To set a platform on many hosts at once, choose the platform under **Platform** in the filters. The page of a platform
also says on how many more hosts it was found. **Review** opens those.

| Finding | What accepting adds |
|---|---|
| **Add service** | A service on the device or VM, with its port |
| **Add software** | The [installed software](applications.md#installed-software) with its version. Also the application, if you don't have it |
| **Link to service** | One more service the software answers on |
| **Map to CPE** | The [product](vulnerabilities/mappings.md) of the application, for known vulnerabilities |
| **Set end-of-life product** | The [end-of-life product](end-of-life-data.md#map-an-application) of an application that has none |

Reading packages gives [other findings](discovery-packages.md#what-a-read-feeds) too.

- Nothing that you recorded is changed. A version you entered stays.
- A device or VM that runs an [Outpost](../monitoring/outposts.md#installed-software) is found too, without a scan.
- **Set end-of-life product** is one finding for the application, on however many hosts it is. It only comes when the
  name fits one product.
- An ignored finding comes back when the port shows something else. **Show ignored** lists them.
- When a port is closed later, its service stays and says *Not seen since*.
- Danbyte itself is found too, with its version, also behind a proxy such as nginx.
- Software that answers on several ports, such as nginx on 80 and 443, is linked to the service of each.

### How sure it is {#how-a-product-is-named}

| Confidence | Means |
|---|---|
| High | The host named the product and its version |
| Medium | Only the product, or only the protocol |
| Low | A guess from the port number |

A version from an open port says little about vulnerabilities on Linux. See
[Version only](vulnerabilities/mappings.md#version-only).

## Accept automatically {#accept-automatically}

Set **Accept automatically** in the profile, or **Accept findings automatically** for all profiles, under
**Settings → Monitoring → Discovery → Host discovery**. It is off from the start.

| Choice | Accepts |
|---|---|
| **Off** | Nothing |
| **High** | What named its product and version |
| **High and medium** | Also what named no version |
| **All** | Also guesses from the port number. Port 53 is then recorded as `domain`, whatever answers there |

It only adds services, software, applications of known packages, and links between them. It never sets a platform,
accepts a host key, or adds a device or VM. What somebody ignored, took back or deleted isn't added again.

!!! note "It uses the rights of who authorised the profile"
    What that user may not add waits for somebody else. If you let it accept more, the profile needs a new
    [authorisation](discovery-safety.md#authorisation). Until then it goes on as before.

The run says how many it accepted. The change log says *Accepted by discovery profile …, authorised by …*.

### Map software to its product {#map-software}

Software is only checked for [vulnerabilities](vulnerabilities/mappings.md) when its application is mapped to a product. **Map software to its product**, beside **Accept automatically**, does that too:

| Choice | Maps |
|---|---|
| **Off** | Nothing |
| **When the source names the product** | What the scan rule, or the application's own package URL or CPE, names. The default |
| **Also by name, with one clear match** | Also by the name of the application, when nothing else comes near |

It works only while findings are accepted automatically. A mapping it made says **Automatic**, and you can [take it back](#take-back-what-was-accepted). One that somebody made, turned off or ignored is never changed. Where the sources don't agree, it is left to you.

Unless it is **Off**, it also sets the [end-of-life product](end-of-life-data.md#map-an-application) of applications on
the hosts of the run, when the name fits one product. It leaves an application alone when somebody chose, removed, took
back or ignored its product.

The user who authorised the profile needs *change* on applications.

## Values beside a field {#found-values}

When a source reads another value than the one that is recorded, it stands beside the field on the **Overview**. Press **Accept** to record it, or **Ignore** to hide it until something changes.

![Beside Platform it says that Windows 11 26H2 was found, with Accept and Ignore](../assets/discovery/platform-found.png){ width="560" }

It is in the edit form too. **Use** fills in the field, and **Add and use** makes the platform first if you don't have it.

![Under Platform in the form: Found Windows 11 26H2, Add and use](../assets/discovery/platform-found-form.png){ width="506" }

| Field | Read by | Shown when |
|---|---|---|
| Platform | Installed software | Yours doesn't fit the system |
| Software version | Installed software, SNMP, Oxidized, hypervisors | You typed another one |
| Serial number of a device | Zabbix, hypervisors | It is empty or another one |
| DNS name of the primary address | The certificate on one of its ports | It is empty |

After you accept a software version, it follows its source by itself. These values are never accepted automatically.

## Take back {#take-back-what-was-accepted}

**Accepted**, beside **To review**, lists all that was accepted, by users and by profiles. On the page of a run you find
those of that run. Tick them and press **Take back**. What was added is deleted, and the findings are ignored.

What somebody has changed since, or uses elsewhere, stays.

## An address without a device {#an-address-without-a-device-or-vm}

A scan also finds services on addresses that no device or VM has. You can accept a service there, but not software.
Under *Found on* in the filters you find them.

**Add as** on such a finding, or on the address, makes a device or a VM of it. The form has the name from DNS or a
certificate and the site filled in. The services then move to it. A scan never makes a device by itself.

!!! warning "A platform can bring a login"
    When accepting **Set platform** makes a [shared login](device-access/logins.md#shared-credentials) cover hosts,
    Danbyte asks first. It names each login once, with the number of hosts. From then on, the login can be used there.

## Permissions {#permissions}

| To | You need |
|---|---|
| See them | *view* on IP addresses. For those from packages, *view* on installed software |
| Accept a platform, software version or serial number | *change* on the host. *Add* on platforms to make one |
| Accept a DNS name | *change* on the address |
| Accept or ignore a service | *add* on services, for that host |
| Accept or ignore software | *add* on installed software, and on applications if it is new |
| Accept or ignore a link | *change* on installed software |
| Accept or ignore **Map to CPE** or **Set end-of-life product** | *change* on the application |
| Take back | *delete* on what goes |
