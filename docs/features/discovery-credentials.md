---
icon: lucide/key-round
---

# Discovery: logins and host keys {#discovery-credentials-and-host-keys}

To read the packages of a host, Danbyte must sign in to it. This page says which login it uses, and how it makes sure
that the password goes to the right host. Scanning open ports needs none of this.

## Give the hosts a login {#host-credentials-and-shared-credentials}

Add an **SSH key**, an **SSH password** or a **WinRM certificate**:

- on one device or VM, under **Access → Logins**;
- or for many hosts, under **DCIM → Device access → Shared logins**. See [Logins for devices](device-access/logins.md).

Use an ordinary user without root or `sudo`. Reading the packages needs
[no more](discovery-packages.md#least-privilege). Never use root.

### Which login a host gets {#which-login-a-host-gets}

1. The host's own logins.
2. The login that the profile names under **Credential**.
3. The shared logins that cover the host, the lowest **Weight** first.

In each of these a key goes before a password, and a certificate last. At most three are tried.

After a refused *key* the next one is tried. After a refused *password* Danbyte stops, so that no account gets locked.
It only goes on if the shared login has **Try the next login if this one is refused**.

- With **Run now**, only logins that you may view are used.
- The login named in a profile goes to all hosts of the profile. To name one you need *change* on it, else it only goes
  to the hosts it covers. Danbyte asks you to [prove it's you](../access/prove-its-you.md).
- The run says which login read each host. Point at **Transport** to see what else was tried.

## Choose how it may sign in {#transports}

An administrator of the tenant turns these on and off under **Settings → Monitoring → Discovery → Host discovery**.

| Switch | Default | |
|---|---|---|
| **SSH key login** | On | |
| **SSH password login** | On | Off stops every login with a password, on Linux and Windows |
| **WinRM over HTTPS** | Off | Only for [Windows](discovery-windows.md#over-winrm) |

## Accept the host keys {#host-keys}

Another computer could answer in place of your host and collect the password. So Danbyte signs in over SSH only when
somebody has accepted the host's key for that
[address and port](../monitoring/ssh-host-keys.md#accepted-for-an-address). It looks at the key before it sends
anything.

### Check and accept {#reviewing-host-keys}

1. Press **Run now** once. Danbyte collects the keys, without signing in.
2. Open the tab **Host keys** on the profile or the run.
3. Compare each fingerprint with the one on the host: `ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub`.
4. Tick those that are the same and press **Accept N keys**. At most 500 at a time.

| Mark | Means |
|---|---|
| **Differs from accepted key** | The host shows another key than before. Find out why, then accept it on the host's own page |
| **Accepted for** an address | It was accepted for another address. Only accept it if you know that the host has moved |

You need *change* on SSH host keys, and Danbyte asks you to prove it's you.

### At a public address {#public-address}

A cloud VM often has a private address that the server can't reach, and a public one that a
[static 1:1 NAT rule](../ipam/nat.md#nat-rules) translates to it. To read it there:

1. Add the NAT rule in Danbyte: the public address outside, the VM's primary address inside.
2. Open the profile, keep **Runs on** at *Server* and turn on **Use the public address**.
3. Fill in a new [authorisation](discovery-safety.md#authorisation).
4. Press **Run now**, and accept the key under **Host keys**. If you have already accepted it for the public address, for
   example in Connect, skip this.
5. Press **Run now** again.

The results have the mark **NAT** beside a public address. Point at it to see the private one.

- Hosts without such a rule are read at their primary address, as before.
- A host with several public addresses isn't read, because Danbyte can't know which one you mean.
- A key is never accepted without checking here, also not with **Accept new host keys**.
- Only SSH is used, never WinRM.
- [Do not scan](discovery-safety.md#what-is-left-alone) and the denied prefixes count for both addresses.
- With **Run now**, only NAT rules and addresses that you may view are used.
- A scan of open ports goes to the public address too. The ports it finds are saved on that address, not on the VM.

If you don't want to open SSH to the internet, put an [Outpost](discovery-outposts.md) in the cloud network. It reads
the private address.

### Accept without checking {#accept-new-host-keys-on-first-use}

!!! danger "Not advised"
    With **Accept new host keys** in the dialog **Run now**, whatever answers first is trusted. If something sits
    between Danbyte and the host, it gets the password.

It only counts for hosts without any accepted key, only for this run, and never for scheduled runs. A host that shows
another key than the accepted one is still refused. The change log has each key that was accepted, with your name.

An administrator of the server can take the choice away for everyone with
`DANBYTE_DISCOVERY_ALLOW_FIRST_USE_KEYS=False`.

## Where the password is {#where-the-secret-lives}

In the [secret store](../access/secret-store.md). Danbyte reads it when it connects and forgets it afterwards. It is
never in the run, the log or the work that waits for an Outpost. For Outposts, see
[Discovery on an Outpost](discovery-outposts.md#credentials-on-an-outpost).
