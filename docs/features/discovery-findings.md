---
icon: lucide/list-checks
---

# Discovery: findings

A finding is something Discovery saw that you haven't recorded: a service, some software, or a link between the two. You
accept it, and Danbyte records it. Or you let Danbyte accept them for you.

## Go through the findings {#findings}

1. Open **Monitoring → Discovery → Findings**.
2. Tick the ones you want and press **Accept**. Or press **Ignore** on a row.
3. If you made a mistake, press **Undo** in the message.

What can't be accepted stays ticked, with the reason. More than 200 at a time run in the background.

Findings of one device or VM are also on its own page, on the tabs **Services** and **Software**, under
**Found, not accepted yet**.

| Finding | What accepting adds |
|---|---|
| **Add service** | A service on the device or VM, with its port |
| **Add software** | The [installed software](applications.md#installed-software) with its version. Also the application, if you don't have it |
| **Link to service** | Which service the software answers on |
| **Map to CPE** | The [product](vulnerabilities/mappings.md) of the application, for known vulnerabilities |

Reading packages gives [other findings](discovery-packages.md#what-a-read-feeds) too.

- Nothing that you recorded is changed. A version you entered stays.
- An ignored finding comes back when the port shows something else. **Show ignored** lists them.
- When a port is closed later, its service stays and says *Not seen since*.
- Software that answers on several ports isn't linked. Choose the service yourself.

## Values found for a field {#values-found-for-a-field}

A source can find a value for a field of the device or VM that is empty or says something else. The value stands beside
that field on the **Overview**, with the source and the time. Press **Accept** to record it or **Ignore** to hide it.

![The Overview of a device. The field Platform says Windows 11 26H2 found, with the buttons Accept and Ignore.](../assets/discovery/found-on-overview.png)

The edit form shows the same value under the field. Press **Use** to fill the field, then **Save changes**. If you don't
have the platform yet, press **Add and use**. The platform is added at once, the device changes when you save.

![The edit form. Under Platform it says Found: Windows 11 26H2, with the button Add and use.](../assets/discovery/found-in-form.png)

| Field | Read by | Shown when |
|---|---|---|
| **Platform** | [Reading packages](discovery-packages.md#platform-proposals) | the recorded platform doesn't fit the operating system |
| **Software version** | Reading packages, SNMP, Oxidized, virtualization | somebody entered another version |
| **Serial number** of a device | Zabbix, virtualization | the field is empty or has another number |
| **DNS name** of the primary address | The certificate on one of its ports | the field is empty |

- What you recorded stays until you press **Accept**. **Accept automatically** never changes it.
- A software version you accept is updated by its source from then on.
- An ignored value comes back when the source reads another value or the field changes.

## How sure a finding is {#how-a-product-is-named}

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
    When accepting **Set platform** makes a [shared login](device-access/logins.md#shared-credentials) cover the host,
    the row names that login first. From then on, that login can be used there.

## Permissions {#permissions}

| To | You need |
|---|---|
| See them | *view* on IP addresses. For those from packages and for a field, *view* on installed software |
| Accept or ignore a platform, software version or serial number | *change* on the host |
| Accept or ignore a DNS name | *change* on the IP address |
| Add a platform from the edit form | *add* on platforms |
| Accept or ignore a service | *add* on services, for that host |
| Accept or ignore software | *add* on installed software, and on applications if it is new |
| Accept or ignore a link | *change* on installed software |
| Accept or ignore **Map to CPE** | *change* on the application |
| Take back | *delete* on what goes |
