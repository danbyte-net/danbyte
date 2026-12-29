---
icon: lucide/key-round
---

# SSH host keys

Each SSH server has a host key that proves which one it is. Danbyte keeps the key you accepted for each device and VM.
It sends a saved password only to a host that shows that key, and warns you when a device shows another.

Only public keys are stored. A private key is refused.

## Accept a key {#in-the-ui}

1. Open the device's **Access → Certificates & keys** tab, or **Certificates** on a VM or an IP address.
2. Under **SSH host keys**, look at the key that was seen.
3. Compare its fingerprint with the one on the device itself. On Linux,
    `ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub` prints it.
4. Press **Accept**.

A key shows up there when an SSH check, Discovery or the terminal has seen it. To add one before that, press
**Add host key** and paste the public key, a line such as `ssh-ed25519 AAAA… host`.

For many hosts at once, see [Discovery](../features/discovery-credentials.md#reviewing-host-keys).

## Where an accepted key counts {#accepted-for-an-address}

For one address and port: the primary address (else the OOB address of a device), on port 22 and the ports of its SSH
logins. When the host gets another address, the key says **Not where it is now**. Accept it again there.

If you [choose another address](../features/device-access.md#address) in the terminal, the key is accepted for that one when
you connect.

Until then no saved login goes to it: not from the terminal, from Discovery or from an SSH check.

## When the key changes {#observation-and-drift}

If a device shows a key that nobody accepted, you get an [alert](alerts.md), and the tab says **Host key drift**. The
device may have been reinstalled. Or another computer answers in its place.

Find out which before you press **Accept**. Then the alert closes. VMs raise no such alert.

### SSH checks that wait {#ssh-checks}

An SSH check with a login signs in only where the key is accepted. Elsewhere it is *Degraded* and says why. A check
without a login needs no key.

An [Outpost](outposts.md) must run version 0.22 or later to compare the key itself. An older one signs in to whatever
answers at an address where a key was accepted.

## Permissions

| To | You need |
|---|---|
| Add the first key of a host that nothing signs in to | *add* on SSH host keys |
| Add another key, accept one that was seen, or accept one for a new address | *change* on SSH host keys |

If a saved login could go to the host, Danbyte also asks you to [prove it's you](../access/prove-its-you.md). For the
next 30 minutes you can then accept other keys without being asked. An API token must be allowed to read stored secrets,
also to delete a key.

!!! warning "This is as strong as reading the passwords"
    Whoever may change both addresses and host keys can send the logins kept for a host to a computer of their own. Only
    give *change* on SSH host keys to users who may know those logins. Each accepted key is in the change log.

Use the API: [Logins and terminal API](../reference/api/logins.md#ssh-host-keys).
