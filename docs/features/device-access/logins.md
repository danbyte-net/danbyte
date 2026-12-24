---
icon: lucide/lock-keyhole
---

# Logins for devices

Danbyte can keep logins for devices and VMs. The terminal, [Discovery](../discovery-credentials.md) and PRTG use them.
There are two kinds for everyone, and [your own](../personal-logins.md).

An administrator must turn on a [secret store](../../access/secret-store.md) first.

## For one device {#device-credentials}

1. Open the device or VM and go to **Access → Logins**.
2. Under **This device**, press **Add login**. Choose the **Kind** and enter the username and the password or key.

| Kind | Used by |
|---|---|
| **SSH password**, **SSH key** | The terminal and Discovery. They need a username |
| **WinRM certificate** | [Discovery of Windows](../discovery-windows.md#over-winrm) |
| **Windows login**, **Proxmox API token**, **VMware login** | [PRTG](../prtg/logins.md) |
| **HTTPS login** | You, to look it up |

For Windows, write the username as `DOMAIN\user`. For Proxmox, write `user@realm!tokenid`, with the token's secret as
the password.

### A secret you keep in Vault yourself {#external}

Turn off **Kept by Danbyte** and enter the **Path**. Danbyte then only reads it, and never changes or deletes it. Only
an administrator of all tenants can do this, because all tenants use the same Vault token.

A path in Danbyte's own folders is refused, and so is one with `..` in it.

## For many hosts {#shared-credentials}

A shared login is, for example, the account *ops* on every Linux server at one site.

1. Open **DCIM → Device access → Shared logins** and add one.
2. Enter the login.
3. Under **Hosts**, pick devices and VMs one by one, or fill in **And all hosts that match**: roles, device types,
    platforms, sites and tags.
4. Look at the number of hosts below. Click it for their names.
5. Save. Danbyte asks you to [prove it's you](../../access/prove-its-you.md).

![The hosts of a shared login: a platform is chosen, and the number of hosts it covers is below](../../assets/monitoring/shared-login.png){ width="570" }

A host must match every list you fill in, and one value in each is enough. A device type never matches a VM. With
nothing chosen the login is used nowhere. **All hosts** uses it everywhere.

### Add one to a host {#machines-given-one-by-one}

On the host's **Logins** tab, press **Use a shared login**. For many, tick them in the list of devices or VMs and press
**Set login**.

**Stop using here** takes it away again. Under each shared login you see why the host has it: **Set on this device**, or
the rule.

### Where a shared login is used {#shared-login-page}

Click its name. **Hosts** lists where it is used, why, whether the SSH host key is accepted, and when it was last used.
**Who can use it** is for administrators.

You only see hosts you may view. The page says how many others there are.

### When several fit {#which-login-a-host-gets}

Discovery tries the host's own logins first, then the shared ones, the lowest **Weight** first. It tries at most three.
After a refused password it goes on only when that shared login has **Try the next login if this one is refused**.

!!! warning "Wrong passwords can lock an account"
    Several refused logins in a row can lock the account on the host or in your directory. Leave that box off unless you
    need it.

## See a password {#reveal}

Press the eye on the login's row. You need *reveal*, and Danbyte asks you to prove it's you. The change log of the login
and of the device says that you saw it.

The password is never in a list, an export or the answer of the API.

## Permissions

| Permission | Device logins | Shared logins |
|---|---|---|
| *view* | See name and username | The same |
| *change* | Edit it. This doesn't show the password | Edit it. To add a host, you also need *change* on the host |
| *reveal* | See the password or key | The same |
| *use* | | Sign in with it in the terminal, without seeing it |

No built-in role has *reveal* or *use* on shared logins. A user who is limited to some sites sees only shared logins for
those sites, must choose one of them when adding one, and can't use **All hosts**.
