---
icon: lucide/monitor-down
---

# Windows updates

See which updates a Windows host has, when it was last updated, and which hosts have a KB and which don't.

Danbyte reads the updates with the [package inventory](discovery-windows.md). It never installs any.

## See the updates of a host { #updates }

Open the device or VM, and then **Software → Updates**. The newest update is first.

![The updates of a Windows PC, with the KB, the build, the day and the source](../assets/discovery/windows-updates.png)

- A KB is a link to Microsoft's page about it.
- *Cumulative update* with a build is one that the host didn't give a KB number for.
- **Source** is *WMI* or *Registry*. An ordinary user on the host may only read the registry.
  [Let it read the rest](discovery-windows.md#give-one-account-the-right-to-ask-wmi) to get every KB number.

### No list { #no-updates }

| You see | Do this |
|---|---|
| *The account may not read the updates.* | [Give the user the right](discovery-windows.md#give-one-account-the-right-to-ask-wmi) |
| *The updates could not be read.* | Read the host again. The code below it is the error of Windows |
| *The updates are not known yet.* | Read the host again. If an Outpost reads it, update the Outpost first |
| *The last read of this host did not get them* | The list is from an earlier read. Hover the icon for the reason |

## Find hosts that are behind { #last-updated }

**OS last updated** is the day of the newest update on a host. It is on the **Overview** of the device or VM.

1. Open **Devices** or **Virtual machines**.
2. Under **OS last updated** in the filters, tick *More than 90 days ago*.
3. To see the day in the list, press **Columns** and tick **OS last updated**.

*Not known* is a host whose updates Danbyte couldn't read, and every host that isn't Windows.

## Find who has a KB { #who-has-it }

1. Open **Software & lifecycle → Windows updates**. It has every update that some host has.
2. Search for the KB, or for a build such as `26100.2033`.
3. Click it. If no host has it, press *See whether a newer update has it*.

![The hosts of one KB: installed, in a newer update, not installed and not known](../assets/discovery/windows-update-hosts.png)

| Update | Means |
|---|---|
| *Installed* | The host has it in its list |
| *In a newer update* | It isn't in the list, but the build of the host is the same or newer |
| *Not installed* | The build of the host is older |
| *Not in the host's list* | It isn't in the list, and Danbyte has no build to compare with |
| *Not known* | Danbyte couldn't read the updates, and the build doesn't say it |
| *Other Windows release* | The KB isn't for this release of Windows |

Tick *Not installed* on the left to see only those hosts, and press **Download** for a file.

!!! warning "A KB that is missing doesn't prove anything"
    Windows updates replace each other. A host without the KB can have the same fix in a newer one. The build decides,
    and Danbyte takes the build of a KB from [Microsoft's data](discovery-windows.md#getting-the-data). When Microsoft's
    data doesn't have the KB, the page says so, and hosts without it are *Not in the host's list*.

Hosts that Danbyte has never read aren't there. For what is still open on a host, use its
[vulnerabilities](vulnerabilities.md).

## Permissions

| To | You need |
|---|---|
| See updates | *view* on the device or VM, and *view* on installed software |
| See **OS last updated** | *view* on the device or VM |

Discovery must be on. Use the API: [Discovery API](../reference/api/discovery.md). How it works inside:
[Discovery: how it works](../architecture/discovery.md#updates).
