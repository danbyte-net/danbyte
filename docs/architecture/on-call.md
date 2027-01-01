---
icon: lucide/phone-call
---

# On-call: how it works

How Danbyte decides who is on call, and why. For developers of Danbyte. The endpoints are in the [On-call API](../reference/api/on-call.md).

| Module in `oncall/` | What it does |
|---|---|
| `schedule.py` | The rules. No database, and no "now" of its own |
| `roster.py` | Reads teams from the database, in a constant number of queries, and gives them to the rules |
| `turns.py` | Writes down who was on call, every minute |
| `steps.py` | Who is asked about an alert, when, and the sending |
| `mail.py` | What the mails say |
| `reach.py` | Whether alerts reach a person, and the test mail |
| `takeover.py` | Taking over from the person on call, and giving it back |
| `handover.py`, `handover_api.py` | Handing over one's own turn: the request and its answer |
| `stepaway.py` | Saying that one can't be on call, and being back |
| `links.py` | The links of the mails, to acknowledge and to answer a hand-over: four public endpoints |
| `feed.py` | The calendar link: a public file. `core/ical.py` writes the format |
| `api.py`, `alerts_api.py` | The API |

The schedule, the badge, the gaps and the job all ask the same function, so they can't disagree.

## From rules to spans {#spans}

Every moment at which the answer can change cuts the window into pieces: a handover, the start or end of a shift, of an absence, or of the hours of the team. Within a piece nothing changes, so it is decided once, at its start. Pieces with the same answer are joined again.

The spans are `[start, end)` in UTC. They cover the whole window and never overlap. `tests_schedule.py` checks this for 400 random teams.

## Who wins {#overlap}

1. Outside the hours of the team: `off_hours`.
2. A cover, then a shift, then the rotation.
3. Two of the same kind: the one that starts last. When they start together, the newest.
4. Is that person away: the cover named in the absence. Without one, or when the cover is away too, the standby of the turn, then the next in the rotation who isn't away. A shift planned by hand has no next.
5. Can that person not be reached: a gap.

Rotations with the same `name` are one line, and in it the one with the newest `starts_on` counts from its own first handover. Until then the last turn of the old one goes on. That's why a change from a later day is a new row: the days before it keep their answer.

Lines with other names count beside each other, each in its own `hours` on the clock of the team. When several have the same moment, one with hours goes before one without, then the first by name. The name is what ties a line together, so a rename in the API goes to all its rows and to the turns written down.

## Clock changes {#clock}

A turn starts at `first day + n × days`, at the handover time **on the clock of the team**. It is not a number of hours. A turn over a clock change is an hour shorter or longer, and the handover stays at 08:00.

| Case | The moment |
|---|---|
| The time doesn't exist (02:30 in spring) | The moment the clock jumps |
| The time comes twice (02:30 in autumn) | The first |

The hours of a team follow the same rule. `instant()` is the only place that turns a clock time into a moment.

## Gaps {#gaps}

A gap is time in the hours of the team when nobody can be reached: `nobody`, `away`, `account_off`, `no_access` (the account lost the tenant, so it doesn't get its alerts either) or `no_email`.

Somebody who is away is passed over, because that is planned. Somebody without an email address or with a login that is turned off is **not**. The turn becomes a gap, and it shows. Otherwise the next person would be on call without knowing it.

## The past {#past}

`oncall_turns` runs every minute and writes `OnCallTurn` rows, with the name of the person copied. The schedule uses them until now, and the rules from now on. So a changed rotation doesn't change who was on call last week, and a deleted contact keeps its name there.

- A row grows while the answer stays the same. A new row only starts when it changes.
- The rows of the teams are locked with `SKIP LOCKED`. A second worker in the same minute skips them and writes nothing twice.
- After a stop, the job fills in what it missed from the rules as they are then, at most 31 days back.
- Tenants that are turned off are left out.

## Contacts that are deleted {#contacts}

A fallback, a second, a member of a rotation, or somebody with a shift or cover that isn't over can't be deleted. The answer names the team. Somebody who covers an absence that isn't over can't be deleted either. Without this the delete would leave a hole that nobody sees.

Shifts that are over don't hold a contact. Neither does a rotation, two days after a newer one took over: two days, because the old one can go on into the first day of the new one, in any time zone.

## Alerts {#alerts}

A mail channel with on-call teams sends its alerts to the person on call. The alert engine calls `steps.begin()` for alerts that open, get worse or escalate. Each alert that passes the filters of the channel gets one `OnCallAlert` row per team.

| Step | Who | When |
|---|---|---|
| 1 | The person on call | At once |
| 2 | The standby of the turn (`OnCallMember.standby`), or who covers for them | `step_minutes` after the mail of step 1 was sent |
| 3 | The second: `OnCallTeam.second` or who covers for them, or the next in the rotation who isn't away. Nobody with `skip_second` | `step_minutes` after step 2 |
| 4 | The fallback, or who covers for them | `step_minutes` after step 3. Then it is done |

- When the turn changes and nobody has acknowledged, the steps start again with the person on call now, in a new round. Once for each alert and team (`OnCallAlert.handed_over`), and only for an alert that opened in the turn that just ended, so an alert that nobody takes doesn't come back every morning. Closed hours and gaps in between don't count as a turn. Problems that a user reported don't do this.
- A gap goes to the standby and then to step 4. A team outside its hours that uses its fallback starts at step 4. A team that waits starts at step 1 when its hours start.
- The calendar and the list of gaps say who gets the alerts with `steps.who_gets()`, from the same `who_now()` that step 1 uses.
- "Nobody acknowledged yet" is only in a mail when somebody had the alert before in that round (`mail._nobody_before()`).
- A chosen second who is away without a cover is passed over. A fallback who is away without a cover is asked all the same, as nobody comes after them.
- A step without anybody is passed over: the one after it comes at that moment.
- Somebody without an address, or with an account that is off, is skipped, and the row says why. The next step follows at once.
- A step to a person who already got that alert at the same step from another team is skipped.
- Nobody gets reminders through on-call. The other recipients of the channel keep theirs.

Every minute, `alert_maintenance` looks at all open rows. They stop when the alert is acknowledged, silenced, in maintenance, flapping or explained by a root cause, when monitoring of the address is paused, or when the team is on no mail channel any more. When that is over and the alert is still open, they start again at step 1, in a new `round`. A resolved alert is closed, and those who got a mail about it hear that it is over: not outside the hours of a team that waits, and not who was asked as the person on call or the standby and isn't any more.

A problem that a user reported goes through the same steps, without a channel. What is different is in [Problems](problems.md#on-call).

While mail is off, the rows wait where they are. In a tenant that is turned off or being deleted, nothing is planned and nothing is sent.

## Sending {#sending}

Planning and sending are apart, so nothing is locked while a mail server answers.

1. **Plan.** Under one advisory lock per tenant, each message is written as an `AlertDelivery` with the status `queued`. The number of queries is the same for 4 alerts and for 200.
2. **Claim.** A short transaction under the same lock takes everything queued for one person and marks it `sending`. It is saved before the mail goes out.
3. **Send**, outside any transaction: one mail with all of it.
4. **Write down** the result. The time until the next step starts here.

A person gets one mail a minute. What comes in between waits for the next one. That an alert is over waits up to 5 minutes for others, unless another mail goes to that person before that. A test mail doesn't count. A mail about only [reported problems](problems.md#on-call) doesn't hold up one about an alert.

Two workers can't send a step twice: the lock is held while a step is planned and while it is claimed, and a unique constraint on alert (or problem), team, round and step refuses a second one.

| When | Then |
|---|---|
| The process dies between claim and result | After 5 minutes the message is sent again. **If it died after the mail server took the mail, the person gets it twice.** That is on purpose: the other choice is an alert that nobody gets. After 3 times it has failed |
| The mail server refuses the address or the mail for good (5xx) | `failed`. The next person is asked at once |
| It refuses it for now (4xx), or something unknown goes wrong | Again the next minute, 3 times. Then `failed` |
| The server can't be reached, refuses the login, or doesn't support the encryption that is set | Again every minute, as long as the alert is open. The steps go on in time, so once it answers, several people can get the alert at once. See below for who is off duty by then |
| Nobody of the team could be reached | The steps start again after an hour, until somebody got the alert or it is over |

**What waited is looked at again.** A message that is more than a minute old is checked before it is claimed (`_outdated`). When its team waits for its hours by now, or its person was asked as on call or standby and isn't any more, it is `skipped`. The steps of that alert then start again with who is on call now, in a new round, and what else waited for them is `skipped` too. Not when that person already has the alert: then only the next step comes at once. Each look takes messages out of the queue and adds none that are old enough to be looked at, so it ends.

The ordinary recipients of the channel get their mail as before. An address that just got the same alert as the person on call is left out of it.

`AlertDelivery` and `OnCallAlert` are not in the change log: they are a log themselves, one row per message. Changes to a team and to a channel are in it, also the teams, sites, roles and tags of a channel.

## Whether alerts reach somebody {#reach}

`reach.py` asks what the steps ask: `steps.who_now`, `teams_with_mail`, `mail_on` and `roster.unreachable`. So the test and a real alert can't disagree.

| `code` | `blocks` | |
|---|---|---|
| `no_server`, `no_channel`, `account_off`, `no_access`, `no_email` | Yes | No alert gets there until it is fixed |
| `away`, `off_hours`, `not_now` | No | Not at this moment. `until` is when that changes |

- Only somebody of the team can be picked, by the same rule as for a take-over. Everybody else gets the same answer as an id that doesn't exist.
- `away` is only told to who may view absences. Who may not reads `not_now`.
- The name of the sender is in the mail, or "Another user" when the reader may not see that person.
- The line on top of the on-call page comes from `mail_problems` in `alerts_api.py`. `effective_settings.mail_works` says whether mail can be sent: it is on, and there is a server or an `EMAIL_BACKEND` that doesn't only print or save. The same function stops alert mails and tests, so nothing that was only printed counts as sent.
- `NotificationChannel.last_error` is why the last message of a channel failed, of any kind. It has our own sentence or the reply of the mail server, never the address or token of a receiver.
- One test a minute to a person and five to a team, counted in `AlertDelivery` under a lock on the team.

## Microsoft Teams {#teams}

`oncall/teams.py`. Everything goes through the webhook of the channel, so there is no Teams app to install.

- A mention is an `msteams` entity on the Adaptive Card. Its id is the preference `teams_address`, or else the email address of the contact.
- **Acknowledge** opens `/alerts?ack_ids=…`, which asks to sign in and to confirm. The link in a mail belongs to one person; everybody in the
  channel sees this one, so it carries no right of its own. More than 40 alerts don't fit in an address, and get no button.
- When the person on call can't be found out, the alert goes out without a mention.
- Messages about turns (`oncall_turns` on the channel) and reported problems (`oncall_problems`) come from the job that runs every minute. A
  `ChannelPost` per channel, team and moment keeps one from being sent twice. One that fails is removed again, and tried for an hour.
- The same person before and after closed hours is no change. With several rotations there is a message at each change between them.

## PagerDuty {#pagerduty}

`monitoring/pagerduty.py` talks to PagerDuty, `monitoring/pagerduty_sync.py` keeps both sides the same. The addresses are fixed per region, and
every call goes through the outbound guard (`core/ssrf.py`).

A `PagerDutyIncident` is written before an alert is sent, and deleted once PagerDuty has heard that it is over. It belongs to one channel. So what
comes back can only touch what that channel sent, also when another tenant has the same `dedup_key`.

| Field | |
|---|---|
| `sent_at` | When it was sent. An older acknowledgement is about another outage |
| `acked_at` | Both sides have it. Empty while the alert is acknowledged: PagerDuty has still to be told |
| `cleared_at` | When it was taken back here. An older acknowledgement in PagerDuty doesn't count any more |
| `seen_at` | The last acknowledgement that was read, so it counts once |
| `over_at` | The alert is over and PagerDuty didn't take that yet |

**To PagerDuty.** `write_back` is registered for every check (`ANY` in `monitoring/external/hooks.py`) and queues a job after commit. The
event goes to the Events API with the integration key, so it needs no API key. The `danbyte-pagerduty` job of every minute sends what failed. The
end of an alert is tried again for a day, but not when the same check has a new alert: it has the same key, and would be closed with it.

**From PagerDuty.** PagerDuty could call Danbyte with a webhook, but then Danbyte would have to be reachable from the internet. So it asks, in the
same job, and only for channels with an API key and open alerts nobody acknowledged. It reads the incidents that are acknowledged, newest first, up
to 10 pages of 100.

- An incident that groups several alerts has no `incident_key`. Its alerts are read, for at most 40 incidents a round, and kept for a day.
- Only a person counts. An event, also one from Danbyte, acknowledges as the service. With `source="pagerduty"` this is why nothing goes round.
- The `Date` of the answer corrects for a clock that is off.
- The alert is locked and looked at again before it is acknowledged. One that closed meanwhile stays as it is.
- Two channels can report the same alert. The other one is told, and then the first too, as both may be in one account.

**When it fails.** A 429 waits as long as PagerDuty asks, between 1 and 15 minutes and longer each time. A refused key waits 15 minutes, or until the channel is
saved. `sync_error` on the channel has one of our own sentences, never what PagerDuty or the network said, as that can repeat a key. A round stops
after 45 seconds and takes the channels in random order.

**Reported problems** have the same rows and job. The key has the moment the team was asked in it, so each time is an incident of its own:
PagerDuty calls again when a problem is handed over or opened again. What a problem should have there is worked out each time from the problem as it
is, so nothing is lost when a job is. **Only for** and the severity of the channel don't count for problems, as in Teams.

## Mails about turns {#handover}

`_turn_mails` in `oncall/steps.py` looks nine days back and ahead: what was comes from `OnCallTurn`, what comes from the plan as it is now. Hours the team doesn't work don't end a turn, so somebody who goes on in the morning gets no mail. Time with nobody on call does.

With several rotations the turns are counted per rotation, and per shift planned by hand: somebody who has the days for a week has one turn, whoever has the nights. Who goes straight on from one to the other gets no mail that a turn began or ended.

| `reason` | Goes out | Sent once by |
|---|---|---|
| `before` | From 24 hours until 1 hour before | `turn_at`, the start: a turn that moves is announced again |
| `handover` | In the hour after the start, while the person is still on call | A mail since the start |
| `ended` | In the hour after the end, unless the person is on call again | A mail since the end |

With `workday_mails`, `oncall/workday.py` moves the moment: `before` to the start of the last workday on an earlier day, the others to when the person is next at work. A day on the holiday calendar of the team is no workday. The hours are those of the contact, then of the profile, then Monday to Friday 08:00 to 17:00 on the clock of the team. Nothing is queued to wait: every minute asks again, so a change of the plan counts until the mail goes out.

`changed` goes out when somebody takes over or gives back, whatever the team chose, to those it concerns but for whoever did it. It says who is on call when it is sent. Who got one gets no `handover` or `ended` mail for the same change.

A `before` mail that couldn't be sent until the turn had begun is skipped.

## The acknowledge link {#link}

The link in a mail works without signing in, on a phone at night. So the link itself is the key, and these rules protect it:

- 32 random bytes per mail. Only their SHA-256 is stored.
- The token is after the `#` of the address. Browsers don't send that part, so it is in no log and no referrer. The page sends it in the body of a POST.
- `look/` changes nothing, because mail scanners open links. Only `POST acknowledge/` does.
- It ends after 7 days, when all its alerts are resolved, when the contact isn't part of one of those teams any more, when its address changed, when its account is off, and when the tenant is off or being deleted.
- A token that is wrong, ended or somebody else's gets the same 404. An answer never says which.
- At most 60 requests a minute from one address, right or wrong.
- No session, cookie or tenant of the visitor is read. So there is nothing for a CSRF attack to use.
- The answer has the check, the target, the severity, the times and who acknowledged. No notes, ids or email addresses. For a reported problem it has its number, the object and the text that stood in the mail.

An acknowledgement goes through `alerts.set_acknowledged` like any other, with the contact in `acknowledged_by_contact`. The change log of the address names the contact.

Whoever forwards the mail forwards the right to acknowledge its alerts, and nothing else.

The link that answers a hand-over follows the same rules, in `links.hand_over_look` and `links.hand_over_answer`. It has the same kind of token, and shares the limit of 60 requests a minute. It opens only the requests of its own mail, and ends when the request ends instead of after 7 days: a turn can be weeks away.

## Handing over one's own turn {#hand-over}

Somebody of the team may hand over their own turn with *view* alone. The other person says yes first, because a turn that somebody doesn't know of is worse than one that stays where it is.

- `OnCallHandOver` is only the request. While it is `open` it changes nothing: the rules never read it. A yes makes the same cover as a take-over.
- **The turn** is one entry of the calendar: the same answer without a break, but for the hours the team doesn't work. A cover in the middle of a week makes three turns, and with several rotations each day or night is one. So the cover never takes time that is somebody else's. A turn that nobody comes after is handed over for 7 days.
- **One lock.** Asking, answering, withdrawing and taking over all lock the row of the team first, and read everything after that. Of two answers the first counts, and the second hears that the request has ended.
- **Before a yes** all of it is asked again: the rest of the turn is still the asker's, and the person asked is still in the team, can be reached and isn't away in that time. Being away or without an email address refuses the yes and keeps the request open, as that can be mended.
- **It ends by itself** when the turn is over, when somebody else has it, and when the person asked left the team or has no account any more. The job that writes down turns looks every minute and writes `ended`, so a request doesn't come back when the plan is changed back. Reading and answering look too, so that minute doesn't matter. Nobody gets a mail about it: the turn is where it was.
- One request is open per turn. Asking somebody else withdraws the first, and its mail if that isn't sent yet.
- The person asked needs a way to answer: a mail, or an account that may view the team while email is turned off. Without one the request is refused at once.
- With `hand_over_unasked` on the team, or the right to change it, the turn goes over at once. The row is then made as `accepted`, for the mail and the history. The constraints and sites of the permission say for which teams, as for any right. No built-in group has it.
- Who asked, who declined and who withdrew are in the change log of the team. An answer from the mail names the contact.

| `reason` of the mail | To | |
|---|---|---|
| `asked` | The person asked | With the link that answers |
| `answered` | The one who asked | A yes or a no |
| `given` | The new person, when nobody was asked | |
| `away`, `back` | See [below](#step-away) | |

They go out when mail is on, also when the team is on no email channel: they are about these two people, not about alerts. Whoever got one, or decided it, gets no other mail that the same turn is over or begins. The mail of the day before is left out when that was less than a day before the turn.

## Saying that you can't be on call {#step-away}

A team can let people do this themselves (`OnCallTeam.self_away`, off by default). It counts at once and asks nobody: somebody who can't be on call isn't on call, whether another person agrees or not. The server asks for the setting, not only the page.

- It is **time away** (`OnCallAbsence`), so the calendar, the gaps and the history treat it like any other. Two fields make it narrower. `team` limits it to one team; empty is every team, as before. With `skip_next` only the standby stands in, never the next in the rotation, who hasn't agreed to anything. Without a standby there is a gap, and a gap already goes to the fallback. A cover that a planner sets later still wins.
- `OnCallHandOver` is the row beside it, with the state `away` or `back` and no `contact`. It carries the mails, and lets the person come back without the right to change times away.
- **Who gets the alerts** is found by running the rules twice, with and without the time away. The form shows it before anything is saved, with why somebody can't be reached. It is a warning and never refuses.
- **An alert that nobody has acknowledged** goes to the new person in the next minute instead of after the minutes of a step (`steps.ask_now`). Not when they were asked already in this round.
- **Mails.** Whoever gets the alerts hears it at once (`turn_at` is when that begins). The rest of the team, and the fallback when the standby has it, hear it in their working hours, by the same rules as the [mail of the day before](#handover). One row per person, so never two mails. `tell_others` looks every minute, for 9 days.
- **Back** ends the time away now, or removes it when it hadn't begun. Those who were told are told, and a mail that still waits is dropped.

Nothing asks why somebody is away. The form, the mails and the change log only say *away*.

## The calendar link {#calendar}

A calendar program can't sign in and can't send a header, so the address is the key. `GET /api/oncall/calendar.ics?key=…` is public, and these rules protect it:

- 32 random bytes. Only their SHA-256 is stored, in `CalendarLink`. One link per account, tenant and team, so a new one ends the old.
- It opens this file and nothing else: no other endpoint takes the key. It only reads.
- **Every request asks again** who the link belongs to: the account is on, still has the tenant, the tenant is on, and the account may still view that team, by the same rights and sites as on the page. The file has no more than what they would see there.
- A key that is wrong, was removed, or has no right any more gets the same 404.
- At most 60 requests a minute from one address, right or wrong.
- `Cache-Control: private, no-store`, so no proxy keeps a copy.
- An API token can't make a link. It could end sooner than the link it made.
- The file has names of people, teams, rotations and holidays, and times. No phone numbers, email addresses, notes or ids of people.

**Logs.** The key is after the `?`, because Django writes only the path of a failed request. The nginx configurations don't log this path at all, and `deploy/gunicorn.conf.py` replaces the key with `***`. An nginx set up by hand needs the same `location` block. A proxy in front of Danbyte has its own log.

**What is in it.** The same rules and the same rows of the past as the schedule, from the first day of last month until six months ahead. Turns that only partly fall in that time are given whole, so an event doesn't change when the window moves on. An event is one span of the schedule: a cover in the middle of a turn makes three.

- Times are in UTC. Every program shows them on its own clock, so the file needs no time zones and a change of the clock can't move a turn. Holidays are whole days.
- The `UID` is made of the link's kind, the team and the start. The person isn't in it, so who takes over a turn changes the event and doesn't add one. When the start of a turn moves, the old event goes and a new one comes.
- Standbys are only given from now on: `OnCallTurn` has no standby. A gap is only given while it is still to come.
- Events are free time (`TRANSP:TRANSPARENT`): a week on call doesn't make a week of meetings impossible.
- Text is escaped and folded as RFC 5545 says. Control characters are taken out, so a name can't add a line.

## The tab Work {#work}

`oncall/open_work.py` answers what is open for teams. The problems come from `/api/problems/`; only the counts and the alerts have calls of their own.

- An alert belongs to a team when it has an `OnCallAlert` of that team, or when it is on a device or virtual machine that a [problem rule](problems.md) gives to the team. The second kind needs no channel, so a team without mails still finds its alerts. The rules are worked out in the database, only for objects with a firing alert.
- Being in a team opens no alert. Every row is one the reader may view on the page Alerts, and the name of the object is left out without *view* on it. Problems go by `problems/access.py`, where people of a team see its problems.
- An alert that a down upstream explains is left out, as on the page Alerts.
- The working site isn't applied. Whoever is on call has to see all of it, not only the site chosen in the menu.
- The badge asks for no more than before: `current/` has `open_work`, for the reader's own teams, counted up to 100. For somebody in no team nothing is counted.

## Rights {#rights}

- A rotation or shift is part of its team. Adding, changing or deleting one asks for *change* on the team and is logged on the team.
- Taking over (`oncall/takeover.py`) makes a cover that starts now. People of the team may do it for themselves with *view* alone, until somebody else would be on call by the plan. They are its rotations from now on, its shifts that aren't over, its second and its fallback. Everything more asks for *change*.
- Handing over one's own turn and saying that one can't be on call ask for *view* and that it is their turn, by the account of the contact. Only the account of the person asked answers a request, or the link of the mail. A superuser can't answer for them.
- A cover may be ended by who has it, by who would be on call without it, and with *change*. One that ran keeps its time, so the past stays right.
- Viewing a team shows name, phone and email of its people, also people who are hidden from the reader elsewhere. Who to call must not depend on the right on contacts.
- So a contact id is only taken when the writer may view that contact, or it already is in a team they may view. Otherwise somebody could put any id in a team to read its phone number.
- An absence reaches the teams of every site. A right limited to sites only reads it.
- The assistant can read teams and can't change anything on call.
