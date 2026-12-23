"""Who was told of something and what became of the mail, kept with what it is
about and said in one line: a delivery's activity and a change set's.

A row per recipient holds ``recipient``, ``recipient_name``, ``address``,
``bell`` and ``mail`` (:class:`Mail`, "" when nothing is known)."""
from __future__ import annotations

from django.db import models


class Mail(models.TextChoices):
    """What became of the mail to one recipient."""

    SENT = "sent", "Email sent"
    FAILED = "failed", "Email failed"
    NO_ADDRESS = "no_address", "Email not sent: no address"
    TURNED_OFF = "turned_off", "Email not sent: turned off in their preferences"
    NO_SERVER = "no_server", "Email not sent: no mail server is set up"


#: They got one about the same thing minutes before; the bell was enough.
RECENT = "recent"

LABELS = {**dict(Mail.choices), RECENT: "Email not sent: they got one minutes before"}


def forget_address(collector, field, sub_objs, using):
    """``on_delete`` for the account of somebody who was told: their name
    stays, their address goes."""
    collector.add_field_update(field, None, sub_objs)
    collector.add_field_update(field.model._meta.get_field("address"), "", sub_objs)


def why_no_mail(user, pref: str) -> str:
    """Why ``user`` gets no mail of the kind ``pref`` turns off, or ""."""
    from auth_api import user_prefs

    if not (user.email or "").strip():
        return Mail.NO_ADDRESS
    try:
        return "" if user_prefs.get(user, pref) else Mail.TURNED_OFF
    except KeyError:
        return Mail.TURNED_OFF


def mail_state(ok: bool, tenant, site=None) -> str:
    """What became of a mail that was tried. Without a mail server Danbyte
    only prints it, which is not sending."""
    from django.conf import settings

    from core.effective_settings import effective_email

    if ok and not effective_email(tenant, site).smtp_host and (
            settings.EMAIL_BACKEND.endswith((".console.EmailBackend", ".dummy.EmailBackend"))):
        return Mail.NO_SERVER
    return Mail.SENT if ok else Mail.FAILED


def recipient(person, name: str, address: str, bell: bool, mail: str) -> dict:
    """One recipient for the reader. ``address``: "" when it is not theirs to
    read."""
    return {"person": person, "name": name,
            "address": "" if (person or {}).get("hidden") else address,
            "bell": bell, "mail": mail, "mail_label": LABELS.get(mail, "")}


def in_words(to: list[dict], about: str) -> dict:
    """``{"text", "told", "failed"}`` for the recipients told ``about`` it: "3
    people told that it was sent. 2 emails sent, 1 not sent."."""
    unsent = {Mail.FAILED, Mail.NO_ADDRESS, Mail.TURNED_OFF, Mail.NO_SERVER, RECENT}
    if len(to) == 1:
        one = to[0]
        verb = "not told" if one["mail"] in unsent and not one["bell"] else "told"
        text = f"{one['name']} {verb} {about}." + (
            f" {one['mail_label']}." if one["mail"] else "")
    else:
        n = {m: sum(1 for t in to if t["mail"] == m) for m in LABELS}
        rest = sum(n[m] for m in unsent if m != Mail.FAILED)
        tried = [(n[Mail.SENT], "sent"), (n[Mail.FAILED], "failed"), (rest, "not sent")]
        bits = [f"{k} {word}" for k, word in tried if k]
        mails = ", ".join(bits)
        if bits:  # "2 emails sent, 1 not sent"
            k = next(k for k, _w in tried if k)
            mails = mails.replace(f"{k} ", f"{k} email{'s' if k != 1 else ''} ", 1)
        people = sum(1 for t in to if t["person"])
        who = f"{people} {'person' if people == 1 else 'people'}" if people else ""
        if people != len(to):
            who = " and ".join(x for x in (who, "the shared mailbox") if x)
        text = f"{who[0].upper()}{who[1:]} told {about}." + (f" {mails}." if mails else "")
    return {"text": text, "told": to,
            "failed": any(t["mail"] == Mail.FAILED for t in to)}
