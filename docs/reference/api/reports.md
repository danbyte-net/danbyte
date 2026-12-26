---
icon: lucide/file-text
---

# Reports API

The endpoints behind [PDF reports](../../features/reports.md) and spec sheets. Every field with its type is in the [OpenAPI reference](../api.md) on your own Danbyte.

| Call | What it does |
|---|---|
| `GET /api/devices/report/`, `/api/prefixes/report/`, `/api/ips/report/` | What a report can have for you: `columns`, `group_by`, `sections`, `limits` |
| `POST` to the same | Makes the PDF |
| `POST …/report/?estimate=1` | How large it will be: `cells`, `pages`, `seconds`, `mode` (`now`, `background`, `too_large`) |
| `POST …/report/?print=1` | Answers `url`, a link for five minutes |
| `GET …/report/job/<token>/` | How far a large one is: `state`, `progress`, `url`, `detail` |
| `GET`, `POST /api/topology/report/` | The same for maps |
| `GET /api/devices/<id>/spec-sheet/` | A spec sheet. `variant=hardware` or `full`, `download=1`. Also for `virtual-machines` and `virtual-chassis` |
| `/api/sensitivity-labels/` | The labels |

```bash
curl -H "Authorization: Token $TOKEN" -H "Content-Type: application/json" \
  -d '{"filters": {"site": "…"}, "options": {"include_summary": true}}' \
  -o devices.pdf https://danbyte.example/api/devices/report/
```

## Body {#body}

| Field | Meaning |
|---|---|
| `ids`, `filters` | Which objects. `filters` are those of the list. Without `ids`, all that match |
| `sections` | Which sections for each object |
| `columns` | `{"list": […], "interfaces": […]}`. A custom field is `cf.<key>`. Unknown ones are left out |

| In `options` | |
|---|---|
| `title`, `paper` (`a4`, `letter`, `a3`), `orientation` | |
| `group_by` | Left out, prefixes are grouped by VRF. `null` gives one table |
| `include_summary`, `list_table`, `per_object`, `show_ips`, `last` | `last` is the number of journal and change log entries, 20 unless you set it |
| `sensitivity_label` | The id of a label |
| `cover`, `cover_title`, `cover_subtitle`, `cover_project` | An empty `cover_subtitle` leaves it out |
| `cover_background` | `default`, `waves`, `plain`, `upload` or `none` |
| `cover_colors` | `horizon`, `wave` and `crest`, all three as `#rrggbb` |

| Answer | When |
|---|---|
| 202 | It is made in the background. Ask `status` until `state` is `done`. The file is kept for an hour |
| 400 | Over a limit. The text says what fits |
| 403 | No *view* on the kind of object |
| 429 | You have one in the background already |
| 503 | It took too long. Try again, or with less |

## Maps {#maps}

`views` is a list of 1 to 20, each with `svg` (the drawing), `title`, `filters`, `device_ids` (at most 2,000) and `view`, the id of a saved view or `null`. The server doesn't draw maps: send the
drawing.

`options` also takes `toc` (`true`, `false`, or `null` for from two chapters), `dividers` (`auto`, `full`, `compact`), `output` (`pdf`, `zip`), `title_block` and `diagram_orientation`.
