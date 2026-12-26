---
icon: lucide/move-right
---

# Application flows

A flow says which traffic an [application](applications.md) needs, such as *web servers to the database on TCP 5432*. It
is documentation. Danbyte sends nothing to a firewall.

## Add a flow {#the-flow}

1. Open the application, go to **Flows** and press **Add flow**.
2. Give it a name.
3. Choose the **Source** and the **Destination**. Each is an address, a range, a prefix or **Any**.
4. Choose the **Protocol** and enter the **Ports**, such as `80, 443` or `8000-8100`. Empty means all ports.
5. Choose the direction and the **Status**: **Active**, **Planned** or **Retired**.

Devices, VMs, addresses and prefixes have a tab **Flows** with all flows that touch them.

If you delete an address, range or prefix, its flows are deleted too.

## Let Danbyte write the flows {#requirements}

With a requirement you say it once, without addresses: *the hosts of WMS client talk to the hosts of Broker on TCP
5672*. Danbyte makes a flow for each pair of hosts. When you install the application on another host, its flows are
added. When you remove it, they go.

1. Open the application, go to **Requirements** and add one.
2. Choose the ends. At least one is **This application**. The other can be **Hosts of application**, an address, a
    range, a prefix or **Any**.
3. Enter protocol and ports.
4. Look at the number of flows it will make, and save.

Under **More**:

| Field | |
|---|---|
| **Address** | Which address of a host: its primary one, that of its service, those with a role, or all |
| **Family** | Only IPv4, only IPv6, or both |
| **Pairing** | **Every host** with every other, or only at the **Same site** |

| State | Means |
|---|---|
| *Resolved* | All flows are there |
| *Partial* | Some hosts have no address that fits. Click the row to see which |
| *Unresolved* | The other application isn't installed anywhere, or there are too many flows |
| *Idle* | This application isn't installed anywhere yet |

You are warned above 500 flows, and above 5,000 it isn't done. The administrator of the server can change both with
`FLOW_REQUIREMENT_WARN_PAIRS` and `FLOW_REQUIREMENT_MAX_PAIRS`.

### Change a generated flow {#generated-flows}

The column **Origin** says **Generated** for these flows.

| To | Do this |
|---|---|
| Change its ports, protocol, direction, status or service | Edit it. It is then marked **Edited**, and the requirement leaves that field alone. **Follow requirement** undoes it |
| Change its ends or its name | Press **Detach** first. It is then an ordinary flow |
| Leave one pair out | Delete the flow. **Restore** on the requirement brings it back |

An edited flow stays when the requirement no longer needs it, as an ordinary flow with a note in its journal.

## Draw it {#application-map}

**Maps → Application map** shows your applications and where they run. Press **Tree** or **Flows** at the top:

| View | Shows |
|---|---|
| **Tree** | The applications under their parents, and the hosts they run on |
| **Flows** | Who talks to whom, with protocol and ports on each line |

![The application map: three applications in a tree with the hosts they run on](../assets/monitoring/application-map.png)

- Point at a card to see only what belongs to it. Click it for its details.
- In **Tree**, **Hosts** puts the hosts in one row, a copy under each application, or leaves them out.
- Drag a card to move it. **Copy link** shares the map as you have it, and **Reset layout** puts the cards back.
- Press ++h++ with the pointer on a card to hide it. **Objects** brings it back.
- **Export** writes PNG, SVG, PDF or draw.io.

The tab **Diagram** on an application is the same map for this one only.

## Permissions {#permissions}

| To | You need |
|---|---|
| Add and change flows | **Application flows**. A flow belongs to the site of its first end that has one |
| Add and change requirements | **Application flow requirements**, for the whole tenant |

A user limited to some sites sees *Hidden* in place of an address, host or name they may not view. Such a flow is not
found by those words, and its name is hidden in exports and in the change log too.

!!! note "A requirement can reach other sites"
    When a user installs an application at their site, a requirement can make flows to hosts at another site. The change
    log has the name of that user.
