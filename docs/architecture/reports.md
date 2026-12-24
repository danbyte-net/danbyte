---
icon: lucide/file-text
---

# Reports: how it works

How [PDF reports](../features/reports.md), spec sheets and labels are made. For developers of Danbyte.

## One frame for all {#the-report-framework}

`api/reports/` lays out the device, prefix, address, topology and inventory reports. The PDF is made by WeasyPrint on the server, so it looks the same everywhere and needs no browser.

| Module | |
|---|---|
| `engine.py` | Paper, margins, the head and foot of the pages, the CSS |
| `blocks.py` | Tables that repeat their head and don't split a row, badges, bars, photos |
| `cover.py`, `divider.py`, `toc.py` | Cover, pages between chapters, contents and bookmarks |
| `marking.py` | The sensitivity label on every page |
| `registry.py`, `kinds/` | The kinds of reports and their sections. A section names its key, the object types it needs *view* on, and its columns |

A section reads its rows through the list endpoint as the user, so a report never shows more than the lists do. Floor plans, cable schedules, spec sheets, rack and cabinet PDFs, SLA reports and
labels still have a layout of their own.

The hardware block of a device report and the hardware sheet use the same templates, so that they always agree. Memory is shown in GB, also when a BMC reports it in binary units.

## How long it takes {#limits}

A report is estimated before it is made (`api/object_report.py`): 1.6 ms for a table cell, 60 ms for an object with details, and half a second to start.

- Up to about 70 % of 30 seconds, it is made in the request. That is about 12,800 cells.
- Longer ones go to the `default` queue with 5 minutes ([`DANBYTE_REPORT_JOB_TIMEOUT`](../reference/settings.md#pdf-reports-danbyte_report_job_timeout)), about 130,000 cells. One for each user, and one at a time on the server. The rights are read again there.
- What would take still longer is refused at once, with what fits.

## Topology

The browser makes the drawing with the same function as **Export → PDF**, also for saved views, which are opened in a hidden frame one after another. The server never draws a map. It cleans the SVG and puts it on paper.

## The cover

The waves are one grey picture that is colored on the server, about a third of a second for an A4 page. The result is kept in `cache/report-covers/` of the media folder, and can be deleted. An own image is stored with the settings and not in the media folder, so that it is never served without a session. An SVG is rebuilt without scripts and outside links.

All times in a report are in the time zone of the user who makes it, also the date on the cover.

## Labels {#labels}

A [label](../features/label-templates.md) is rendered in the sandbox of the export templates, then cleaned with `nh3`, which removes scripts and unsafe links. The preview is in a frame without scripts. The size is part of the PDF, because a web page can't tell the print window which paper to use. That was tried with `@page` and doesn't work.

A short link has the tenant in it (`/l/<tenant>/<type>/<number>`), because numbers are only unique in a tenant.
