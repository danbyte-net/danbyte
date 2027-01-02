"""Sample renders of every email Danbyte sends, for Settings, Email, Preview.

An administrator sees what each mail looks like without waiting for an alert to
fire or a digest to run. Each builder calls the **real** one with example data,
so a sample changes with its mail. Links are those of this install: while its
address is not known the samples have none either, as the mails have none.

``core.tests_email_samples`` finds every function that writes a mail and fails
when no sample here runs it: a new mail gets a sample.

The example data is made in memory, so the preview works on a new install.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from types import SimpleNamespace

from django.utils import timezone

EXAMPLE_ID = "00000000-0000-4000-8000-000000000000"


@dataclass(frozen=True)
class Sample:
    key: str
    label: str
    group: str
    build: Callable[[], object]


def _name() -> str:
    from core.models import DeploymentSettings

    return DeploymentSettings.load().deployment_name or "Danbyte"


def _clock():
    from auth_api.user_prefs import Clock

    return Clock()


# ── example things ───────────────────────────────────────────────────────────

SITE = SimpleNamespace(name="Copenhagen")
CHANNEL = SimpleNamespace(name="Network operations", tenant=None, pk=EXAMPLE_ID)


def _device(name, site=SITE):
    return SimpleNamespace(pk=EXAMPLE_ID, name=name, site=site, site_id=EXAMPLE_ID)


def _ip(addr, dns="", device=""):
    return SimpleNamespace(ip_address=addr, dns_name=dns, prefix_id=None, prefix=None,
                           id=addr, assigned_device=_device(device) if device else None)


def _alert(**kw):
    base = dict(
        severity="critical", check_status="down", kind="tls_cert", template_id=None,
        template=None, opened_at=timezone.now() - timedelta(minutes=4), target_ip_id=EXAMPLE_ID,
        target_ip=_ip("203.0.113.10", "web01.example.net", "kbh-srv1"), detail={}, tenant_id=None)
    base.update(kw)
    where = getattr(base["target_ip"], "ip_address", "")
    return SimpleNamespace(**{"where": where, "address": where, **base})


def _named(name) -> dict:
    return {"template": SimpleNamespace(name=name), "template_id": EXAMPLE_ID}


def _moves(addr="203.0.113.10", device="kbh-srv1", steps=(("down", 540),), check="HTTPS",
           was="up"):
    """Status changes of one address, so many seconds ago."""
    now, ip, out = timezone.now(), _ip(addr, "", device), []
    for to, ago in steps:
        out.append(SimpleNamespace(
            id=None, target_ip=ip, target_ip_id=addr, kind="http", from_status=was, to_status=to,
            at=now - timedelta(seconds=ago), **_named(check)))
        was = to
    return out


def _digest_data():
    now = timezone.now()
    return {
        "tenant": SimpleNamespace(name="Example Tenant"), "since": now - timedelta(days=7),
        "now": now, "by_status": {"up": 128, "down": 3, "degraded": 2, "stale": 1}, "total": 134,
        "reachable_pct": 96, "down": 4, "by_severity": {"critical": 2, "warning": 3},
        "firing_total": 5, "explained_total": 2,
        "top_alerts": [
            _alert(**_named("HTTPS")),
            _alert(severity="warning", check_status="degraded", target_ip=_ip("203.0.113.22"),
                   **_named("ICMP"))],
        "transitions": [], "went_down": 3, "came_up": 5, "went_stale": 1,
        "chains": [("203.0.113.0/24", [{
            "label": "203.0.113.10 (web01)", "segments": [
                {"status": "up", "at": None}, {"status": "down", "at": now - timedelta(hours=6)},
                {"status": "up", "at": now - timedelta(hours=2)}]}])],
        "changes": 12, "certs": _cert_summary(),
        "tasks": {"overdue": 1, "due_today": 0, "due_week": 1, "rows": [
            {"title": "Replace the PSU in kbh-sw2", "board": "Operations", "assignees": "anna",
             "due": (now - timedelta(days=2)).date(), "overdue": True},
            {"title": "Label the patch panel", "board": "Operations", "assignees": "assigned",
             "due": (now + timedelta(days=3)).date(), "overdue": False}]},
        "coverage": {"expiring": 1, "expired_recently": 0, "warning_days": 60, "rows": [
            {"contract_number": "SNTC-48213", "manufacturer": "Cisco", "expired": False,
             "end_date": (now + timedelta(days=21)).date()}]},
    }


def _cert_summary():
    now = timezone.now()

    def row(endpoint, cn, days):
        return {"endpoint": endpoint, "subject_cn": cn, "fingerprint": "ab" * 16,
                "not_after": now + timedelta(days=days), "days": float(days)}

    return {
        "expired": 1, "expiring_critical": 1, "expiring_warning": 2, "declared_expiring": 1,
        "changes": 1,
        "buckets": {
            "expired": [row("web01.example.net:443", "example.net", -2)],
            "expiring_critical": [row("api.example.net:443", "api.example.net", 4)],
            "expiring_warning": [row("vpn.example.net:443", "vpn.example.net", 21),
                                 row("mail.example.net:993", "mail.example.net", 28)]},
        "declared": [{**row("", "internal-ca.example.net", 6), "object_type": "api.device"}],
        "recent_changes": [{"endpoint": "web01.example.net:443", "subject_cn": "example.net",
                            "fingerprint": "ab" * 16, "at": now - timedelta(days=1)}],
        "since": now - timedelta(days=7), "now": now,
    }


# ── sign-in ──────────────────────────────────────────────────────────────────

def _code():
    from auth_api.login_api import code_mail

    return code_mail("482913")


def _link(path):
    from core.public_url import public_url

    # These mails are only sent when there is an address to link to.
    return f"{public_url() or 'https://danbyte.example.net'}{path}?uid=SAMPLE&token=SAMPLE"


def _invite(known=False):
    from auth_api.login_api import invite_mail

    return invite_mail("jordan", _link("/set-password"), known=known)


def _reset():
    from auth_api.password_api import reset_mail
    from core import email as ek

    subject, text = reset_mail("jordan", _link("/reset-password"), _name())
    # A plain-text mail, drawn the way a mail client draws one.
    return subject, ('<!doctype html><html><head><meta charset="utf-8"></head><body style="'
                     'background:#fff;color:#18181b;padding:24px;"><pre style="white-space:pre-wrap;'
                     f'word-break:break-word;margin:0;">{ek.escape(text)}</pre></body></html>'), text


# ── planning ─────────────────────────────────────────────────────────────────

_TASK = f"/planning/{EXAMPLE_ID}/tasks/{EXAMPLE_ID}"


def _task(words):
    from planning.notifications import task_written

    due = _clock().day((timezone.now() + timedelta(days=2)).date())
    return task_written(facts=[
        ("Due", due), ("Status", "To do"), ("Board", "Operations"), ("Team", "Network"),
        ("What to do", "The left power supply of kbh-sw2 reports a fault. A spare is in the "
                       "storage room.")], path=_TASK, **words)


def _assigned():
    from planning.notifications import assigned_words

    return _task(assigned_words("Replace the PSU in kbh-sw2", "anna"))


def _queued():
    from planning.notifications import queued_words

    return _task(queued_words("Replace the PSU in kbh-sw2", "Network", False))


def _comment(named):
    from planning.notifications import comment_words

    return _task(comment_words(
        "Replace the PSU in kbh-sw2", "anna",
        "@jordan the spare has arrived.\nCan you do it on Thursday?", named=named))


def _change_late():
    from planning.notifications import late_change_mail

    return late_change_mail(SimpleNamespace(
        label="Management address of kbh-sw2", tenant=None,
        planned_for=(timezone.now() - timedelta(days=1)).date(),
        display=[{"label": "Primary IPv4"}, {"label": "Status"}]), None)


def _work():
    from planning.notifications import work_mail

    today = timezone.localdate()

    def task(title, days, status="To do"):
        return SimpleNamespace(title=title, tenant_id=None, tenant=None,
                               due_date=today + timedelta(days=days),
                               board=SimpleNamespace(name="Operations"),
                               status=SimpleNamespace(name=status))

    class Late(SimpleNamespace):
        def __str__(self):
            return "Delivery 14"

    return work_mail(
        None, [task("Replace the PSU in kbh-sw2", -2), task("Label the patch panel", 0),
               task("Check the UPS batteries", 4, "In progress")],
        [Late(from_name="Copenhagen", to_name="Aarhus", tenant_id=None, tenant=None,
              expected_on=today - timedelta(days=1))],
        [SimpleNamespace(label="Management address of kbh-sw2", tenant_id=None, tenant=None,
                         planned_for=today + timedelta(days=1))], today)


# ── change sets ──────────────────────────────────────────────────────────────

_SET = "New management network for the core switches"


def _planned():
    start = timezone.now().replace(minute=0, second=0, microsecond=0) + timedelta(days=1)
    return start, start + timedelta(hours=1)


def _set_facts(**kw):
    said = {
        "What it does": "Adds the prefix 10.20.0.0/24 and the VLAN Management at Copenhagen. "
                        "Changes 2 devices at Copenhagen.",
        "Reason": "The core switches are managed over the user network today.",
        "Sites": "Copenhagen", "Risk": "Medium", "Planned": _clock().span(*_planned()),
        "Expected impact": "No interruption expected",
        "Rollback": "Undo the set. The old addresses stay in place until Friday.",
        "Change number": "CHG0031337", "Asked by": "anna", **kw}
    return list(said.items())


def _set(words, **facts):
    from planning.change_set_mail import written

    return written(words, _set_facts(**facts), f"/change-sets/{EXAMPLE_ID}")


def _words(func, *args, **kw):
    """A sample of a change set mail, by the function that words it."""
    def build():
        from planning import change_set_mail

        return _set(getattr(change_set_mail, func)(_SET, *args, **kw))
    return build


def _set_site(what="approved"):
    from planning.change_set_mail import headline_of, site_title, site_written

    if what != "approved":
        return site_written(
            site_title(what, _SET, "Copenhagen"), "Copenhagen", _SET,
            [("Planned", _clock().span(*_planned())),
             ("Expected impact", "No interruption expected")],
            f"/planning/calendar?set={EXAMPLE_ID}", "You look after Copenhagen.", what=what,
            action="See it on the calendar")
    return site_written(
        headline_of(_SET, _clock().span(*_planned()), "No interruption expected", "Copenhagen"),
        "Copenhagen", _SET, _set_facts(), f"/change-sets/{EXAMPLE_ID}",
        "You look after Copenhagen.")


# ── deliveries ───────────────────────────────────────────────────────────────

class _Items:
    """The items of an example delivery, as far as a mail asks for them."""

    def __init__(self, states):
        self.states = states

    def values_list(self, field, flat=True):
        return self.states if field == "state" else ["device"] * len(self.states)


def _delivery(words, *, items=(), outside=False, days=2, state="sent", states=None, **kw):
    def build():
        from deliveries import notify
        from deliveries.models import DeliveryItem

        some = list(states or [DeliveryItem.PENDING] * 3)
        d = SimpleNamespace(
            pk=EXAMPLE_ID, from_name="Copenhagen", to_name="Aarhus", tenant=None, state=state,
            items=_Items(some), carrier="DHL", tracking="JD0146000071", reason="",
            expected_on=timezone.localdate() + timedelta(days=days))
        for k, v in kw.items():
            setattr(d, k, v)
        said = (notify.result_words(d, some) if words == "result_words" else
                notify.sent_words(d, "" if outside else "Anna Berg", outside=outside)
                if words == "sent_words" else getattr(notify, words)(d))
        if outside:
            return notify.mailbox_mail(d, said)
        return notify.written(d, _clock(), said, list(items), 0)
    return build


# ── monitoring ───────────────────────────────────────────────────────────────

def _channel(about):
    from monitoring.notify import channel_mail

    return channel_mail(CHANNEL, about)


def _alert_mail(event="firing", **kw):
    def build():
        from monitoring.notify import alert_about

        alert = _alert(**(kw or {"detail": {
            "cert_state": "expiring_critical", "subject_cn": "api.example.net",
            "not_after": (timezone.now() + timedelta(days=4)).isoformat(),
            "days_until_expiry": 4, "fingerprint_sha256": "cd" * 32}}))
        return _channel(alert_about(alert, event, alert.target_ip.ip_address))
    return build


def _alert_group():
    from monitoring.notify import alert_group_about

    return _channel(alert_group_about([
        _alert(kind="http"),
        _alert(target_ip=_ip("203.0.113.22", device="kbh-sw2"), severity="warning",
               check_status="degraded", kind="icmp"),
        _alert(target_ip=_ip("203.0.113.31", device="kbh-ap7"), severity="warning", kind="icmp"),
    ], "firing"))


def _root_cause():
    from monitoring.notify import _root_cause_text, root_cause_about

    now = timezone.now()
    incident = SimpleNamespace(
        pk=EXAMPLE_ID, device=_device("kbh-core1"), explained_count=3, already_alerted_count=0,
        reduced_count=1, detail={}, opened_at=now - timedelta(minutes=2), resolved_at=None,
        recovering_since=None)
    explained = [_alert(kind="icmp", target_ip=_ip(f"203.0.113.{n}", device=name))
                 for n, name in ((22, "kbh-sw2"), (31, "kbh-ap7"), (32, "kbh-ap8"))]
    return _channel(root_cause_about(
        incident, "opened", _root_cause_text(incident, "opened", "critical"), explained))


def _status_change():
    from monitoring.notify import status_changes_about

    return _channel(status_changes_about([
        *_moves(), *_moves("203.0.113.22", "kbh-sw2", (("up", 60),), "ICMP", "down")]))


def _status_digest():
    from monitoring.notify import status_digest_about

    now = timezone.now()
    return _channel(status_digest_about(
        [*_moves(steps=(("down", 1500), ("up", 900), ("down", 300))),
         *_moves("203.0.113.22", "kbh-sw2", (("degraded", 700),), "ICMP")],
        now - timedelta(minutes=30), now))


def _flapping():
    from monitoring.notify import flapping_about

    chain = _moves(steps=(("up", 610), ("down", 540), ("up", 420), ("down", 300), ("up", 180),
                          ("down", 60)))
    state = SimpleNamespace(
        target_ip=_ip("203.0.113.10", "web01.example.net", "kbh-srv1"), target_ip_id=EXAMPLE_ID,
        kind="tcp", status="up", **_named("HTTPS"))
    return _channel(flapping_about(state, "flapping", count=12, window_minutes=30, chain=chain))


def _digest():
    from monitoring.digest import digest_mail

    return digest_mail(_digest_data())


def _cert_digest():
    from monitoring.cert_digest import digest_mail

    return digest_mail(_cert_summary(), "Example Tenant")


def _engine(**kw):
    def build():
        from monitoring.scheduler import engine_about

        now = timezone.now()
        return _channel(engine_about(SimpleNamespace(name="Aarhus Outpost", last_seen_at=now),
                                     basis=now - timedelta(minutes=9), **kw))
    return build


def _prefix_full():
    from monitoring.utilization import prefix_about

    return _channel(prefix_about(SimpleNamespace(
        pk=EXAMPLE_ID, cidr="203.0.113.0/24", description="Office Wi-Fi", site_id=EXAMPLE_ID,
        site=SITE), 92, 90))


def _ports():
    from monitoring.port_utilization import _about

    rule = SimpleNamespace(condition="above", threshold_pct=90, name="Access switches",
                           get_condition_display=lambda: "At or above")
    return _channel(_about(rule, _device("kbh-sw2"), 94,
                           {"connected": 43, "reserved": 2, "total": 48, "virtual": 3}, False))


# ── agreements ───────────────────────────────────────────────────────────────

def _agreement():
    return SimpleNamespace(pk=EXAMPLE_ID, name="Office network", tenant=None)


def _figures(**kw):
    return {"availability": 99.71, "target": 99.9, "budget_left_s": -4980, "coverage": 98.6,
            "state": "breached", "incidents": 3, "budget_spent_pct": 290, "elapsed_pct": 70, **kw}


def _period():
    start = timezone.now().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    return SimpleNamespace(period_key=f"{start:%Y-%m}", figures=_figures(), period_start=start,
                           period_end=start + timedelta(days=30))


def _sla_breached():
    from dataclasses import replace

    from monitoring.sla_notify import agreement_about

    text = "Office network is at 99.71% against a target of 99.90%. Budget left: none."
    return _channel(replace(agreement_about(_agreement(), _period(), text),
                            subject="SLA breached: Office network"))


def _sla_burn():
    from dataclasses import replace

    from monitoring.sla_burn import burn_about

    since = (timezone.now() - timedelta(minutes=20)).isoformat()
    return _channel(replace(burn_about(
        _agreement(), {"long_min": 60, "short_min": 5, "burn": 14.4}, {"long": 16.7, "short": 21.0},
        "Office network is spending its error budget at 21x the sustainable rate. It lasts about "
        "a day at this rate.", since, "firing"), subject="SLA budget burning fast: Office network"))


def _sla_report():
    from monitoring.sla_notify import report_mail

    period = _period()
    return report_mail(_agreement(), period, period.figures)


def _sla_overview():
    from monitoring.sla_notify import overview_mail

    good = _figures(state="met", availability=99.98)
    rows = [(_agreement(), None, _figures()),
            (SimpleNamespace(name="Datacenter"), None, good),
            (SimpleNamespace(name="Internet"), None, good)]
    return overview_mail(rows, f"{timezone.now():%Y-%m}", 1)


# ── the rest ─────────────────────────────────────────────────────────────────

def _vulnerabilities():
    from vulnerabilities.notifications import compose, mail_about

    def row(vuln, host, kind="new", priority="fix_first", score=9.8, kev=False):
        return {"id": vuln + host, "kind": kind, "vuln_id": vuln, "priority": priority,
                "cvss_score": score, "cvss_severity": "critical", "kev": kev, "kev_due": None,
                "version": "17.9.4", "host_type": "device", "host": {"id": host, "name": host},
                "site_id": None}

    rows = [row("CVE-2026-20101", "kbh-core1", kev=True), row("CVE-2026-20101", "kbh-core2",
                                                              kev=True),
            row("CVE-2026-1188", "kbh-sw2", priority="high", score=8.1),
            row("CVE-2025-40233", "kbh-srv1", kind="kev", kev=True)]
    return _channel(mail_about(rows, compose(rows)[0]))


def _exceptions():
    from vulnerabilities.maintenance import expired_table_about

    return _channel(expired_table_about(
        [("CVE-2026-1188", "kbh-sw2", timezone.localdate() - timedelta(days=1), "anna", 1)], 1,
        named=True))


def _contract():
    from dataclasses import replace

    from api.support_coverage import contract_about

    today = timezone.localdate()
    contract = SimpleNamespace(
        pk=EXAMPLE_ID, contract_number="SNTC-48213", manufacturer=SimpleNamespace(name="Cisco"),
        end_date=today + timedelta(days=21), coverage=SimpleNamespace(count=lambda: 14))
    return _channel(replace(contract_about(
        contract, "expiring", "Support contract expiring: Cisco SNTC-48213", today)))


def _backup(ok):
    from backups.notify import admin_mail, backup_about

    now = timezone.now()
    about = backup_about(SimpleNamespace(
        status="success" if ok else "failed", schedule_id=EXAMPLE_ID,
        schedule=SimpleNamespace(name="Every night"), filename="danbyte-example.dbk" if ok else "",
        components=["database", "media"], target=SimpleNamespace(name="NAS in the rack room"),
        size=412 * 2**20, started_at=now - timedelta(minutes=6), created_at=now,
        steps=[{"name": "upload", "status": "failed"}],
        error="" if ok else "No space left on the backup target"))
    # A finished one goes to the schedule's channels, a failed one to the
    # administrators as well.
    return _channel(about) if ok else admin_mail(about)


def _restore():
    from backups.notify import admin_mail, restore_about

    return admin_mail(restore_about(SimpleNamespace(
        status="failed", backup=SimpleNamespace(filename="danbyte-example.dbk"),
        components=["database"], safety_backup_id=EXAMPLE_ID,
        steps=[{"name": "database", "status": "failed"}],
        error="The backup is of a newer release than this one")))


def _upgrade(ok):
    from core.upgrade_report import report_mail

    now = datetime.now().timestamp()
    base = {"version_from": "0.21.1", "version_to": "0.22.0", "trigger": "auto",
            "finished_at": now, "outcome": {"code": "new", "database": "migrated"}}
    return report_mail({**base, "state": "done"} if ok else {
        **base, "state": "failed", "step": "migrate",
        "error": "The database did not answer in time",
        "outcome": {"code": "restored", "database": "restored", "backup": "danbyte-example.dbk"}})


def _scheduler(back):
    from core.scheduler_watch import back_mail, stopped_mail

    now = timezone.now()
    since = now - timedelta(minutes=26)
    return back_mail(since, now) if back else stopped_mail(since, now)


def _relay_test():
    from core.email import relay_test

    return relay_test("Danbyte's email settings")


def _channel_test():
    from monitoring.notify import channel_test_about

    return _channel(channel_test_about(_alert(kind="icmp", severity="warning", target_ip=None,
                                              target_ip_id=None, opened_at=None)))


def _oncall(*rows, minutes=None):
    """An on-call mail to Anna. ``rows``: ``(reason, step, alert, incident)``."""
    from oncall.mail import compose
    from oncall.steps import Mail

    team = SimpleNamespace(name="Network", tenant=None)
    then = timezone.now() + timedelta(days=7)
    turn = {"start": timezone.now() + timedelta(days=1), "end": then, "waiting": 0, "rotation": "Night",
            "next": {"contact": {"name": "Carla Rossi"}, "start": then}}
    over = {**turn, "end": timezone.now(), "next": {**turn["next"], "start": timezone.now()}}
    return compose(Mail(
        contact=SimpleNamespace(user=None, name="Anna Berg", email="anna@example.com"),
        rows=[SimpleNamespace(
            pk=n, reason=reason, step=step, alert=alert, alert_id=n if alert else None,
            incident=incident, incident_id=EXAMPLE_ID if incident else None, team=team,
            team_id=EXAMPLE_ID) for n, (reason, step, alert, incident) in enumerate(rows, 1)],
        token="example", link_hash="", next_minutes=minutes, turns={
            (EXAMPLE_ID, "before"): turn, (EXAMPLE_ID, "handover"): turn,
            (EXAMPLE_ID, "ended"): over,
            (EXAMPLE_ID, "changed"): {**turn, "state": "on", "mine": False,
                                      "contact": {"name": "Carla Rossi"}}}))


def _problem(**kw):
    first = SimpleNamespace(reporter_name="Uma Larsen", text="Nobody can log in since lunch.")
    return SimpleNamespace(**{
        "pk": EXAMPLE_ID, "code": "P-123", "object_name": "kbh-srv4", "affected": "several",
        "site": SimpleNamespace(name="Copenhagen"), "site_id": EXAMPLE_ID, "team_name": "Servers",
        "created_at": timezone.now() - timedelta(minutes=2), "first_report": lambda: first, **kw})


def _oncall_hand_over(reason, state="open"):
    def make():
        from oncall.mail import compose
        from oncall.steps import Mail

        now = timezone.now()
        asker, asked = (SimpleNamespace(pk=1, user=None, name=name, email=f"{name.split()[0].lower()}@example.com")
                        for name in ("Anna Berg", "Carla Rossi"))
        row = SimpleNamespace(
            pk=EXAMPLE_ID, asker=asker, contact=asked, state=state, ACCEPTED="accepted", note="I am at the dentist.",
            start=now + timedelta(days=1), end=now + timedelta(days=8))
        return compose(Mail(
            contact=asker if reason == "answered" else asked,
            rows=[SimpleNamespace(
                reason=reason, step=None, alert=None, alert_id=None, incident=None, incident_id=None,
                hand_over=row, hand_over_id=EXAMPLE_ID, team_id=EXAMPLE_ID, team=SimpleNamespace(name="Network", tenant=None))],
            token="example", link_hash="", turns={
                (EXAMPLE_ID, "away"): {"start": row.start, "end": row.end, "instead": [{
                    "contact": "1" if state == "taker" else "2", "name": "Carla Rossi",
                    "problem": "", "start": row.start, "end": row.end}]},
                (EXAMPLE_ID, "changed"): {
                    "state": "on", "contact": {"name": "Anna Berg"}, "end": row.end}}))
    return make


def _oncall_problem():
    from oncall.mail import compose
    from oncall.steps import Mail

    return compose(Mail(
        contact=SimpleNamespace(user=None, name="Anna Berg", email="anna@example.com"),
        rows=[SimpleNamespace(
            pk=1, reason="on_call", step=1, alert=None, alert_id=None, incident=None, incident_id=None,
            problem=_problem(), problem_id=EXAMPLE_ID, team_id=EXAMPLE_ID,
            team=SimpleNamespace(name="Servers", tenant=None))],
        token="example", link_hash="", next_minutes=15))


def _problem_news(kind, text=""):
    def make():
        from problems.tell import reporter_mail, reporter_words

        report = SimpleNamespace(code="P-123", object_name="kbh-srv4", team_name="Servers")
        words = reporter_words(SimpleNamespace(kind=kind, text=text, problem=_problem()), report)
        return reporter_mail(words, report, "/problems?tab=mine")
    return make


def _problem_named():
    from problems.tell import named_mail

    return named_mail(_problem(), "Anna Berg", "@bo can you look at kbh-sw1 Gi1/0/24?")


def _oncall_ask(reason, step):
    return lambda: _oncall(
        (reason, step, _alert(kind="http"), None), minutes=15 if step < 3 else None)


def _oncall_many():
    return _oncall(("on_call", 1, _alert(kind="http"), None),
                   ("on_call", 1, _alert(target_ip=_ip("203.0.113.22", device="kbh-sw2"),
                                         kind="icmp", severity="warning"), None),
                   ("resolved", None, _alert(target_ip=_ip("203.0.113.31", device="kbh-ap7"),
                                             kind="icmp", resolved_at=timezone.now()), None),
                   minutes=15)


def _oncall_over():
    return _oncall(("resolved", None, _alert(kind="http", resolved_at=timezone.now()), None))


def _oncall_cause():
    incident = SimpleNamespace(
        pk=EXAMPLE_ID, device=_device("kbh-core1"), explained_count=3, already_alerted_count=0,
        reduced_count=1, detail={}, opened_at=timezone.now() - timedelta(minutes=2),
        resolved_at=None, recovering_since=None)
    return _oncall(("root_cause", None, None, incident))


def _oncall_test():
    from oncall.mail import compose_test

    return compose_test(SimpleNamespace(name="Network", tenant=None),
                        SimpleNamespace(user=None), "Carla Rossi")


_IN, _PL, _CS, _DE = "Sign-in", "Planning", "Change sets", "Deliveries"
_MO, _SL, _EQ, _SY = "Monitoring", "SLA", "Equipment", "Installation"

SAMPLES = [
    Sample("signin_code", "Sign-in code", _IN, _code),
    Sample("invite", "Invitation", _IN, _invite),
    Sample("password_link", "New password, sent by an administrator", _IN, lambda: _invite(True)),
    Sample("password_reset", "Forgotten password", _IN, _reset),
    Sample("task_assigned", "Task assigned to you", _PL, _assigned),
    Sample("task_queued", "Task for your team", _PL, _queued),
    Sample("task_comment", "Comment on a task", _PL, lambda: _comment(False)),
    Sample("task_mention", "Mentioned in a comment", _PL, lambda: _comment(True)),
    Sample("change_late", "Planned change is late", _PL, _change_late),
    Sample("daily_work", "Your work", _PL, _work),
    Sample("change_set_ask", "Approve", _CS, _words("ask_words", "anna")),
    Sample("change_set_ask_business", "Approve for the business", _CS,
           _words("ask_words", "anna", business=True)),
    Sample("change_set_approved", "Approved", _CS,
           _words("approved_words", "bob", [("bob", "Fine by me. Tell the service desk.")])),
    Sample("change_set_sent_back", "Sent back", _CS,
           _words("sent_back_words", "bob", "The gateway is missing from the prefix.")),
    Sample("change_set_withdrawn", "Approval withdrawn", _CS,
           _words("withdrawn_words", "bob", "The supplier moved the date.")),
    Sample("change_set_comment", "Comment", _CS,
           _words("comment_words", "sam", "Will the phones work while this goes on?",
                  about="Core switch 1")),
    Sample("change_set_mention", "Mentioned in a comment", _CS,
           _words("comment_words", "sam", "@anna will the phones work while this goes on?",
                  mention=True)),
    Sample("change_set_unapproved", "Merged without approval", _CS,
           _words("merged_words", "anna", "The old network was down.")),
    Sample("change_set_past_rule", "Merged past a rule", _CS,
           _words("merged_words", "anna", "The serial number follows on Monday.",
                  rules=["Devices have a serial number"])),
    Sample("change_set_outside", "Merged outside the planned time", _CS,
           _words("merged_words", "anna", "The office was closed today.", outside=True)),
    Sample("change_set_quiet", "Nothing happens to it", _CS,
           _words("quiet_words", "It has been waiting for approval for 30 days.")),
    Sample("change_set_site", "Approved change at your site", _CS, _set_site),
    Sample("change_set_site_moved", "New time for a change at your site", _CS,
           lambda: _set_site("moved")),
    Sample("change_set_site_live", "A change at your site is live", _CS,
           lambda: _set_site("live")),
    Sample("change_set_site_off", "A change at your site is called off", _CS,
           lambda: _set_site("off")),
    Sample("delivery_sent", "On the way", _DE, _delivery("sent_words")),
    Sample("delivery_changed", "New date", _DE, _delivery("changed_words", days=5)),
    Sample("delivery_cancelled", "Cancelled", _DE,
           _delivery("cancelled_words", state="cancelled", reason="Ordered twice")),
    Sample("delivery_declined", "Declined", _DE,
           _delivery("declined_words", state="declined", reason="No room in the rack")),
    Sample("delivery_arrived", "Arrived", _DE,
           _delivery("result_words", state="delivered", states=["delivered"] * 3)),
    Sample("delivery_damaged", "Damaged or missing", _DE,
           _delivery("result_words", state="partly_delivered", states=["delivered"] * 11 + ["damaged"],
                     items=[["aar-sw3", ("Damaged", "down")]])),
    Sample("delivery_late", "Late", _DE, _delivery("late_words", days=-1)),
    Sample("delivery_mailbox", "To a site's shared mailbox", _DE,
           _delivery("sent_words", outside=True)),
    Sample("alert", "Alert", _MO, _alert_mail()),
    Sample("alert_resolved", "Alert resolved", _MO,
           _alert_mail("resolved", kind="http", check_status="up")),
    Sample("alert_group", "Grouped alerts", _MO, _alert_group),
    Sample("root_cause", "Root cause", _MO, _root_cause),
    Sample("oncall_alert", "On call: alert", _MO, _oncall_ask("on_call", 1)),
    Sample("oncall_second", "On call: alert to the second", _MO, _oncall_ask("second", 2)),
    Sample("oncall_gap", "On call: alert to the fallback", _MO, _oncall_ask("gap", 3)),
    Sample("oncall_many", "On call: several alerts", _MO, _oncall_many),
    Sample("oncall_resolved", "On call: alert resolved", _MO, _oncall_over),
    Sample("oncall_root_cause", "On call: root cause", _MO, _oncall_cause),
    Sample("oncall_before", "On call: your turn is coming", _MO,
           lambda: _oncall(("before", None, None, None))),
    Sample("oncall_handover", "On call: your turn begins", _MO,
           lambda: _oncall(("handover", None, None, None))),
    Sample("oncall_ended", "On call: your turn is over", _MO,
           lambda: _oncall(("ended", None, None, None))),
    Sample("oncall_changed", "On call: somebody took over", _MO,
           lambda: _oncall(("changed", None, None, None))),
    Sample("oncall_asked", "On call: somebody asks you to take a turn", _MO,
           _oncall_hand_over("asked")),
    Sample("oncall_accepted", "On call: your turn was taken", _MO,
           _oncall_hand_over("answered", "accepted")),
    Sample("oncall_declined", "On call: your turn was not taken", _MO,
           _oncall_hand_over("answered", "declined")),
    Sample("oncall_given", "On call: you were given a turn", _MO, _oncall_hand_over("given")),
    Sample("oncall_instead", "On call: you get the alerts of somebody who is away", _MO,
           _oncall_hand_over("away", "taker")),
    Sample("oncall_away", "On call: somebody is away", _MO, _oncall_hand_over("away")),
    Sample("oncall_back", "On call: somebody is back", _MO, _oncall_hand_over("back")),
    Sample("oncall_test", "On call: test", _MO, _oncall_test),
    Sample("oncall_problem", "On call: a reported problem", _MO, _oncall_problem),
    Sample("problem_taken", "Your problem is taken", _MO, _problem_news("taken")),
    Sample("problem_asked", "A message about your problem", _MO,
           _problem_news("asked", "Does it happen to everybody in the office?")),
    Sample("problem_solved", "Your problem is solved", _MO,
           _problem_news("solved", "The disk was full.")),
    Sample("problem_none", "Not a problem", _MO,
           _problem_news("not_a_problem", "The server moves to new hardware today.")),
    Sample("problem_named", "Mentioned on a problem", _MO, _problem_named),
    Sample("status_change", "Status changes", _MO, _status_change),
    Sample("status_digest", "Status changes, collected", _MO, _status_digest),
    Sample("flapping", "Flapping", _MO, _flapping),
    Sample("monitoring_digest", "Monitoring summary", _MO, _digest),
    Sample("cert_digest", "Certificate summary", _MO, _cert_digest),
    Sample("engine_away", "Monitoring engine doesn't answer", _MO, _engine(stalled=212)),
    Sample("engine_back", "Monitoring engine answers again", _MO, _engine(minutes=74)),
    Sample("sla_breached", "SLA alert", _SL, _sla_breached),
    Sample("sla_burn", "Error budget burning", _SL, _sla_burn),
    Sample("sla_report", "Period report", _SL, _sla_report),
    Sample("sla_overview", "Overview", _SL, _sla_overview),
    Sample("prefix_full", "Prefix nearly full", _EQ, _prefix_full),
    Sample("ports_full", "Ports filling up", _EQ, _ports),
    Sample("vulnerabilities", "New vulnerabilities", _EQ, _vulnerabilities),
    Sample("vulnerability_exceptions", "Exceptions expired", _EQ, _exceptions),
    Sample("support_contract", "Support contract ends", _EQ, _contract),
    Sample("backup_done", "Backup completed", _SY, lambda: _backup(True)),
    Sample("backup_failed", "Backup failed", _SY, lambda: _backup(False)),
    Sample("restore_failed", "Restore failed", _SY, _restore),
    Sample("upgrade_done", "Upgrade finished", _SY, lambda: _upgrade(True)),
    Sample("upgrade_failed", "Upgrade failed", _SY, lambda: _upgrade(False)),
    Sample("scheduler_stopped", "Scheduler has stopped", _SY, lambda: _scheduler(False)),
    Sample("scheduler_back", "Scheduler runs again", _SY, lambda: _scheduler(True)),
    Sample("test", "Test of the email settings", _SY, _relay_test),
    Sample("channel_test", "Test of a channel", _SY, _channel_test),
]
_BY_KEY = {s.key: s for s in SAMPLES}
TEMPLATE_KEYS = list(_BY_KEY)


def render_sample(key: str) -> tuple[str, str, str]:
    """``(subject, html_body, text_body)`` for one template key."""
    if key not in _BY_KEY:
        raise ValueError(f"unknown email template: {key}")
    subject, html, text = _BY_KEY[key].build()
    return subject, html, text
