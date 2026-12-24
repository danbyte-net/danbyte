---
icon: lucide/layers-3
---

# Device profiles

A device profile says what a server or switch is used for, such as *RDS server HR*. Give it to a device or VM, and it
gets the right applications, tags, fields and platform in one step.

## Make a profile {#the-profile}

1. Open **DCIM → Devices → Device profiles** and press **Add profile**.
2. Enter a name and a color, and choose what it **Applies to**: devices, virtual machines or both.
3. Fill in what a device gets:

    | Card | What it does on the device |
    |---|---|
    | **Application groups** | Assigns the [groups](applications.md#application-groups), which records their applications |
    | **Tags to add** | Adds the tags |
    | **Custom field values** | Fills in fields that are empty |
    | **Platform** | Sets it if the device has none |

4. Save.

With a **Parent**, a profile also gets all that its parent has, up to four levels. For a single value the nearest
profile counts.

**Runbook and notes** holds a link and text for whoever works with these devices.

## Give it to a device {#on-devices-and-vms}

| For | Do this |
|---|---|
| One device or VM | Press **Apply profile** on the card **Profiles** on its **Overview**. You see what will change first |
| A new one | Choose it under **Profiles** in the form |
| Many | Tick them in the list and choose **Apply profile**, or press **Assign devices** on the profile |
| New devices from the profile | Press **Add device** on the profile. A name such as `DK-RDS-[1-10]` makes ten |

A device can have several profiles. If two set the same value, the first in the list counts.

## What happens later {#assigning}

| State | Means |
|---|---|
| *OK* | The device has all of it |
| *Missing* | Something was removed by hand. **Re-apply** puts it back |
| *Edited* | A value was changed by hand. It is left as it is |
| *Pending* | It hasn't been applied yet |

If you change a profile, its devices don't follow by themselves. Press **Re-apply** under **Assigned objects**.

When you take a profile away, only what it added goes, and only if nobody changed it. What the device had before stays.

A profile that is in use or has children can't be deleted. Neither can an application group or platform that a profile
names.

You can use **Device profile** and **Profile state** in [compliance](compliance/checks.md#scope-and-conditions) rules.

## Profiles for one site {#local-and-global-profiles}

With [enhanced site separation](../access/site-separation.md), a profile can belong to one site. It can then only be
given to devices at that site. **Make a local copy** makes one from a profile for all sites.

A rack can't be moved to another site while a device in it has a profile of the old site.

## Permissions {#permissions}

| To | You need |
|---|---|
| Change profiles | **Device profiles** |
| Give one to a device | *add* on the profile assignments. Also *add* on application groups and installed software, and *change* on the device, for what the profile sets |
| Take one away | The same, with *delete* in place of *add* |

If you lack one, the preview says which.

Use the API: [Device profiles API](../reference/api/device-profiles.md).
