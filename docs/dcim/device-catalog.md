---
icon: lucide/box
---

# Device catalog

The catalog has the models, roles and operating systems you choose from when you add a device. You describe a model once, and every device of
that model gets its height, ports and photo. The catalog is empty until you fill it. Find it under **DCIM → Devices → Device types**.

| | Says | Example |
|---|---|---|
| **Manufacturer** | Who makes it | Cisco, Dell |
| **Device type** | Which model it is | Catalyst 9300-48P |
| **Module type** | Which card or power supply goes in it | C9300-NM-8X |
| **Device role** | What it does in your network | Access switch, firewall |
| **Platform** | Which operating system it runs | IOS-XE, Debian 13 |

| To | See |
|---|---|
| Get models from the library, or share your own | [Import and share](device-catalog/import.md) |
| Say which ports and parts a model has | [Ports and parts of a type](device-catalog/components.md) |
| Add line cards, power supplies and cassettes | [Modules](device-catalog/modules.md) |
| Make the panel look like the real one | [Photos and panels](device-catalog/panel.md) |
| Add a 3D model | [3D models](device-catalog/3d.md) |
| Use the API | [Device catalog API](../reference/api/device-catalog.md) |

## Add a device type {#device-types}

Most models are in the library, with their ports and photos. Look there first: press **Import from library** on the **Device types** page. See
[Import and share](device-catalog/import.md).

To make one yourself:

1. Open **DCIM → Devices → Device types** and press **Add device type**.
2. Fill in **Name**, **Manufacturer**, **Model** and **Rack units (U)**.
3. Save, then open the **Components** tab and [add its ports](device-catalog/components.md).
4. Add a front and a rear photo on the **Overview**.

You need *add* on device types.

| Field | Worth knowing |
|---|---|
| **Platform** | Used by its devices that have none of their own |
| **Rack width** | **Half width** is for two devices beside each other in one unit |
| **Full depth** | Off for a short device. The other side of the rack is then free |
| **Width**, **Height**, **Depth (mm)** | The size of the box without the ears. Used on floor plans and in 3D |
| **DIN rail profiles** | For devices in a [cabinet](cabinets.md#mounting-devices). Needs the width and the height |
| **Airflow**, **Cooling** | A device can have its own. See [Cooling](../features/cooling.md) |
| **Heat output (W)** | Empty uses the power draw |
| **Icon** | Shown on floor plans. A device's own icon wins, then the type's, then the role's {: #icon-picker } |
| **Exclude from utilization** | For blanking panels and cable managers. They don't count as used units |
| **Generate 3D model** | Draws a simple model from the ports when there is no other |
| **I/O**, **Voltage** | For the modules of a PLC, see [Stations](stations.md) |

- A device that hangs in a rack can't be taller than its units: 44.45 mm for each, and 0.5 mm more.
- A change of height, width or depth is refused when a device of the type would no longer fit in its rack. The message names the devices.

### How it is fixed in the rack {#rack-mounting}

The **Rack mounting** card is for devices whose ears can be put in other places than the front. Racks in 3D then show how far the device stands out.

| Field | |
|---|---|
| **Rack ears** | Off for a device on a shelf or on sliding rails |
| **Loose brackets** | For a small box whose long rack brackets come loose in the carton. Width and photos are the box without them. In 3D they show only in a rack |
| **Front**, **Mid**, **Rear (mm)** | How far the front of the device stands before the ears. 0 is level. Leave out the places it doesn't have |
| **Reversed (mm)** | For a device that is turned round, with its rear to the front of the rack |
| **Default position** | The one it comes with |
| **Ear plate (mm)** | How far the face of the ears is in front of the rail, 0.5 to 50. Empty is 2. Server latches are often about 20 |

A device then has **Ear position** on its form. With loose brackets, pick **No brackets** for a box that stands on a shelf. You can't remove a position that a device uses.

## Camera lenses {#camera-lenses}

The **Camera lenses** card has how wide each lens of a camera sees, in degrees **Across** and **Up/down**. The data
sheet has both. For a zoom lens, also fill in the two **zoomed** fields. A [floor plan](../features/floor-plans/equipment.md#camera-views-and-coverage)
then shows what the camera sees. A type from a model pack often has its lenses already.

## Find and clean up types {#filtering}

The list has filters for manufacturer, height, photos, panel, lifecycle and tags. **Usage → Unused** finds types without devices.

To delete several, tick them and press **Delete**. You need *delete* on device types.
{ #bulk-delete }

!!! warning
    Devices of a deleted type stay, but have no type any more. The type's ports, panel and markers are gone.

A manufacturer can only be deleted when no device type uses it.
{ #manufacturers }

The number of **Devices** on a type opens the list of them.
{ #jumping-to-the-devices }

## Roles {#device-roles}

A role says what a device does. Its color is used in lists, in racks and on maps, and it can have an icon. Add them under **DCIM → Devices →
Device roles**.

## Platforms

A platform is the operating system of a device or a virtual machine. It also has:

- a **Target version**, the version you want, and a **Version pattern** that finds the running one. See
  [Software target](../features/lifecycle.md#software-target);
- a **License**, **Package URL** and **CPE** for the [SBOM](../features/sbom.md#package-urls-and-cpes).

A device without a platform uses the one of its type. Its page then says *(from type)*.
{ #platform-groups-and-the-effective-platform }

**Platform groups** put platforms together, such as *Windows* or *Linux*. A group can be in another group.

Tick several platforms to change their group, manufacturer, template, target version, description or tags with **Edit**. **Delete** keeps those
that a device, a virtual machine or a [device profile](../features/device-profiles.md) uses.
{ #platforms-bulk }

## End of sale and support {#lifecycle-eos-eol}

Device types and platforms have dates for end of sale, security updates and support. See
[Hardware & OS lifecycle](../features/lifecycle.md).

## Types for one site {#local-copies}

With [site separation](../access/local-catalogs.md), types, roles and platforms are for all sites or for one. **Scope**
in the list says which. A user who is limited to a site can't change those for all sites, but can copy them.

1. Open a type that is for all sites and press **Copy to site**.
2. Pick the **Site** and give it a **Name**.
3. Change the copy.

You need *add* on that kind of type at the site. For a role or a platform the button is **Make a local copy**.

The copy doesn't follow the type it came from. Its page shows what differs on both sides, and an import only changes the original. Someone who may change the
types of all sites can:

- use **Merge back** to put the changes of the copy in the original, and choose a side where both changed;
- use **Promote to global** to make the copy a type for all sites.

**Move to…** on the **Devices** tab moves devices between a type and its copy. Ports, cables and addresses stay. It is refused when the two no longer have
the same ports, height, width or depth.

How it works inside: [Device catalog: how it works](../architecture/device-catalog.md).
