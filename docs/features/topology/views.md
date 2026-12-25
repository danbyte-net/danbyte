---
icon: lucide/bookmark
---

# Topology: saved views {#saved-views}

A saved view keeps a map by name for everyone in the tenant: its filters or its devices, where each card stands, what is under
**Display**, the bands, zones and notes, and what is hidden. **No view** is your own map. It is kept only in this browser, for you in this tenant.

## Save a map

1. Filter and arrange the map as you want it.
2. Press **Save as…** and give it a name.
3. After a change the bar says **Edited**. Press **Save** (++ctrl+s++) to keep it.

A tab you never arranged stays automatic, so new devices find their place by themselves. A tab where you moved a card is kept
as it stands, also when devices are added. **Arrange → Reset layout** makes it automatic again.

When you leave with changes, Danbyte asks first. When someone else saved the view after you opened it, **Save** is refused. Choose **Save as…** to keep your version under a new name, or **Reload** to take theirs.

A view can be 8 MB, with at most 50,000 positions on one tab.

## The list of views {#topology-views-list}

**Maps → Topology** lists the views, with who made each one and who changed it last. Tick some for:

- **PDF report…**: one PDF with a chapter for each view, or a ZIP with a PDF for each. At most 20 views. See
  [Topology report](../reports.md#topology-report).
- **Delete**. It asks first, and needs *delete* on topology views.

## The view everyone starts with {#default-view}

Open a view and press the star, **Set as default**. **Open map** then opens that view for everyone in the tenant. Links that name
another view, a site or a device still open what they name.

You must be a tenant administrator, or have *set default* on topology views. Someone who may not see the default view gets
**No view**. Each tenant has one default, and there is none for a single user.

## Share a map {#linking-and-sharing}

**Copy link** copies the address of the map as you see it: the tab, the filters and the display. Whoever opens it sees only what
they may view.

!!! note
    The positions of cards aren't in the link. Save the map as a view first, and the link opens it as you arranged it.

To build links in a script, see [the parameters](../../reference/api/topology.md#map-address).
