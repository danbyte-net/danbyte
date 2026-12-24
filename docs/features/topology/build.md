---
icon: lucide/pencil
---

# Topology: make your own map {#building-a-diagram}

The map normally shows every device that matches the filters. A **hand-picked map** has only the devices you put on it, and it stays
that way when the network grows. Use it for a drawing of the core, or of one customer's connection.

## Start a hand-picked map

1. Open the map and press **New view**, the page icon beside **Views**.
2. Give it a **Name**.
3. Under **Start from**, choose **Blank** or **This map**. **This map** keeps the devices you see now, where they stand.
4. Drag devices from **Devices** onto the map. The cables between them draw themselves.
5. Press **Save** (++ctrl+s++).

You need *add* on topology views. To begin from one device, right-click it and choose **Start hand-picked map**.

### Add and remove devices

- **Devices** lists every device you may view, by role. **Not placed** leaves out those already on the map.
- Hold ++ctrl++ or ++shift++ to pick several and drag them together. Double-click puts one in the middle.
- Right-click a card and choose **Add connected devices** to bring in everything it is cabled to.
- **Virtual chassis** at the top of the list places a whole stack. The map follows the stack: a member you add later comes onto
  the map too.
- ++delete++, or **Remove from map** in the menu, takes a device off the map. **Hide** keeps it on the map and only hides it.

Patch panels can only be placed while **Display → Patch panels** is on.

A map you haven't saved keeps at most 200 devices. A saved view can have 10,000.

## Arrange the cards {#layout-side-to-side-or-tree}

| **Arrange** | |
|---|---|
| **Reset layout** | Lays the map out again and drops the positions you made |
| **Bands by role**, **Bands by device type** | Puts the devices in rows, see below |
| **Clear bands** | Removes the bands and keeps the cards where they are |
| **Left to right**, **Top to bottom** | Which way the map runs |
| **Levels…** | The order of the roles, see below |

### Levels {#levels-role-tiers}

Levels put the roles in a fixed order, such as firewall, distribution, access and server.

1. Open **Arrange** and choose **Levels…**
2. Drag the roles into order. The top one comes first.
3. Press the link between two roles to put them on the same level.
4. Use the dots at **Gap above** for more room.

Roles you leave out, and devices without a role, are on the last level. **Reset levels** goes back to the order of the cabling.

## Bands and zones {#bands-and-zones}

A **band** is a labelled row across the diagram, such as *Spine* or *Access*, and it holds the cards in it. A **zone** is a labelled
box around some cards, and it holds nothing. Moving a band moves its cards. Moving a zone doesn't.

![Three bands, Switch, Firewall and Server, with the cables between them](../../assets/topology/bands.png)

**Arrange → Bands by role** makes one band for each role. Run it again after you add devices: names and colors you changed stay.
Bands you drew by hand are replaced, after a question. For your own, use **Add → Band**, **Side band** or **Zone**. A side band
stands to the right of the rows, for example for *WAN*.

Select a band for its toolbar, or right-click it:

| To | Do this |
|---|---|
| Rename it | Double-click the title |
| Change the order | The arrows, or drag it in **Objects** |
| Put several roles in one band | **Layers**. Each gets its own row in the band, or choose **One row** |
| Join or split | **Merge with band below**, **Split into layers** |
| Set how many cards stand on a line | **Cards per row**. **Auto** starts a new line after 12 {: #cards-per-row } |
| Move the cards left or right in it | **Align** |
| Choose the side the cables leave by | **Cables to other bands**: **Up and down** or **Left and right** |
| Give it a color | The color swatches |

A card belongs to the band that its middle is in. Drag it into another band to move it.

## Notes

**Add → Text** puts a text on the diagram. **Cloud**, **Globe** and **Building** put an icon with a caption, for example for the
internet. Double-click a note to edit it: ++enter++ keeps the text and ++shift+enter++ starts a new line.

A note can have 200 characters, and a map 500 notes. A cable can't be connected to a note.

Bands and notes are only on the Diagram. Zones are also on the Hierarchy and Routing tabs, and each tab has its own.

## Related

- [Save the map](views.md)
- [What the cards and lines look like](diagram.md)
