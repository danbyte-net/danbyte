---
icon: lucide/share
---

# Topology: export {#export}

**Export** saves the map as a file. The file has every card, also those outside the screen, and is always light. What is hidden or
filtered away isn't in it.

| Format | Good for |
|---|---|
| **PNG** | A wiki page or a ticket |
| **SVG** | Documentation. Cards and cables are links to Danbyte |
| **PDF** | One sheet of paper with a title block |
| **draw.io** | A drawing you go on editing. See below |
| **PDF report…** | The map with tables of its devices, addresses and cables. See [Topology report](../reports.md#topology-report) |

**Print** opens the PDF in a new tab. Print it at **Actual size**, because it already has the size of the paper.

| Option | |
|---|---|
| **Area** | **Whole map**, or **Visible area** for what is on the screen |
| **Paper** | A4, A3, Letter or Tabloid, **Landscape** or **Portrait**. A3 landscape until you choose |
| **Title and legend** | The name, tenant, filters and date, with the legend |

The PDF warns when the smallest text would be too small to read. Use larger paper, or **Visible area**. A map that is too large for one
sheet is refused: over 8 MB, or over 80,000 characters of text.

The **Hierarchy** tab exports as a simple diagram, without its port lists.

## draw.io {#drawio}

The file opens in draw.io on the web, on the desktop or in VS Code.

- Lines stay connected when you move a card, and a band moves with its cards.
- Click a card to open the device in Danbyte.
- LLDP neighbours and BGP sessions are on their own layers, under **View → Layers** in draw.io.
- Choose **As shown**, **Simple** or **Detailed** in the export menu. Photos become cards unless you tick **Photos**.

The file is a copy. Changes in draw.io don't come back to Danbyte.
