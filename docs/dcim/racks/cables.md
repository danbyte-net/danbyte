---
icon: lucide/cable
---

# Racks: cables in the rack

Danbyte can keep which cable manager and which opening in the roof or floor each cable uses. Then you can see how full a cable manager is, follow a cable in 3D
and get a better cable length.

## Where cables can run {#pathways}

The **Pathways** tab of a rack lists the places for cables. You don't have to add them: every cabinet starts with those that its model or frame has.

| Kind | |
|---|---|
| **Vertical** | A cable manager or a channel beside the rails |
| **Horizontal** | A cable manager in a unit |
| **Entry** | An opening in the roof, the floor or a side panel |
| **0U channel** | Where a [vertical PDU](../racks.md#zero-u-side-mounting-vertical-pdus) hangs |

| Source | Means |
|---|---|
| **Kit** | It comes with the rack's [kit](../model-packs/format.md#rack-kits) |
| **Default** | Every rack with this frame has it |
| **Type** | It was added on the rack type |
| **Manual** | It was added on this rack |

- **Add** makes a new one. On the rack type's **Pathways** tab, it is for all racks of the type.
- For a **Horizontal** one, the rack is drawn beside the form. Click a free unit to put it there, or drag it to another one.
- **Edit** changes it for this rack. What you don't change goes on following the kit or type. **Reset** takes back your changes.
- **Hide** says that this rack doesn't have it.

The fill limit is the part of the space that cables may use. It is 40 % until you set it. An open 4-post rack starts without any.

You need *change* on rack pathways at the rack's site. On a rack type you also need *change* on rack types, and you can't be limited to some sites.

### All cable managers {#cable-managers}

**DCIM → Cables → Cable managers** lists the managers of all racks: the rack, where in it, the model, how many cables run through it and how full it is. Click one to open it. **Models** has the ones you can choose from. More come with [model packs](../model-packs.md).

1. Press **Add cable manager** and pick the rack.
2. Under **Made for this rack** are the side managers that belong to the rack's model. One press adds one.
3. For another one, choose **Horizontal** or **Vertical** and a **Model**. You see the model in 3D. Drag to turn it.
4. Click a free unit on the rack beside the form.
5. Press **Add cable manager**.

A cabinet has [wiring ducts](../cabinets.md#ducts) instead. Choose **In a cabinet**, pick it and press **Open the plate**.

A manager that comes with the rack's model is in the list once someone adds it or cables run through it. One that a rack type has is listed once, with the rack type.

### On the drawing {#pathways-elevation}

Point at an empty unit on the rack's [elevation](elevation.md) and choose **Cable manager** to add one there.

Click a horizontal cable manager there to change it. The panel also shows its model, how full it is and the cables through it. Drag it to move it to another unit. In 3D, click it and choose **Edit**.

Every pathway has its own page: pictures of the model, how full it is, the cables through it, and its journal and change log. Click its name on the **Pathways** tab or in 3D, or **Open page** in the panel. On a cable's page, its route links to the pathways it takes.

A cable manager without a name is called after its model and its unit, like *CM-2U-FINGER U35*.

Turn on **Display → Pathways** on the rack's [elevation](elevation.md). Press a pathway to change it, drag its end to other units, or press an empty place to add one.

## The route of a cable {#cable-ways}

The **Route in racks** card on a cable's page shows its route through each rack, for example:

```
Gi1/0/12 → Right rear → Roof rear-right → tray OH-A
```

Danbyte proposes a route from the ports, the managers and the [route in the room](../../features/floor-plans/cables.md). With several openings it takes the one nearest to the tray. Cables in a tray can be sorted into [lanes](../../features/floor-plans/cables.md#tray-lanes). You decide:

| Button | |
|---|---|
| **Accept** | Stores the proposal |
| **Change** | Lets you choose the pathways yourself, in order |
| **Dismiss** | This cable has no route in this rack |
| **Reset** | Removes what is stored, and shows a proposal again |
| **Show in rack** | Opens the rack in 3D with the cable lit |

A route you set yourself is never replaced, and an accepted one stays when a tray moves. When a device is moved, it says **Out of date**.

An administrator chooses under [**Settings → Devices & maps → Floor plans → Cable routes**](../../reference/app-settings.md#devices-cable-routes) what happens with a proposal: **Suggest
the route** waits for **Accept**, and **Save the route** stores it when both ends of the cable are set.

You need *add* or *change* on cable routes in racks at the rack's site, and *view* on the cable.

### Which way cables leave a cable manager {#way-out}

Edit a horizontal cable manager and choose **Cables leave**:

| | |
|---|---|
| **Auto** | Each cable takes the side its port is nearest to |
| **Left**, **Right** | All its cables go to that side |
| **Through to the rear** | Cables from the front go through the brush and up or down at the rear. Only for a manager with a brush |

- Routes that were proposed or stored automatically follow when you change it on a rack. Accepted ones wait for **Accept** again, unless routes are saved automatically.
- On a rack type it counts for new routes. Routes that racks already have stay until they are proposed again.
- If there is no cable manager on that side, the cable takes the other one.
- For one cable, use **Change** on its route. That goes before the choice on the manager.

In the API it is `way_out` on `/api/rack-pathways/`.

### The lid of a cable manager {#lid}

Some models have a lid. In a 3D view press ++l++, or use **Display → Lids**, to put all lids on or take them off. Your browser
remembers it. Until you choose, they are off while the view shows cables.

For one manager, edit it and choose **Lid**:

| | |
|---|---|
| **Auto** | Off while the 3D view shows cables, until you choose |
| **On** | On, until you choose |
| **Off** | This manager has no lid |

In the API it is `lid` on `/api/rack-pathways/`, and `has_lid` tells whether the model has one.

### Arrange the cables in a manager {#arrange-cables}

Open a horizontal cable manager and choose **Arrange cables**. The button is on the manager's page, and on its card in the rack's 2D and 3D view when cables run through it.

You see the manager from its front, with the ports over and under it. Each cable is a line from its port, through an opening and along the manager, to where it goes.

| To | Do this |
|---|---|
| Follow a cable | Point at it. Its path stands in the list below |
| Use another opening | Drag the cable there. The openings it can use light up |
| Lead it out another way | Take it in the middle of the manager and pull it a little to the left or the right, or drag it onto the brush to lead it to the rear. Its route changes with it |
| Lead one between two ports here around the side | Pull it to the left or the right in the same way. It goes down the vertical cable manager there and comes back from the side to its other port |
| Move a whole bundle to another side | Pull its strap there. A click on the strap chooses its cables |
| Keep that one inside again | Drag it to an opening at its other port |
| Put it in another bundle | Choose cables and use **Move to…**. Give a bundle a name in the list |

- Hold ++ctrl++ to choose more than one cable. Drag one of them to move them all.
- What you don't place is automatic: a cable goes in by the opening nearest to its port, and cables of one device make up a bundle. **All automatic** takes back everything that was placed.
- An opening that is too full turns amber. You can still save.
- A cable from a port above the manager goes in at the top, and one from a port below it at the bottom. You choose which opening, not which of the two.
- **Left** and **Right** are there when the rack has a vertical cable manager on that side.
- A cable whose route was set by hand keeps that route until you choose another way out for it here.
- Openings need a manager with an accessory type whose [model](../model-packs/format.md#rack-accessories) says where they are. Without one you can only choose where cables leave.
- In 3D a cable goes through the opening you chose, when it can get there: at most two or three openings to the side of its port, and with no other cable in the way. Otherwise 3D draws it through the nearest opening. Your choice is still saved.

You need *view* on cable routes to see it and *change* on rack pathways to save.

### Many cables at once

This command shows what it would propose for each cable in a rack. With `--apply` it stores it. Routes that a user set or dismissed are kept.

```bash
manage.py propose_cable_ways --tenant <slug> --rack <name> --apply
```

### Lengths {#cable-way-lengths}

With a stored route, the cable's length is counted from port to port: along the route in both racks and along the trays between them. The service loop and extra length are added as in
[Lengths](../../features/floor-plans/cables.md#lengths). A length that somebody typed is never changed.

## See the cables in 3D {#cable-ways-3d}

In the rack's [3D view](elevation.md#the-rack-in-3d), a stored route is solid and a proposed one is see-through. Only stored ones count for how full a manager is.

- **Display → Cable manager fill** colors each manager: green, amber from 70 % and red over its limit. For a cable without a diameter, that of its [cable type](../cable-types.md) is used, or else the usual one for its medium.
- Click a horizontal cable manager to see how full it is and which cables run through it.
- Click a cable to follow it. It stays visible behind other equipment, its ends are marked **A** and **B**, and patch panels on the way have numbers. **Fit** shows all of it, and ++esc++ lets it go.

### Cable shape {#cable-shape}

**Display → Cable shape** in the 3D view chooses how short patch cables are drawn. In the 3D room of a floor plan it is **Display → Cables → Shape**. Your browser keeps the choice, one for both.

| Choice | |
|---|---|
| **Natural** | The default. Cables on the front between ports at most 3 units apart hang from plug to plug |
| **Straight** | Only cables with a route are drawn |

- A hanging cable is only a picture. It is never stored as a route or a length. A cable with a stored route keeps that route.
- A cable with a route through a horizontal cable manager lies in it: from the port into the nearest free opening, along the channel beside the others, and out at the end or through another opening. This needs a manager with an accessory type whose [model](../model-packs/format.md#rack-accessories) says where its openings are.
- In a finger manager the cables lie side by side behind the finger tips, with room for the lid. A cable that finds no room passes in front. Click the manager to see how full it is.
- A route from the front to the rear through a brush panel goes through the brush.
- Cables of one bundle hang side by side in the order of their ports and make way for each other. In a rack with many cables you may see them move apart once, just after they appear.
- Rest the pointer on a device, or click it, and the cables in front of it turn see-through. Then you can click its ports.
- Select a port to see its cable from end to end. With **Ports** on, or **Display → Pluggables → Ghost**, all cables stay see-through, so that you can read the ports. The selected port's cable is then a little stronger.
- The [3D room of a floor plan](../../features/floor-plans/3d.md#cables-in-3d) uses the same choice for the racks near you. Racks further away keep the straight cables.
- **Natural** needs the 3D quality **Medium** or **High**. Power cables and cables on the rear are not drawn this way yet.
