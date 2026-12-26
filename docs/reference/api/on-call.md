---
icon: lucide/phone-call
---

# On-call API

The endpoints behind [on-call](../../monitoring/on-call.md). Every field with its type is in the [OpenAPI reference](../api.md) on your own Danbyte. This page has the rules that one can't say. How it is worked out is in [On-call: how it works](../../architecture/on-call.md).

## Rights

| Right | Gives |
|---|---|
| View *On-call teams* | The teams, the schedule, and **name, phone and email of the people on call**, also without the right on contacts |
| Change *On-call teams* | The team, its rotations and its shifts |
| *On-call absences* | Who is away. Its own right, because an absence counts in every team |

- You can only name a contact that you may view, or that is already in a team you may view.
- With [site separation](../../access/site-separation.md) a team can belong to a site. A right limited to sites then writes the teams of those sites, and only reads absences.

## Who is on call

| Call | What it answers |
|---|---|
| `GET /api/oncall/current/` | Who is on call now, per team: gaps first, then who is on call, then teams outside their hours |
| `GET /api/oncall/schedule/?from=2027-01-01&to=2027-01-31` | Every span of every team. Both days are included, at most 100 days. `team=<id>` can be repeated |
| `GET /api/oncall/gaps/?days=30` | When nobody can be reached, from now on, 1 to 100 days |

```bash
curl -H "Authorization: Token $TOKEN" https://danbyte.example.com/api/oncall/current/
```

- A `state` is `on`, `gap` (nobody can be reached) or `off_hours`.
- The `reason` of a gap is `nobody` (nothing is planned), `away`, `account_off` (the login of the contact was deleted or turned off) or `no_email`. `contact` is then the person it should have been.
- `source` is `rotation`, `shift`, `cover` or `away_cover`. When somebody stands in, `instead_of` is the person who is away.
- Days in `from` and `to` are days in your own time zone. Times in the answer have their offset.
- In `current/`, `next` is the next time somebody else is on call. `end` is empty when nothing changes in the next 100 days.
- `uses_fallback` says that an alert would go to the fallback now.
- A deleted contact still has its name in the past. Its `id` is empty.

## Plan it

| Call | What it does |
|---|---|
| `/api/oncall/teams/` | `name` and `fallback_id` are required. `search`, `tag` and `picker=1` as in other lists |
| `/api/oncall/rotations/` | `team_id`, `starts_on`, `handover_time`, `turn_days` (1 to 90), and `member_ids` in order, 1 to 50 |
| `/api/oncall/shifts/` | `team_id`, `contact_id`, `start`, `end`, `is_cover`, `note`. Filters `team`, `from`, `to` |
| `/api/oncall/absences/` | `contact_id`, `start`, `end`, `cover_id`, `note`. Filters `contact`, `from`, `to` |
| `POST /api/oncall/people/` | `{"user_id"}` answers the `id` and `name` of the contact of a person, and makes it when there is none. Making one needs the right to add contacts |

- To change a rotation from a later day, add a new one with that `starts_on`. The old one ends there, and the days before stay as they were.
- `hours` has the form of the business hours of a contact: `{"0": [["08:00", "16:00"]]}` is Monday from 8 to 16. Empty is always.
- An empty `timezone` is the time zone of the tenant. `effective_timezone` is the one that counts.
- Rotations and shifts are in the change log of their team.
- A contact that a team needs can't be deleted. The answer is 409 and names the team. The same goes for somebody who covers an absence that isn't over.

Teams and absences can be [imported and exported](import-export.md). Rotations and shifts can't.

## Settings

`oncall_badge` and `oncall_badge_hide_empty` are in `/api/tenant-settings/`. `current/` answers them as `enabled` and `hide_when_empty`. Without a team, `enabled` is always false.
