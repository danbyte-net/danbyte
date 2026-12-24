---
icon: lucide/key-round
---

# PRTG: logins

SNMP, WMI, SSH, VMware and Proxmox sensors need a login in PRTG. You can set it in PRTG yourself, or let Danbyte send
it.

!!! warning "PRTG shows an SNMP community in readable text"
    Users of PRTG who may see the device's settings can read it there, through PRTG's API v2. Use a community that can
    only read. Passwords are hidden, but only send logins to a PRTG you trust, over HTTPS and with **Verify TLS
    certificate** on.

## Send what the device has in Danbyte {#credentials}

Turn on **Send credentials** on the connection. A device Danbyte creates then gets the SNMP profile and the
**Windows login** it has in Danbyte. Devices that already are in PRTG get nothing.

## Choose where a login goes {#where-credentials-go}

A sensor in PRTG uses the login of its device, or of a group above it. In a sensor profile, **Credentials in PRTG** says
where Danbyte puts each one. It shows when the profile has been saved.

| Choice | What happens |
|---|---|
| **Inherit** | Nothing is sent. Danbyte tells you if no group above the device has the login |
| **Set on the group** | The login you pick is written on the group of the device, also when you made that group yourself |
| **Set on the device** | It is written on the device that Danbyte creates. If you pick none, the device's own login is used |

A policy can choose something else than its profile.

Add the logins under **Credentials** on the **Profiles** tab: **Proxmox API token**, **VMware**, **Windows login** or
**SSH**. SNMP comes from an [SNMP profile](../snmp-discovery.md).

- Proxmox sensors only take an API token, with the user, realm, token ID and token secret. A password doesn't work.
- Passwords and keys are stored encrypted and never shown again. The review queue, the journal and the change log only
  have their names.
- A login that a profile or policy uses can't be deleted.

## Who may send logins {#who-may-send-logins}

To turn on **Send credentials**, or to choose **Set on the group** or **Set on the device**, you need *reveal* on device
credentials, SNMP profiles and PRTG credentials. Danbyte also asks you to
[prove it's you](../../access/prove-its-you.md).

!!! warning "A changed connection stops sending logins"
    Danbyte stops sending logins when somebody without these rights changes the connection's address or API key, or
    turns off the certificate check. The same goes for an API token that may not read stored secrets. The change itself
    is saved.

    The connection then says *Saved logins are not sent because the address or key changed*, with the new address. Check
    that the address is your PRTG before you press **Send logins to the new address**. The same permissions are needed
    for that.
