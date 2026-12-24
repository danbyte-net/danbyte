---
icon: lucide/drafting-compass
---

# Blueprints: how it works

How [blueprints](../features/blueprints.md) are built, with the reasons. For developers of Danbyte. Modules are in `blueprints/`.

## The review is the real thing

The review makes every object in a transaction and rolls it back. Each goes through the same checks as when a user adds it by hand: permissions, the rules of the form, unique names, space in the rack. A separate check would sooner or later say something else than what
happens.

**Apply** does the same again and keeps it. The token of the review covers all that it read: the blueprint, the values, the catalog and the objects it uses. When one of them changed, nothing is made and there is a new review.

Free prefixes, addresses and VLAN IDs are picked with the same code and lock as **Allocate** on a prefix. Two deployments then can't get the same.

## The language is small on purpose

There are placeholders, `count` and `when`, and no expressions. A blueprint can come from someone else, and nothing in it is run. The YAML loader refuses anchors, aliases and tags, because a few lines can unfold into millions. A `pattern` has a time limit, because
some take forever.

| Limit (`schema.py`) | |
|---|---|
| Contents | 64 KB |
| Objects | 500 |
| Copies | 128 |
| Settings | 50 |
| Included blueprints | 50, three deep, 1 MB together, 2,000 entries and copies |

The Builder's fields come from the same lists as the check. A field that the check knows then always has a place in the form. What the Builder can't show is kept as it is.

## Deployments keep their own copy

A deployment stores the contents and settings it used, also of included blueprints. Changing or deleting a blueprint never changes what a deployment says it did. A deployment is never deleted. One that is removed stays as the record.

It is staged as one planned change and not one for each object. Its objects point at each other, and a planned change can only point at objects that exist.

## Upgrade

`upgrade.py`. Each object has three versions: what the old blueprint said, what is there and what the new one says. A field that the user changed and the new version changes too is a conflict, and the user's value stays.

Objects are matched by `ref`, then by kind and name, and last by their place in the list. An object without its old contents has every difference as a conflict.

What the new version no longer makes is kept. A blueprint that lost a line must not delete a switch.

## Remove

It deletes only what the deployment made, that is unchanged and that holds nothing else. The order is cables, addresses, prefixes, interfaces, devices, VLANs, racks. All or nothing.

It needs *deploy* and *delete*. *Delete* on devices alone shouldn't be enough to take away a whole site with one click.

## Tests

`blueprints/tests_*.py`.
