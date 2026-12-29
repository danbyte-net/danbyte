---
icon: lucide/key-round
---

# Connect to a device

**Connect** on a device or VM takes you there: in an app on your own computer, or in a terminal in the browser.

| To | See |
|---|---|
| Save a login for a device, or one for many hosts | [Logins for devices](device-access/logins.md) |
| Save your own login that only you can use | [My logins](personal-logins.md) |
| Accept the SSH host key of a device | [SSH host keys](../monitoring/ssh-host-keys.md) |
| Use the API | [Logins and terminal API](../reference/api/logins.md) |

## Open it in an app {#connect-protocols}

Press **Connect** and choose SSH, Telnet, RDP, HTTP or HTTPS. Your computer opens the app it has for it. **Copy URL**
and **Copy SSH command** give you the text instead.

The address is the device's primary IP, else its OOB IP, else its name. If there are more, you can
[choose one](#address).

### Choose the address {#address}

A device or VM can have more than one address to connect to. Then **Connect** has a list **Address**:

| Address | What it is |
|---|---|
| **Primary IP** | Used unless you choose another one |
| **OOB IP** | The management address of a device |
| **Public IP**, **External IP** | An address outside that a [NAT rule](../ipam/nat.md#one-to-one) translates to this device or VM, such as the public address of a cloud VM |

A cloud VM can often only be reached from outside at its public IP. Choose it once. **Connect** and the terminal use it
for this device or VM from then on, in this browser.

The first time at another address, the terminal asks about the [host key](#which-machine-a-login-goes-to) again. That is
normal: a key is accepted for one address.

### Add your own button

1. Open **DCIM → Device access → Connect protocols** and add one.
2. Enter a name and the URL. It can have `{host}`, `{username}`, `{port}` and `{name}`, such as `https://{host}:8443/`.
3. Under **Applies to**, choose device types or roles. Leave it empty to show it everywhere.

A device sees the button when its type *or* its role is chosen. A VM only counts by its role. A URL that starts with a
name of your own, such as `myproto://`, works when your computer has an app for it.

## Open a terminal in the browser {#the-in-browser-ssh-terminal}

1. An administrator of all tenants turns on **Settings → Security → SSH terminal → Allow the SSH terminal**. It is off
    from the start.
2. On the device, press **Connect** and **Open web terminal**.
3. Under **Connect as**, choose a login. **Type a login** is for one time only and isn't saved.
4. The first time, compare the host key with the one of the device and press **Accept and connect**.

After that, **Connect** shows **Terminal as …** and one click is enough.

| Group in the list | What it is |
|---|---|
| **Yours** | [Your own logins](personal-logins.md) |
| **This device**, **This virtual machine** | [Logins of the device](device-access/logins.md#device-credentials), for everyone who may connect to it |
| **Shared** | [Shared logins](device-access/logins.md#shared-credentials) you may use here |

The Danbyte server makes the connection, so it must reach the device on SSH. The terminal can't go through an
[Outpost](../monitoring/outposts.md).

!!! note "What is recorded"
    The change log of the device has who connected, to which address, with which login, for how long and why it ended.
    What you type or see is never recorded.

### Several terminals {#terminal-sessions}

**Minimise** puts a terminal in the top bar, and it goes on running. Click there to bring it back. A click beside the
terminal also minimises it. Only **End session** ends it.

- They belong to the tab of your browser. If you reload the page, they come back.
- If you close the tab, they end after two minutes.
- An upgrade or restart of Danbyte ends them all.

### Which host gets your password {#which-machine-a-login-goes-to}

Another computer could answer in place of your device and collect the password. So Danbyte looks at the
[SSH host key](../monitoring/ssh-host-keys.md) first, and sends nothing until it is accepted.

| Login | Accepted here | Nobody accepted a key | Another key than the accepted one |
|---|---|---|---|
| Of the device, or shared | Connects | Someone who may change SSH host keys can accept it, for everyone | Refused |
| Your own | Asks you once | Asks you once | Refused |
| Typed | Connects | Asks you once | Refused |

A key is accepted for one address and one port. With another address or port you are asked again.

If a device was really reinstalled, accept its new key under **Access → Certificates & keys**, or **Certificates** on a
VM.

Danbyte also asks you to [prove it's you](../access/prove-its-you.md) when you accept a key with a saved login, and
about every twelve hours when you use your own.

### Limits {#terminal-limits}

An administrator of all tenants sets them under **Settings → Security → SSH terminal**. A change also counts for open
terminals, except for how many there may be.

| Setting | Default | |
|---|---:|---|
| **Terminals per user** | 5 | |
| **Terminals in total** | 50 | |
| **Close after (minutes without input)** | 30 | You are warned one minute before. **Stay connected** goes on. Output from the device doesn't count |
| **Longest time open (minutes)** | 480 | You are warned five minutes before |
| **Wait after page reload (minutes)** | 2 | At most 10. 0 ends it with the page |

A terminal also ends within seconds when you sign out, change your password or may no longer connect to the host. The
same happens when your account is deactivated, the login is deleted or the terminal is turned off.

### Forbid it on the server {#terminal-forbidden}

To make sure that nobody can turn the terminal on, not even a superuser, put `DANBYTE_TERMINAL_ALLOWED=False` in `.env`
on the Danbyte server. See [Server settings](../reference/settings.md#terminal).

### Close someone's terminal {#open-terminals}

The same settings card lists all open terminals, with the user, the host and the last input. **Close** ends one, with a
**Reason** the user sees. A tenant administrator finds those of their tenant on the **Access** tab of a
[user's page](people-pages.md).

### If it doesn't work

| You see | Do this |
|---|---|
| **Allow the SSH terminal** can't be ticked | It is [turned off on the server](#terminal-forbidden) |
| Nothing answers at the address | If there is another one, choose it under [**Address**](#address). The Danbyte server must be able to reach it |
| It never connects | The web server must send `/ws/` to the service `danbyte-ws`. The nginx file of the installer does |
| The host key has changed | Find out why first. Then accept the new key |
| The login is refused | It is tried only once, so that your account isn't locked. Correct it and connect again |

## Permissions

| To | You need |
|---|---|
| Press **Connect**, and use the terminal | *connect* on devices or virtual machines, and *view* on this one |
| Use a shared login in the terminal | *use* on shared logins |
| Accept a host key for everyone | *change* on SSH host keys |

How it works inside: [Logins and terminal: how it works](../architecture/logins.md).
