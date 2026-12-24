---
icon: lucide/life-buoy
---

# Discovery: when it doesn't work

Look at the run first. **Overview** says how many hosts weren't read and why. The tab **Hosts** or **Addresses** has the
reason for each.

## What the run says {#run-statuses}

| Status | Do this |
|---|---|
| **Queued**, for long | The background workers don't listen on the queue `discovery`. See [the settings](discovery-settings.md#queue-and-timer) |
| **Running** | Wait. After 6 hours it is given up |
| **OK** | All was read, or left alone on purpose |
| **Partial** | Look at the hosts that aren't *OK* |
| **Nothing read** | Normal the first time. [See below](#nothing-read) |
| **Failed** | Read **Messages**, then the hosts |
| **Skipped** | Something changed after it was queued: the profile was turned off, lost its authorisation or is outside its window, or the user who started it lost the right |

## What a host says {#host-statuses}

| Result | Do this |
|---|---|
| **No credential** | [See below](#no-credential) |
| **Host key not accepted** | [Accept the key](discovery-credentials.md#reviewing-host-keys). If it is another than before, find out why first |
| **Login refused** | Check the username, the key on the host and the passphrase |
| **Certificate not trusted** | [See below](#certificate-not-trusted) |
| **Unreachable** | Check routing, the firewall and the port of the login. Or use an [Outpost](discovery-outposts.md) |
| **Timed out** | Raise **Per-host timeout**, or lower **Hosts at once** |
| **Unsupported** | Danbyte can't read this system. [What it can](discovery-packages.md#what-runs-on-the-host) |
| **Failed** | Read the message. For Windows, run the [script](../architecture/discovery.md#windows-script) by hand as the same user |
| **No address** | Give the host a primary address |
| **Exempt**, **Deny subnet**, **In maintenance** | It was [left alone](discovery-safety.md#what-is-left-alone) on purpose |
| **Blocked target** | The [address isn't allowed](discovery-safety.md#the-target-policy) |
| **No Outpost**, **Outpost offline**, **Outpost cannot run it** | See [Outposts](discovery-outposts.md#what-a-host-row-says) |

## Nothing read {#nothing-read}

Nobody has accepted the keys of the hosts yet. The run has collected them. Open **Host keys**,
[compare and accept them](discovery-credentials.md#reviewing-host-keys), and run again.

If it says *without a credential*, the hosts have no login.

## No credential {#no-credential}

- The host has no login of its own, and no shared login covers it. A shared login with nothing chosen covers no host.
- Its way of signing in is turned off. Point at **Transport** to see it.
- You pressed **Run now**, and may not view the login. A scheduled run would use it.
- The login has no username, or the [secret store](../access/secret-store.md) can't be read.

## Certificate not trusted {#certificate-not-trusted}

For WinRM, the host's certificate must:

- name the DNS name that the address has in Danbyte, or the IP address if it has none;
- come from a CA that the Danbyte server trusts, or that is in `DANBYTE_DISCOVERY_WINRM_CA_BUNDLE`. Restart Danbyte
  after a change;
- be in date, with its whole chain.

## Packages but no vulnerabilities {#packages-but-no-vulnerabilities}

| The tab **Packages** says | Do this |
|---|---|
| Nothing about it | Turn on [vulnerability data](vulnerabilities.md#turn-it-on) |
| *Advisory fetch queued*, *Vulnerability data is updating* | Wait |
| *… has not been fetched* | An administrator of all tenants presses **Sync now** |
| *… has not been imported* | Import the OSV file of the distribution |
| *No advisory source for …* | There is no data for it: Fedora, CentOS, Oracle Linux, SUSE Linux Enterprise and Amazon Linux |
| *OS build not matched* | See [Windows](discovery-windows.md#which-product-a-host-is) |

If all is there, the packages may simply be corrected. Debian and Ubuntu correct a fault without a new version number.

You also need *view* on installed software.

## A finding comes back {#a-finding-keeps-coming-back}

- You ignored it, but the port now shows something else.
- Accepting it was refused. The message says which permission you need.
- **Add software** comes back while no application on the host has exactly that name. Rename yours, or accept it.

## A profile doesn't run by itself {#a-profile-does-not-run-on-schedule}

Check in this order:

1. **Enabled** is on, and **Authorisation** filled in.
2. **Every** is more than 0, and it is inside the window.
3. The last run has ended.
4. Discovery is on for the installation and the tenant.
5. **Jobs → Scheduled tasks**: *Discovery profiles* has run in the last 15 minutes.

## A switch can't be changed {#a-switch-is-greyed-out}

| Switch | Why |
|---|---|
| **All tenants** | Only an administrator of all tenants can. Or `DANBYTE_DISCOVERY_ENABLED` is set on the server |
| **WinRM over HTTPS** | *Forbidden by the deployment*: `DANBYTE_DISCOVERY_WINRM_ALLOWED` is off. *Not available in this build*: point at it for the reason |
| **nmap** | [See here](service-discovery.md#the-nmap-engine) |
| Others | Only an administrator of the tenant can |
