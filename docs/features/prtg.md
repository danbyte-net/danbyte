---
icon: lucide/monitor-dot
---

# PRTG

Danbyte reads the devices and sensors of your PRTG server and shows them on the same devices and VMs in Danbyte. PRTG's
status can raise alerts and count in an SLA. If you want, Danbyte also creates devices and sensors in PRTG.

| To | See |
|---|---|
| Decide which PRTG device belongs to which device in Danbyte | [Match and adopt devices](prtg/matching.md) |
| Read sensors, pin them, pause them or add one | [Sensors](prtg/sensors.md) |
| Get alerts from PRTG, and share acknowledgements and maintenance | [Alerts and maintenance](prtg/alerts.md) |
| Let Danbyte add devices and sensors to PRTG | [Create devices and sensors in PRTG](prtg/register.md) |
| Give PRTG the logins its sensors need | [Logins for PRTG](prtg/logins.md) |
| Clean up in PRTG when a device retires | [Delete and retire](prtg/retire.md) |
| Use the API | [PRTG API](../reference/api/prtg.md) |

Sensor settings, limits and notifications stay in PRTG. Each device and sensor in Danbyte has a link to its page there.

## What you need

- PRTG 24.1 or later. The freeware edition works too.
- PRTG 26.2.120 or later if Danbyte is to create devices and sensors.
- An API key from PRTG: **Setup → Account Settings → API Keys**.

The API key can do what its PRTG user can do. Read access is enough to show sensors. To acknowledge, pause or create,
the user needs write access to those devices.

## Connect to PRTG {#turning-it-on}

1. Turn on **Settings → Integrations → Integrations → PRTG monitoring**. It is per tenant, and **PRTG** then shows under
    *Integrations* in the menu.
2. If PRTG has an internal address, an administrator adds it under
    [**Settings → Network → Allowed internal addresses**](../reference/app-settings.md#network-allowed).
3. Open **PRTG** and add a connection: a name, the URL of the PRTG web interface and the API key.
4. Save, and press **Test connection**.
5. Press **Read now**. The devices that match are on the **Links** tab, and the others that need you on
    **Review queue**.

!!! warning "Internal addresses are blocked until you allow them"
    Most PRTG servers have one. Without step 2 the test fails. The server's own variable `DANBYTE_SSRF_ALLOWLIST` does
    the same.

PRTG comes with a self-signed certificate. Leave **Verify TLS certificate** on, and give PRTG a certificate from a CA
that the Danbyte server trusts. For your own CA, install its root on the server with `update-ca-certificates`, set
`REQUESTS_CA_BUNDLE=/etc/ssl/certs/ca-certificates.crt` in `.env` and restart Danbyte.

The API key is stored encrypted and never shown again. Leave the field empty to keep the saved key. If you change the
URL to another host, the saved key is deleted and you must enter it again.

### When the test fails {#what-the-test-reports}

| You see | It means |
|---|---|
| **Last error** | PRTG's own answer, or why it can't be reached |
| *The server's answer isn't from PRTG* | The URL opens something else |
| **Version** with *Unsupported* | PRTG is older than 24.1 |
| **Probes** and **Sensors** are 0 | The API key's user has no access to them |
| **API v2** is *Not available* | Danbyte can read, but can't create through the API. Port 1616 may be closed (1615 without TLS) |

## How often it reads {#the-status-read}

**Read every** is one minute to one hour, and two minutes unless you change it. When a read fails, the last data stays
and **Last error** says why.

To hear of a change within seconds, let PRTG [send a notification](prtg/alerts.md#push-notifications).

## Where you see it {#the-device-list}

| Page | What it shows |
|---|---|
| Device or VM, **Sensors** | [Every sensor](prtg/sensors.md) |
| Device or VM, **Checks** | A row for PRTG. Open it to see if the device is in PRTG, why, and what is planned |
| Device or VM, **Overview** | The sensors you have [pinned](prtg/sensors.md#pinned-sensors) |
| IP address, interface or service, **Sensors** | The sensors that watch it |
| The lists of devices and VMs | The **PRTG** column. It is hidden until you tick it under **Columns** |
| [Dashboard](dashboard.md#reading-the-dashboard) | A sensor's value or a list of alarms |

### The PRTG page {#the-prtg-page}

| Tab | Use it to |
|---|---|
| **Overview** | Count the sensors by status, and see and edit the connection |
| **Review queue** | Handle what [waits for you](prtg/register.md#working-the-queue) |
| **Alarms** | See every sensor that is down or degraded |
| **Sensors** | Find any sensor. **Hide paused** leaves out the paused ones |
| **Links** | See which devices are paired, and undo a pair |
| **Policies**, **Profiles** | Say [what PRTG should have](prtg/register.md) |
| **Adoption** | Say where [new devices from PRTG](prtg/matching.md#adopting-prtg-devices) are placed |

## Permissions

These permissions are in the group *Monitoring*. A user sees sensors only for devices and VMs they may view.

| Permission | Gives |
|---|---|
| *PRTG connections* | The connection, with **Test connection**, **Read now** and **Plan now** |
| *PRTG pending changes* | *change* to apply or dismiss in the review queue |
| *PRTG sensors* | *change* to acknowledge, pause, resume and add sensors |
| *PRTG device links* | *change* to pause a whole device, or to remove it from PRTG when you delete it in Danbyte |
| *PRTG sensor pins* | *change* to pin |
| *PRTG sensor overrides* | *change* to turn a planned sensor off for one device |
| *PRTG policies*, *sensor profiles*, *adoption rules*, *retirement rules*, *PRTG credentials* | The lists with those names |

How it works inside: [PRTG: how it works](../architecture/prtg.md).

---

PRTG is a trademark of Paessler GmbH. Danbyte is not affiliated with or endorsed by Paessler.
