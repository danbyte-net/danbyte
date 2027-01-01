---
icon: lucide/drafting-compass
---

# Blueprints

A blueprint describes a set of racks, devices, cables, VLANs, prefixes, addresses, floor plans and cable trays, for example a branch office. You deploy it at a site, answer a few questions, and Danbyte makes all of it at once. Find blueprints under **Organization → Work → Blueprints**.

| To | See |
|---|---|
| Write one | [Write a blueprint](blueprints/write.md) |
| Look up a field or a placeholder | [Format of a blueprint](blueprints/format.md) |
| Use the API | [Blueprints API](../reference/api/blueprints.md) |

## Deploy a blueprint {#deploying}

1. Press **Deploy blueprint** and pick one.
2. Pick the **Site**, and a **Location** if you want.
3. Fill in the settings.
4. Look at the review. Nothing has been made yet.
5. Press **Apply**. All is made, or nothing.

![The review of a small office. One cable has a problem, because the switch has no port with that name](../assets/maps/blueprint-review.png)

| Mark in the review | Means |
|---|---|
| **New** | It will be made |
| **Adopted** | It exists already, and is used as it is |
| **Existing** | It is only used, such as a rack at the site |
| **Changed** | Something on it changes, such as a port that gets a cable |

A problem stands at the object it belongs to, and **Apply** waits until it is solved. When the object is there already, press **Adopt** to use it. Values that Danbyte picked, such as the next free prefix, are at the top, and you can type your own.

**Checks** warns when a rack gets too full, too warm or too heavy, or uses too much power, and when it stands on top of something on a [floor plan](floor-plans.md). **Parts** lists what you need to buy, and can be copied as CSV.
{ #parts-and-checks }

If something changed since the review, nothing is made and you see a new review.
{ #when-something-changed }

### Deploy it later {#staging-a-deployment}

Press **Stage as planned** in place of **Apply**. The deployment becomes a [planned change](planning/changes.md) with a date and someone responsible. **Apply** on that change makes the objects then, exactly as reviewed.

## Deployments {#deployments}

**Deployments** on the list of blueprints shows each one: where, when, by whom and what it made. An object that came from one says **Part of** in its header.

| To | Do this |
|---|---|
| See what was changed afterwards | The **Compare** tab {: #compare } |
| Get a newer version of the blueprint | **Upgrade to vN** |
| Delete what it made | **Remove deployment** |

### Upgrade {#upgrading-a-deployment}

1. Press **Upgrade to vN** and fill in the settings that are new.
2. Look at the review:
    - **New** and **Changed** are made and changed;
    - **Conflicts** were changed by hand. Your change stays, unless you tick **Overwrite the hand edit**;
    - **Gone from the blueprint** stays too, unless you tick **Delete it**.
3. Press **Apply**, or **Stage as planned**.

### Remove {#removing-a-deployment}

Press **Remove deployment** and look at the review. Danbyte deletes what the deployment made and nobody changed. It keeps:

- what was edited later, unless you tick it;
- what has something else on it, such as a device that was put in the rack, or a wall that was drawn on the floor plan;
- what was there before.

!!! warning
    What is deleted can't be brought back.

The deployment stays on the list as **Removed**.

## Permissions {#permissions}

| To | You need |
|---|---|
| See, add, change or delete blueprints | *view*, *add*, *change* or *delete* on blueprints |
| Deploy | *deploy* on blueprints at the site, and *add* on each kind of object |
| Stage | also *add* on planned changes |
| Remove | *deploy* on blueprints, and *delete* on each object |
| Upgrade | the same as deploy, and *change* or *delete* on what changes or goes |
| See deployments | *view* on blueprint deployments |

A rack on a floor plan is a *floor plan tile*. Floor plans, tiles and cable trays each need their own *add*.

To use a port on a device that exists, you also need *change* on that device. *Change* on blueprints doesn't include *deploy*. To let local IT deploy at their own site, give their group *deploy* on blueprints, limited to that site.

With [site separation](../access/site-separation.md), a blueprint is for all sites or for one. **Promote to global** makes one for all.

How it works inside: [Blueprints: how it works](../architecture/blueprints.md).
