---
icon: lucide/cable
---

# Floor plans: cables and trays

Draw the trays on a floor and see how each cable runs through them. Danbyte works out the route
and the length. Changing trays and routes needs **Edit** and *change* on floor plans, and *change*
on each cable you route.

## Draw a tray {#cable-trays-cables-mode}

1. Pick **Cable trays** (++c++), then **Draw**.
2. Click the points of the run and press ++enter++. Points snap to half cells.
3. Give it a name. Pick a **Type**, or set **Level**: **Overhead**, **Underfloor** or **Floor level**.
4. Press **Save**.

| Setting | |
|---|---|
| Elevation | Blank means 300 mm under the ceiling for overhead, and the depth of the raised floor for underfloor |
| Capacity | How many cables it holds. Blank when there is no limit |

Drag a tray, a point or a segment to change it. Double-click to split it. **Edit trays** hides the
cables while you work.

A [tray type](../../dcim/tray-types.md) is a ready-made tray with its level, size and lanes. One can be
the default for new trays.

### Connect trays {#connecting-trays-junctions-t-splits-crossings}

A route can go from one tray to another where they join:

- an end that is placed on another tray, at its end or in the middle;
- two trays that cross within 300 mm of the same height.

An overhead tray over an underfloor tray doesn't join. To take cables from one to the other, end one
tray on the other.

## Sort the cables into lanes {#tray-lanes}

A lane is a part of the tray's width with a name, such as *Power* or *IT*. Lanes belong to the whole
run: all trays that join, with their branches. A tray without lanes works as before.

To open them, [click a tray](#tray-from-its-end) and choose **Lanes**. In **Edit**, the button is in the tray's panel. You
see the tray from its end with its cables, and the run above it.

1. Choose **Start from** or **Add lane**. **Start from** has the [tray types](../../dcim/tray-types.md),
   and **Lanes of another run…** copies those of a run. Each choice has a small picture of its lanes.
2. Drag the border between two lanes, or type a **Lane width**.
3. Set how the cables lie and which **Cables that go here** by themselves: by kind, or by tag.
4. Press **Save**. The 3D room shows the lanes at once.

The (i) beside a setting shows each choice as a small picture.

| Cables lie | |
|---|---|
| Side by side | Flat, in layers |
| Round bundles | In round bundles of up to **Cables per bundle** |
| Loose | In a pile |

In 3D a round bundle gets thinner where cables leave it: the ones that stay close up again. The lane
editor shows the bundle with every cable that lies in the tray.

**Too full** means that the cables reach over the side of the tray. It is only a note: you can still save.

### Move cables by hand {#tray-lanes-by-hand}

- Drag a cable to another lane or bundle. Free space in a lane with round bundles makes a new bundle.
- Click several cables, or tick them in the list, to move them together. **Move to…** does the same.
- Drag a bundle by its strap to change the order, or to move all of it to another lane.
- Type over *Bundle 1* in the list to give a bundle a name.

A cable you moved says **By hand** and stays there. **Move to… → Automatic** gives it back.

### One tray or the whole run {#tray-lanes-run}

Click a tray in the run to see it. Scroll to zoom and drag to move the map of a long run. The arrow shows the way you look. **Changes apply to** sets how far
sizes, lanes you add or remove and cables you move count: **Whole run**, **From here on** or **Only this
tray**. The trays it reaches are blue in the run. A tray that differs has **Use the run's lanes again**.

When two runs with different lanes are joined, both keep theirs until you choose **Use these lanes there
too**.

You need *change* on floor plan trays. With *view* you can look.

## Look into a tray {#tray-from-its-end}

Click a tray on the plan, or a tray or a cable in it in 3D. You see the tray from its end with all its
cables, also those in the middle of a bundle. Point at a cable to read its name and ends, and click it to
trace it. **Open tray** goes to the page of the tray.

## All cable trays {#all-cable-trays}

**DCIM → Cables → Cable trays** lists the trays of all floor plans you can view. Filter them by type,
floor plan, site, level or kind.

| Column | |
|---|---|
| Cables | Those you can view, and how many more there are |
| Fill | How full the fullest lane is. **Too full** means that its cables reach over the side |

Tick trays and press **Edit** to change their type, level or size together.

The page of a tray shows it from its end, its run and its **Cables**. **Lanes** opens the lane editor.
**Show on plan** and **Show in 3D** go to the tray on its floor plan. New trays are
[drawn there](#cable-trays-cables-mode).

## Route the cables {#routing-a-cable}

A cable is drawn when both its ends are on the plan. Until you store a route, Danbyte shows a guess.

| To route | Do this |
|---|---|
| What you just placed | **Route N cables** on the card that appears |
| Every cable on the floor | **More → Document routes…** |
| One cable, by itself | **Auto-route** on the cable's page |
| One cable, by hand | The **Routing** card on the cable's page: **Point-to-point** or **Through trays**, in order |

Each shows the new route and its length first. A cable that no tray reaches gets a choice:

- **Pick trays**: click them in the order the cable takes.
- **Suggest a run**: finds a way round tiles and through doors. **Keep as a tray** adds it as a new
  tray.
- **Direct**: straight between the two ends.

**Auto-route** gives up when an end is more than about 6 cells from any tray. It doesn't look at
walls, only **Suggest a run** does.

### Out-of-date routes {#out-of-date-routes}

A route goes out of date when a tile it ends on moves, when a tray it uses changes, or when the device
moves to another rack. It is still drawn where it was, with a warning mark.

After such a move, the editor offers **Update N routes?**. **Review** shows the new routes and
lengths. For older ones, choose **More → Update out-of-date routes…**.

## Lengths {#lengths}

The length is the run on the floor, the drop at each end, the climb between trays and the service
loops. The extra length is added last, and the result is rounded up.

| Under **Settings → Devices & maps → Floor plans → Cable lengths** | Default |
|---|---|
| **Extra length** | 10 % |
| **Service loop**, at each end | 0 mm |
| **Round up to** | 500 mm. 0 rounds to the millimetre |
| **Port height without a rack** | 0 mm |

A length somebody typed is never replaced unless you tick **Replace measured length**. Lengths are only
as right as the plan's scale. Check the scale of a [CAD drawing](backgrounds.md#units-and-calibration)
first.

## Plan new cables {#connect-to-plan-new-cables}

**Connect to…** proposes cables from a placed device, rack or cabinet to others on the same floor. It
needs *add* on cables and a cable status marked *Planned*.

1. Select the tile and press **Connect to…**.
2. Click the tiles to connect to.
3. Choose **Network**, **Console** or **Power**, and how many **Cables each** (1 to 8).
4. Check the pairs. The pencil changes a port and × drops the pair.
5. Press **Add N cables**, then **Save**.

Danbyte only pairs free ports that fit: the same kind of media and, when both are known, the same speed.
Reserved ports, disabled ports and patch panel paths aren't used. When one cable can't be made, none are.

## Read the cables on the plan {#seeing-cables-ab-routed-through-the-trays}

Turn on **Display → Cables → Cables between objects**. **Cable trays** in the same tab shows or hides the trays.

![Cables between two racks and a cabinet. The legend explains the lines and colors](../../assets/floor-plans/cables.png)

| Line | Means |
|---|---|
| Solid | The route is stored |
| Long dashes | The cable's status is planned |
| Thin and lighter | A guess, nothing is stored |
| Dotted | A proposal, not saved |
| With a warning mark | Out of date |
| Short, with an arrow | The other end isn't on this plan |

**Color cables by** uses the status, the cable's own color or its medium. The legend shows what is in use
and how many cables aren't placed. Cables that lie close together are drawn as one line with a count.
Click it to choose one. **Bundle parallel runs** turns that off, and **Cable labels** hides the names.

Click a cable to trace it and open its panel, with both ends, the trays and the length. To find it on the
plan from its own page, use **Trace on map**.

**N cables without a route**, in the corner in 2D and 3D, counts the cables between two tiles with nothing stored. **Document routes…** on it opens [the list](#routing-a-cable) for those who may route them.

Cables you may not see aren't drawn. A tray shows how many are hidden.

## Related

- [Cables between floors](floors.md#risers)
- [Cable schedule](export.md#cable-schedule)
- [Cable routes inside a rack](../../dcim/racks/cables.md#cable-ways)
