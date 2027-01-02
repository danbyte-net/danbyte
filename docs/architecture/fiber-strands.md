---
icon: lucide/spline
---

# Fibre strands: how it works

How [fibre strands](../dcim/fiber.md) are stored, colored and followed, and why. For developers of Danbyte.

## What is stored

| Where | What |
|---|---|
| `Cable.fiber_count` | The number of strands. Only used for types that begin with `smf` or `mmf`. It goes when the cable gets another type, and a cable with entries in `strands` can't get one |
| `Cable.strands` | A JSON object by position: `{"7": {"label": "Cust-A pri", "status": "in-use"}}` |
| `RearPort.positions` | The strands of a panel's rear port |
| `FrontPort.positions` and its first rear position | The strands a connector carries, such as 2 for LC duplex or 12 for MPO |
| `FiberSettings` | The tenant's colors, and how much fibre the forms show: `off`, `count` or `accurate` |

**Why not a row for each strand.** That was the other choice. A trunk with 288 strands would be 288 rows before anybody had written a label. The JSON object only holds strands that somebody has said something about. The position is the key in both, so
the labels can become rows later.

Colors are never stored. They follow from the position and the tenant's colors.

## Colors

`api/fiber_colors.py` and `frontend/src/lib/fiber.ts` hold the same list and must be changed together. It is TIA-598-C: blue, orange, green, brown, slate, white, red, black, yellow, violet, rose, aqua. It is a standard, like the cable types, and so it
is not data that Danbyte puts into a tenant.

After 12 the colors repeat. `(position - 1) // 12` tells which dozen a strand is in. The second dozen has a stripe, and each later one a ring more.

That is how ribbon cables are marked. Loose-tube cables use the color of the tube instead: strand 25 is the blue one in the green tube. Danbyte doesn't store which construction a cable has.

White can't be seen on a light page and black not on a dark one, so a dot always has an outline (`components/fiber/fiber-dot.tsx`).

## Following a strand

`strands_of` in `api/cable_points.py` goes from a rear position to the front port that covers it, and back. A connector covers a range of positions. Two front ports can't cover the same one.

A splitter sends one input to every output, so it answers with several partners. The topology map never goes through a splitter.

A strand is taken to come out at the same position at the other end. Crossed polarity can't be written down.

## Not built

- Saying which strand meets which position at an end, for crossed or custom polarity.
- Splices between strands of two trunks, with the loss of each.
- The tubes and ribbons inside a cable. A splice closure is therefore modelled as a device with front and rear ports.

**The plan for tubes and ribbons** is a text on the cable that names its shape, blank for a simple cable:

| Text | Means |
|---|---|
| `single-1c144p` | One connector with 144 positions at each end |
| `trunk-12c12p` | 12 tubes of 12 |

The shape would be worked out from the text and not picked from a list, so that any count works without new code. Layouts that aren't in order, such as an MPO shuffle, would get their own code. The limits would be 256 connectors and 8,192 positions, because cables with 6,912 fibres are
sold. One physical cable then stays one `Cable`.
