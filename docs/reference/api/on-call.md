---
icon: lucide/phone-call
---

# On-call API

The endpoints behind [on-call](../../monitoring/on-call.md). Every field with its type is in the [OpenAPI reference](../api.md) on your own Danbyte. This page has the rules that one can't say. How it is worked out is in [On-call: how it works](../../architecture/on-call.md).

## Rights

| Right | Gives |
|---|---|
| View *On-call teams* | The teams, the schedule, and **name, phone and email of the people on call**, also without the right on contacts |
| View, for people of the team | [Taking over](../../monitoring/on-call.md#take-over) themselves until the turn ends, and giving it back |
| View, for the person on call | [Handing over](#hand-over) their own turn, when the other person accepts |
| View, for the person on call | [Saying that they can't be on call](#step-away), in a team with `self_away` |
| *hand_over_unasked* on *On-call teams* | Handing over their own turn without asking. Who may change the team can do that too |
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
- The `reason` of a gap is `nobody` (nothing is planned), `away`, `account_off` (the login of the contact was deleted or turned off), `no_access` (the login may not open this tenant any more) or `no_email`. `contact` is then the person it should have been.
- `fallback_reason` in `gaps/` says why the fallback can't be reached either: `account_off`, `no_access` or `no_email`.
- `source` is `rotation`, `shift`, `cover` or `away_cover`. When somebody stands in, `instead_of` is the person who is away.
- `rotation` is the name of the rotation that a span comes from. Empty for a shift, and in a team that has no names.
- `alerts_to` of a gap, in `gaps/` and `schedule/`, is who gets the alerts: `contact`, `role` (`standby` or `fallback`), `start`, `end`, and in `problem` why they can't be reached either. There is more than one when that changes before the gap ends, and none for a gap that is over.
- `holidays` in `schedule/` are the holidays in that time, with the `team_ids` that have them.
- Each of the `teams` in `schedule/` has its `timezone`, its `fallback` and `self_away`.
- Days in `from` and `to` are days in your own time zone. Times in the answer have their offset.
- In `current/`, `next` is the next time somebody else is on call. `end` is empty when nothing changes in the next 100 days.
- `cover` is set while a cover counts: its `shift_id`, and `instead_of`, who would be on call without it. `away` is the person whose turn it is by the plan, while they are away. `can_take_over`, `can_give_back`, `can_hand_over` and `can_step_away` say what you may do.
- `uses_fallback` says that an alert would go to the fallback now. `fallback` is who would get it: who covers while the fallback is away.
- `uses_standby` says that nobody who is on call can be reached, and an alert would go to the `standby` now.
- A deleted contact still has its name in the past. Its `id` is empty.

- `mail_ready` says that nothing keeps alerts from the people on call. When something does, `mail_problems` lists it, each with a `code` and the `teams` it is about. No `teams` means all. `mail_problem` is the first `code`.

| `code` | |
|---|---|
| `no_server` | Email is off, or there is no mail server |
| `server_failing` | A mail has waited for more than 5 minutes because it can't be sent |
| `no_channel` | The teams are on no channel that is turned on |
| `no_fallback` | The fallback of the teams can't be reached |
| `no_address` | The address of Danbyte isn't set, so mails have no button **Acknowledge** |

## Alerts

A mail channel with `oncall_team_ids` sends its alerts to the person on call, see [Channels](#channels).

| Call | What it answers |
|---|---|
| `GET /api/oncall/alerts/` | Alerts that went to people on call, newest first. Filters `team` and `state`: `open`, `acknowledged`, `resolved` |
| `GET /api/oncall/deliveries/` | The mails, newest first. Filters `alert`, `problem` and `team` |
| `GET /api/oncall/teams/<id>/test/` | The people of the team, and why an alert would not reach them now. Takes *change* on the team |
| `POST /api/oncall/teams/<id>/test/` | Sends a test mail to `contact_id`, somebody of the team. Left out: whoever gets an alert now. Takes *change* on the team. One a minute to the same person and five to a team, then 429 |

Both lists take *view* on the teams. Alerts that you may not view are left out.

| `status` of a mail | |
|---|---|
| `sending` | On its way, or tried again. `error` says why |
| `sent` | The mail server took it, at `sent_at` |
| `failed` | It can't be sent. The next person was asked |
| `skipped` | Not sent, for example because there is no address. `error` says why |

- `reason` is `on_call`, `standby`, `second`, `fallback`, `gap` (nobody was on call), `resolved`, `root_cause`, `before` (the day before a turn), `handover` (a turn begins), `ended` (a turn is over), `changed` (somebody took over or gave it back), `asked`, `answered` and `given` (a [hand-over](#hand-over)), `away` and `back` (somebody [can't be on call](#step-away)) or `test`. `step` is 1 (on call), 2 (standby), 3 (second) or 4 (fallback), and empty for a mail that isn't a step.
- `alert` is empty for a mail about a turn, a test and a root cause. `root_cause` then has the `id` and `name` of it.
- `steps` of an alert is the number of mails the steps sent. `minutes_to_ack` counts from `opened_at`.

In `test/`, `role` is the part of a person in an alert that opens now: `first`, `standby`, `second`, `fallback` or empty. Each of the `reasons` has:

| Field | |
|---|---|
| `code` | `no_server`, `no_channel`, `account_off`, `no_access`, `no_email`, `away`, `off_hours` or `not_now` |
| `blocks` | True: no alert reaches them until it is fixed. False: only not now |
| `until` | The end of `away` and `off_hours`, and the next turn for `not_now`. Can be empty |

`GET /api/monitoring/alerts/` has two fields for this:

| Field | |
|---|---|
| `oncall` | `state` is `waiting`, `acknowledged`, `stopped` (for example silenced) or `done` (everybody was asked). `next_at` and `next_contact` say who is next. Empty when no team is asked, or none that you may view |
| `acknowledged_by_contact` | `id` and `name`, when it was done from an on-call mail |

## Open work {#work}

| Call | What it answers |
|---|---|
| `GET /api/oncall/work/` | The `teams` to choose from, with `mine` for those you are in, and how many `problems` and `alerts` are open. `sees` says which of the two you may see |
| `GET /api/oncall/work/alerts/` | The open alerts of the teams: not acknowledged first, then the most severe, then the oldest. An alert as in `/api/monitoring/alerts/`, with its `teams` and the `object` it is on |

`team=<id>` can be repeated, and `team=all` is every team. Without it you get the teams you are in, or all when you are in none.
The open problems are at `GET /api/problems/?status=open&team=<id>`.

`open_work` in `current/` counts the open `problems` and `alerts` of the teams you are in, up to 100 of each. It is null when you are in none.

## Channels {#channels}

`/api/monitoring/channels/` takes these lists of ids. They read as `oncall_teams`, `sites`, `roles` and `tags`.

| Field | |
|---|---|
| `oncall_team_ids` | For `kind` `email`, `teams` and `pagerduty`. An `email` channel with teams can go without `recipients` |
| `site_ids` | The site of the device or virtual machine, else of the address, else of its prefix |
| `role_ids` | The role of the device or virtual machine |
| `tag_ids` | A tag on the address, its device or its virtual machine |

The last three are filters. Different ones must all match. Of one, any value is enough. Empty is no limit. They count for every message of the channel. A message about something without a place, such as a watched host name, doesn't match a channel with a filter.

## The acknowledge link {#link}

The button in an on-call mail opens `/acknowledge#<token>`. That page uses two calls. They need no login, only the token:

| Call | |
|---|---|
| `POST /api/oncall/acknowledge/look/` | `{"token"}` answers `contact_name`, `team_names` and `alerts`, and `problems` when the mail has reported problems. Changes nothing |
| `POST /api/oncall/acknowledge/` | The same, after acknowledging the alerts and taking the problems that are still open |

A token that is wrong or has ended answers 404 `This link has ended.` A link ends after 7 days, when all its alerts are resolved, or when the person left the team. More than 60 calls a minute from one address answer 429. All rules are in [how it works](../../architecture/on-call.md#link).

## Hand over your turn {#hand-over}

| Call | |
|---|---|
| `GET /api/oncall/teams/<id>/my-turn/` | Your turn: `start` and `end`, the `people` who can take it, each with a `problem` when they can't, `asks` (they have to accept first) and `waiting_for`. `at` is a moment in a coming turn. 400 when it isn't yours |
| `POST /api/oncall/teams/<id>/hand-over/` | Asks `contact_id`, with an optional `at` and `note`. Answers the request. Its `state` is `open`, or `accepted` when you may do it without asking |
| `GET /api/oncall/hand-overs/` | The open requests: those `for_me`, and those you asked for |
| `POST /api/oncall/hand-overs/<id>/answer/` | `{"accept": true}` or false. Only for the person asked |
| `DELETE /api/oncall/hand-overs/<id>/` | Withdraws your own request |

A request that has ended answers 400 `This request has ended.`, and one that isn't yours 404.

The button in the mail opens `/hand-over#<token>`. Its page needs no login, only the token:

| Call | |
|---|---|
| `POST /api/oncall/hand-over-link/look/` | `{"token"}` answers `contact_name` and `requests`. Changes nothing |
| `POST /api/oncall/hand-over-link/` | `token`, the `id` of the request and `accept` |

A token that is wrong or has ended answers 404 `This link has ended.` All rules are in [how it works](../../architecture/on-call.md#hand-over).

## Say that you can't be on call {#step-away}

Only in a team with `self_away` on, else 403.

| Call | |
|---|---|
| `GET /api/oncall/teams/<id>/my-turn/` | `can_step_away`, and `instead`: who would get the alerts, with `role` (`standby`, `fallback` or `cover`), times and a `problem` when they can't be reached. `until` asks for another end |
| `POST /api/oncall/teams/<id>/step-away/` | Counts at once. Optional `at` (a moment in a coming turn), `until` (else the end of the turn, at most 100 days) and `note`, which others can read |
| `GET /api/oncall/hand-overs/` | Also lists your own times away, with `state` `away` |
| `POST /api/oncall/hand-overs/<id>/back/` | You are on call again, at once |

It makes a time away with `team` and `skip_next` set. Both are read-only in `/api/oncall/absences/`.

## The calendar link {#calendar}

| Call | |
|---|---|
| `/api/oncall/calendar-link/` | Your own turns, in all teams you may view |
| `/api/oncall/teams/<id>/calendar-link/` | Everybody in one team |
| `GET /api/oncall/calendar.ics?key=<key>` | The file, for a calendar program. Needs no login, only the key |

- On the first two, `GET` answers `made_at`, which is empty without a link. `POST` makes one and answers its `path` once; the link you had stops working. `DELETE` removes it.
- They need a signed-in session. An API token gets 403.
- A key that is wrong or has ended answers 404 `This link has ended.` More than 60 calls a minute from one address answer 429. All rules are in [how it works](../../architecture/on-call.md#calendar).

## Plan it

| Call | What it does |
|---|---|
| `/api/oncall/teams/` | `name` and `fallback_id` are required. `search`, `tag` and `picker=1` as in other lists |
| `/api/oncall/rotations/` | `team_id`, `starts_on`, `handover_time`, `turn_days` (1 to 90), and `member_ids` in order, 1 to 50. `name` and `hours` for [several beside each other](#several) |
| `/api/oncall/shifts/` | `team_id`, `contact_id`, `start`, `end`, `is_cover`, `note`. Filters `team`, `from`, `to` |
| `/api/oncall/absences/` | `contact_id`, `start`, `end`, `cover_id`, `note`. Filters `contact`, `from`, `to` |
| `POST /api/oncall/teams/<id>/take-over/` | Somebody is on call from now on: `contact_id` (left out: yourself), `until` (left out: the end of the turn), `note`. With `instead_of_id` it is refused when somebody else is on call by now |
| `POST /api/oncall/teams/<id>/give-back/` | Ends the cover that counts now |
| `POST /api/oncall/people/` | `{"user_id"}` answers the `id` and `name` of the contact of a person, and makes it when there is none. Making one needs the right to add contacts |

- To change a rotation from a later day, add a new one with that `starts_on` and the same `name`. The old one ends there, and the days before stay as they were.
- `hours` has the form of the business hours of a contact: `{"0": [["08:00", "16:00"]]}` is Monday from 8 to 16. Empty is always.
- `holiday_calendar_id` is one of `/api/monitoring/holiday-calendars/`. It changes nothing in who is on call.
- An empty `timezone` is the time zone of the tenant. `effective_timezone` is the one that counts.
- `step_minutes` is the time until the next person gets the alert. `second_id` is who that is; empty is the next in the rotation.
- `before_mail`, `handover_mail` and `end_mail` send a mail the day before a turn, when it begins and when it ends. Only `handover_mail` is on unless you turn it off. With `workday_mails` they are sent in the working hours of the person only.
- Rotations and shifts are in the change log of their team.
- A contact that a team needs can't be deleted. The answer is 409 and names the team. The same goes for somebody who covers an absence that isn't over.

Teams and absences can be [imported and exported](import-export.md). Rotations and shifts can't.

## Several rotations {#several}

- Rotations of a team with different names count beside each other, at most 10. Each counts in its own `hours`, on the clock of the team. Empty is always.
- When several have the same time, one with `hours` goes before one without. Then the first by name counts.
- Rotations with the same name follow each other: the newest that has begun counts.
- A new `name` in a `PATCH` goes to all rotations of the old name. A name that another rotation of the team has is refused.

## Settings

`oncall_badge` and `oncall_badge_hide_empty` are in `/api/tenant-settings/`. `current/` answers them as `enabled` and `hide_when_empty`. Without a team, `enabled` is always false.
