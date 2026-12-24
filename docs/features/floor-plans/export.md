---
icon: lucide/share
---

# Floor plans: snapshots, copies and export

## Take a snapshot of a part {#snapshots}

A snapshot is a plan of its own for one room, cage or corner of a floor. It needs *view* on the plan and
*add* on floor plans.

1. In **Edit**, right-click the room and choose **Snapshot this room…**. For another part, pick
   **Snapshot** (++s++) and drag a rectangle.
2. Choose whether it becomes a new floor plan or a new floor of this one.
3. Choose the kind:

| Kind | |
|---|---|
| **Independent copy** | A copy as it is now. The two then change on their own |
| **Keep in sync (live view)** | Always shows the plan it was taken from. An edit in one is an edit in the other |

A live view of a room follows the room when it moves or grows. To edit in it you need *change* on both
plans, and what crosses its edge can only be changed on the source.

**Unlink…**, in the menu on the plan's name, turns a live view into a copy. It can't be undone. A plan with
live views can't be deleted until they are unlinked or deleted.

A linked rack or device in a copy then stands on two plans.

## Copy a whole floor {#cloning-a-plan}

**Clone this floor**, in the menu on the plan's name, copies the floor with everything on it as
*name copy*. Cables stay with the original: the trays are copied without them. It needs *add* on floor
plans.

## Export {#export}

Anyone who may see the plan can export it. **Export** has:

| | |
|---|---|
| **PNG** | The plan as it is on the screen |
| **Export…** | A PDF report |
| **Print** | The whole plan on one sheet |
| **Cable schedule…** | A list of the cables, as PDF, CSV or XLSX |

### The report {#the-report}

1. Choose **What**: **This view**, **Whole floor**, **Room / area** or **Building**.
2. Choose the paper: A4, A3, Letter or Tabloid.
3. Tick what to include: **Plan drawing**, **Cable schedule**, **Inventory**, **Ports summary**.
4. With the cable schedule, pick cables under **Trace pages** to give each its own page.

![The Export dialog: what to print, the paper and what to include](../../assets/floor-plans/report.png){ width="480" }

**CSV** and **XLSX** hold the tables without the drawing.

What you may not see is counted but not named. What you have hidden on the plan is left out.

### Cable schedule {#cable-schedule}

The schedule lists every cable with a route on the floor or an end on it: its label, type, both ends,
route, lengths and notes, and the metres per type.

| Choice | |
|---|---|
| **Group by** | **Room** or **Tray** |
| **Plan on the first page** | Adds the drawing |
| **Cables** | **Bundles** draws one line with a count, **Each cable** draws them all |
| **Close-ups of the cabled parts** | Adds pages for parts that are too small to read |
| **Trace pages** | A page for each cable you pick |

!!! note "Limits"
    A report has at most 24 floors, 20 close-ups, 20 trace pages and 5,000 ports. A PDF must be ready within
    30 seconds, one at a time for each user. A CAD drawing with over 60,000 shapes is left out of the
    schedule and refused by **Print**. Hide some of its layers first.
