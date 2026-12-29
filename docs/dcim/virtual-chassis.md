---
icon: lucide/layers
---

# Virtual chassis (switch stacks)

A virtual chassis is a stack of switches that work as one, such as Cisco StackWise, Juniper Virtual Chassis or Aruba VSF. Each member stays a device with its own serial number and place in the
rack. Find stacks under **DCIM → Devices → Virtual chassis**.

A group of hosts for virtual machines is a [cluster](../features/clusters.md), not a virtual chassis.

![A stack of three switches with the ports of each member](../assets/racks/stack.png)

## Create a stack

1. Press **Add** and give the stack a **Name**.
2. Choose the **Topology**: **Ring** when the last member is cabled to the first, else **Chain**.
3. Save.
4. On the stack's page, press **Add member** for each switch. Check its **Position**, the member number.
5. Press **Set as master** at the master.

You need *add* on virtual chassis, and *change* on the devices.

A position is 0 to 255 and used once in a stack. You can also set the stack, position and priority on the device's own form.
{ #add-members }

## Names of ports in a stack {#position-aware-interface-names}

Member 2 of a stack has ports such as `GigabitEthernet2/0/24`. Write `{position}` in the port names of the [device type](device-catalog/components.md), and Danbyte fills in the member number:

```
GigabitEthernet{position}/0/[1-24]
```

- A switch that isn't in a stack gets 1. Write `{position:0}` for vendors that start at 0, such as Juniper.
- When a device joins or leaves a stack or gets another position, its ports are renamed. Cables and addresses stay.
- If a name is already used on the device, that port keeps its old name.

Types from a [model pack](model-packs/update.md#stack-members) have this already. When you import from the library, tick **Used in stacks**, or **Can be stacked** for a file.

## The stack's page {#the-stack-page}

| Tab | What it has |
|---|---|
| **Overview** | The members, a drawing of the stack, and the ports in use on all members |
| **Interfaces** | The ports of all members. The same is on the master's own page |
| **Monitoring** | The checks and SLAs, measured on the master's address, or else on the first member that has one {: #slas } |
| **SNMP** | One poll for the whole stack. See [Polling a stack](../features/snmp-discovery.md#polling-a-stack) {: #snmp } |

## Stack cables {#auto-connect}

Danbyte knows from the member numbers how a stack is usually cabled. It draws these cables in 3D, but doesn't count them until they are recorded. There are three ways to record them:

| Way | |
|---|---|
| **Auto-connect stack ports** on the stack's form | Danbyte makes the cables, and changes them when a member is added, removed or renumbered |
| **Record cable…** on a cable in 3D, or **Record all…** under **Cables** | Makes the drawn cables. You give the part number and length {: #record-a-derived-cable } |
| [Add a cable](cabling.md) yourself | As for any other |

- **Auto-connect** needs *change* on the stack, and *add* and *delete* on cables at the site of each member.
- A port that has another cable is skipped. A cable you change yourself is yours from then on.
- When you turn it off, only the cables that Danbyte made and you didn't change are deleted.

A port that stacks over normal data ports, as with VSF, needs **Stack port** on the interface.

### StackPower {#stackpower}

Cisco StackPower cables work the same way, with **Auto-connect StackPower ports**. The power ports must have the type **Cisco StackPower**. A ring has at most four switches, so members 1 to 4 and 5 to 8 each get their own.

On the plug, a green band may only go into a switch. In Danbyte the yellow band is the A end and the green band the B end.

## In 3D {#in-3d}

Stack cables show in a [rack](racks/elevation.md#the-rack-in-3d), in the 3D room, on the stack's page and on the page of a member, where **Stack** draws all members together.
{ #on-the-device-page }

- **Stack cables**, or **Stacks** on a device's page, has **Show**, **Ghost** and **Hide**.
- **Cables** lists each cable, such as *1/1 → 2/2*. Click a cable or its row to follow it, and press ++esc++ to stop.
  { #tracing-a-cable }
- A port with a cable that is only drawn says *derived* on its page. It doesn't count as connected.
  { #on-a-ports-page }

## Delete a stack {#deleting-a-stack}

Deleting a stack keeps its members as single devices, with their recorded cables.

Tick several stacks in the list to delete them, or to change their domain, description and tags with **Edit**.
{ #editing-several-stacks }

Use the API: [Stacks and stations API](../reference/api/stacks-and-stations.md). How it works inside: [Stacks and stations: how it works](../architecture/stacks-and-stations.md).
