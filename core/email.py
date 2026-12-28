"""HTML email - the shared way Danbyte sends a formatted email.

Every email Danbyte sends (monitoring digest, certificate digest, alert
notifications, sign-in codes, invites, task mail, connectivity tests) is built
from the small component kit in this module, so they share one identity:
a document, not a marketing card. White paper, black ink, hairlines, bold
for emphasis - and colour only where something needs acting on (a red
critical count, a red "Down"). The deployment's logo heads every mail.

Design constraints (why it looks the way it does):

* **Tables + inline CSS only.** Outlook/Gmail/Apple Mail ignore ``<style>``
  blocks, flexbox, and CSS variables, so every rule is inline and layout is
  table-based - the lowest common denominator that renders everywhere. The one
  ``<style>`` rule narrows the margins on a phone, where it is honoured; the
  mail reads without it.
* **A hidden preheader.** The one line an inbox shows next to the subject.
* **One ink.** :data:`PALETTE` is zinc; :data:`STATUS_BG` / :data:`STATUS_TEXT`
  resolve every state to ink except the ones that mean trouble, which are
  red. A warning is bold, not orange; an "up" is plain, not green.
* **The logo is embedded.** :func:`email_logo` finds the uploaded branding
  logo (or Danbyte's own) and :func:`send_html_email` attaches it inline
  under ``cid:logo`` - a ``data:`` URI would be stripped by Gmail.

A new mail is written with :func:`compose`: a subject that starts with what
matters, a first line that says what happened and what the reader is asked for,
the facts, one button that goes to the exact place, and why they get it. It
makes the HTML and the plain text from the same :class:`Part` pieces, so the two
say the same. Links come from :mod:`core.public_url` and are left out while the
install's address is not known. Send it with :func:`send_mail` (or
:func:`send_html_email`). Every mail has a sample in :mod:`core.email_samples`;
a test fails without one.

The component helpers (:func:`section`, :func:`stat_grid`, :func:`pill`,
:func:`kv_table`, :func:`callout`, :func:`email_button`, …) are for what those
pieces can't say. Values passed to them are escaped here - callers pass plain
strings.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from django.conf import settings
from django.utils.html import escape

from core.trial import leaving

logger = logging.getLogger("danbyte.email")

# ── palette ──────────────────────────────────────────────────────────────────
# Zinc, and one red. "brand" stays for callers that ask for an accent; it is
# ink now, so a count that used to be blue reads as a bold black figure.
PALETTE = {
    "brand": "#18181b",
    "brand_dark": "#09090b",
    "ink": "#18181b",         # zinc-900 - headings, figures
    "text": "#27272a",        # zinc-800 - body copy
    "muted": "#71717a",       # zinc-500 - labels, secondary text
    "faint": "#a1a1aa",       # zinc-400
    "rule": "#d4d4d8",        # zinc-300 - the strong hairline
    "line": "#e4e4e7",        # zinc-200 - borders
    "hair": "#f1f1f3",        # zinc-100 - row separators
    "panel": "#fafafa",       # zinc-50
    "page": "#f4f4f5",        # zinc-100 page backdrop
    "card": "#ffffff",
    "critical": "#b91c1c",    # red-700 - the one colour
    "critical_soft": "#fdecec",
}

_RED = {"down", "critical", "expired", "stale", "expiring_critical"}
# What a status is drawn with. Trouble is red; everything else is ink, and
# the shipped kinds keep their names so callers need not change.
STATUS_TEXT = {k: PALETTE["critical"] for k in _RED}
STATUS_TEXT.update({
    "up": PALETTE["ink"], "ok": PALETTE["ink"], "success": PALETTE["ink"],
    "degraded": PALETTE["ink"], "warning": PALETTE["ink"], "expiring": PALETTE["ink"],
    "expiring_warning": PALETTE["ink"],
    "info": PALETTE["ink"], "unknown": PALETTE["muted"], "skipped": PALETTE["muted"],
})
STATUS_BG = dict(STATUS_TEXT)  # a figure's accent: red for trouble, ink otherwise
STATUS_TINT = {k: (PALETTE["critical_soft"] if k in _RED else PALETTE["card"])
               for k in STATUS_TEXT}

_FONT = ("-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,"
         "sans-serif")
_MONO = "ui-monospace,SFMono-Regular,Menlo,Consolas,monospace"


# ── component kit ────────────────────────────────────────────────────────────
# Each returns a small, self-contained HTML fragment. Compose a body by joining
# fragments, then pass the result to render_layout().

def section(title: str) -> str:
    """A section heading: a small tracked label with a rule under it."""
    return (
        f'<h2 style="margin:28px 0 12px;padding:0 0 6px;font-size:11px;'
        f'font-weight:700;letter-spacing:.08em;text-transform:uppercase;'
        f'color:{PALETTE["ink"]};border-bottom:1px solid {PALETTE["rule"]};">'
        f'{escape(title)}</h2>'
    )


def lead(text: str) -> str:
    """The intro paragraph under the title."""
    return (
        f'<p style="margin:0 0 18px;font-size:15px;line-height:1.55;'
        f'color:{PALETTE["text"]};">{escape(text)}</p>'
    )


def paragraph(text: str) -> str:
    return (
        f'<p style="margin:0 0 14px;font-size:14px;line-height:1.55;'
        f'color:{PALETTE["text"]};">{escape(text)}</p>'
    )


def muted(text: str) -> str:
    return (
        f'<p style="margin:0 0 12px;font-size:13px;line-height:1.5;'
        f'color:{PALETTE["muted"]};">{escape(text)}</p>'
    )


def pill(text: str, kind: str = "unknown") -> str:
    """A status, as a word: bold, uppercase, hairline-boxed - red when the
    state means trouble, ink otherwise. Never a coloured fill."""
    fg = STATUS_TEXT.get(kind, PALETTE["muted"])
    border = PALETTE["critical"] if kind in _RED else PALETTE["rule"]
    return (
        f'<span style="display:inline-block;color:{fg};border:1px solid {border};'
        f'font-size:10.5px;font-weight:700;letter-spacing:.06em;'
        f'text-transform:uppercase;line-height:1.3;padding:2px 6px;'
        f'border-radius:3px;white-space:nowrap;">{escape(text)}</span>'
    )


def stat_grid(cells: list) -> str:
    """A row of figures ruled above and below, like a statement line: a big
    bold number over a small tracked label, hairlines between.

    ``cells`` = ``[(value, label)]`` or ``[(value, label, accent_hex)]``. Pass
    :data:`STATUS_BG` reds only for a count that needs acting on.
    """
    if not cells:
        return ""
    n = len(cells)
    tds = []
    for i, cell in enumerate(cells):
        value, label = cell[0], cell[1]
        accent = cell[2] if len(cell) > 2 else PALETTE["ink"]
        divider = f"border-left:1px solid {PALETTE['line']};" if i else ""
        tds.append(
            f'<td style="width:{100 // n}%;padding:14px 14px 12px;{divider}'
            f'vertical-align:top;text-align:left;">'
            f'<div style="font-size:26px;font-weight:700;line-height:1;'
            f'letter-spacing:-.02em;color:{accent};'
            f'font-variant-numeric:tabular-nums;">{escape(str(value))}</div>'
            f'<div style="margin-top:6px;font-size:10.5px;font-weight:600;'
            f'letter-spacing:.06em;text-transform:uppercase;'
            f'color:{PALETTE["muted"]};">{escape(str(label))}</div>'
            f'</td>'
        )
    return (
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
        f'style="margin:4px 0 18px;table-layout:fixed;'
        f'border-top:1px solid {PALETTE["rule"]};border-bottom:1px solid {PALETTE["rule"]};">'
        '<tr>' + "".join(tds) + "</tr></table>"
    )


def progress_bar(pct: int, label: str = "", *, accent: str = "") -> str:
    """A slim track with a filled portion - for a single headline ratio
    (reachability, coverage). Ink fill; red once it is below 60 %."""
    pct = max(0, min(100, int(pct)))
    fill = accent or (PALETTE["ink"] if pct >= 60 else PALETTE["critical"])
    head = (
        f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
        f'style="margin:0 0 8px;"><tr>'
        f'<td style="font-size:13px;color:{PALETTE["muted"]};">{escape(label)}</td>'
        f'<td style="text-align:right;font-size:14px;font-weight:700;'
        f'color:{PALETTE["ink"]};">{pct}%</td></tr></table>'
        if label else ""
    )
    return (
        f'<div style="margin:0 0 18px;">{head}'
        f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
        f'style="background:{PALETTE["line"]};">'
        f'<tr><td style="height:6px;line-height:6px;font-size:0;">'
        f'<table role="presentation" width="{pct}%" cellpadding="0" cellspacing="0" '
        f'style="min-width:6px;"><tr><td style="height:6px;line-height:6px;'
        f'font-size:0;background:{fill};">&nbsp;</td></tr>'
        f'</table></td></tr></table></div>'
    )


def kv_table(rows: list) -> str:
    """A two-column label/value table. ``rows`` = ``[(label, value_html)]`` -
    values are treated as pre-built HTML (use :func:`pill` etc.), labels are
    escaped."""
    if not rows:
        return ""
    trs = "".join(
        f'<tr>'
        f'<td style="padding:8px 16px 8px 0;font-size:13px;color:{PALETTE["muted"]};'
        f'white-space:nowrap;vertical-align:top;border-bottom:1px solid {PALETTE["hair"]};'
        f'width:1%;">{escape(str(label))}</td>'
        f'<td style="padding:8px 0;font-size:13px;color:{PALETTE["ink"]};'
        f'vertical-align:top;border-bottom:1px solid {PALETTE["hair"]};">{value}</td>'
        f'</tr>'
        for label, value in rows
    )
    return (
        f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
        f'style="margin:0 0 6px;">{trs}</table>'
    )


def data_table(headers: list, rows: list) -> str:
    """A ruled data table. ``headers`` = ``[str]``; ``rows`` =
    ``[[cell_html, …]]`` - cells are pre-built HTML, headers escaped."""
    ths = "".join(
        f'<th style="text-align:left;padding:0 12px 8px 0;font-size:10.5px;'
        f'font-weight:700;letter-spacing:.06em;text-transform:uppercase;'
        f'color:{PALETTE["muted"]};border-bottom:1px solid {PALETTE["rule"]};">'
        f'{escape(str(h))}</th>'
        for h in headers
    )
    trs = "".join(
        "<tr>" + "".join(
            f'<td style="padding:9px 12px 9px 0;font-size:13px;color:{PALETTE["ink"]};'
            f'border-bottom:1px solid {PALETTE["hair"]};vertical-align:middle;">{c}</td>'
            for c in row
        ) + "</tr>"
        for row in rows
    )
    return (
        f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
        f'style="margin:0 0 10px;">'
        f'<tr>{ths}</tr>{trs}</table>'
    )


_CALLOUT = {
    # (rule colour, label)
    "info": (PALETTE["ink"], "Note"),
    "success": (PALETTE["ink"], "Healthy"),
    "warning": (PALETTE["ink"], "Warning"),
    "critical": (PALETTE["critical"], "Attention"),
}


def callout(text: str, kind: str = "info", *, label: str = "") -> str:
    """The headline fact: a rule down the left and a bold label. Red rule and
    label for critical; ink for everything else - no tinted panels."""
    rule, default_label = _CALLOUT.get(kind, _CALLOUT["info"])
    lbl = label or default_label
    return (
        f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
        f'style="margin:0 0 18px;">'
        f'<tr><td style="padding:2px 0 2px 14px;border-left:3px solid {rule};">'
        f'<div style="margin:0 0 3px;font-size:10.5px;font-weight:700;'
        f'letter-spacing:.06em;text-transform:uppercase;color:{rule};">'
        f'{escape(lbl)}</div>'
        f'<div style="font-size:14px;line-height:1.5;color:{PALETTE["ink"]};'
        f'font-weight:500;">{escape(text)}</div>'
        f'</td></tr></table>'
    )


def email_button(url: str, label: str) -> str:
    """A solid ink button (bulletproof VML-free table button)."""
    safe_url = escape(url)  # django's escape() always escapes quotes
    return (
        f'<table role="presentation" cellpadding="0" cellspacing="0" '
        f'style="margin:6px 0 20px;"><tr><td style="border-radius:4px;'
        f'background:{PALETTE["ink"]};">'
        f'<a href="{safe_url}" style="display:inline-block;padding:10px 18px;'
        f'font-size:13px;font-weight:600;color:#ffffff;text-decoration:none;'
        f'border-radius:4px;">{escape(label)}</a></td></tr></table>'
    )


def bullet_list(items: list) -> str:
    if not items:
        return ""
    lis = "".join(
        f'<li style="margin:0 0 6px;font-size:14px;line-height:1.5;'
        f'color:{PALETTE["text"]};">{escape(str(i))}</li>'
        for i in items
    )
    return f'<ul style="margin:0 0 14px;padding-left:20px;">{lis}</ul>'


def divider() -> str:
    return (
        f'<div style="border-top:1px solid {PALETTE["line"]};margin:22px 0;">'
        f'</div>'
    )


def code_line(text: str) -> str:
    """A monospace value block - for a one-time code or a fingerprint."""
    return (
        f'<div style="display:inline-block;font-family:{_MONO};'
        f'font-size:24px;font-weight:700;letter-spacing:.2em;'
        f'color:{PALETTE["ink"]};border:1px solid {PALETTE["rule"]};'
        f'border-radius:4px;padding:12px 18px 12px 22px;'
        f'margin:2px 0 18px;">{escape(text)}</div>'
    )


# ── one mail, twice: HTML and plain text ─────────────────────────────────────

@dataclass(frozen=True)
class Part:
    """A piece of a mail as HTML and as the same words in plain text."""

    html: str
    text: str


@dataclass(frozen=True)
class Off:
    """Where a reader stops a mail, or changes who gets it."""

    path: str
    label: str
    #: The same place in words, for a mail without links.
    where: str


#: The switches everybody has for their own mails.
OWN_MAILS = Off("/preferences#task-emails", "Choose which emails you get",
                "Preferences, Task emails")


@dataclass(frozen=True)
class Composed:
    subject: str
    html: str
    text: str

    def __iter__(self):
        return iter((self.subject, self.html, self.text))


def _broken(text) -> str:
    """Escaped, with its line breaks kept."""
    return "<br>".join(escape(line) for line in str(text).strip().splitlines())


_GAP = '<div style="height:12px;line-height:12px;font-size:0;">&nbsp;</div>'


def says(text: str) -> Part:
    """A paragraph, its line breaks kept."""
    if not str(text or "").strip():
        return Part("", "")
    return Part(f'<p style="margin:0 0 14px;font-size:14px;line-height:1.55;'
                f'color:{PALETTE["text"]};">{_broken(text)}</p>', str(text).strip())


def small(text: str) -> Part:
    return Part(muted(text), text)


def quoted(text: str, label: str) -> Part:
    """What somebody wrote, under who or what it is."""
    return Part(
        f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
        f'style="margin:0 0 18px;"><tr><td style="padding:2px 0 2px 14px;'
        f'border-left:3px solid {PALETTE["rule"]};">'
        f'<div style="margin:0 0 3px;font-size:12px;color:{PALETTE["muted"]};">'
        f'{escape(label)}</div>'
        f'<div style="font-size:14px;line-height:1.5;color:{PALETTE["ink"]};">'
        f'{_broken(text)}</div></td></tr></table>',
        f"{label}:\n" + "\n".join(f"  {line}" for line in str(text).strip().splitlines()))


def facts(rows: list) -> Part:
    """``[(label, value)]`` in the key/value table; a row without a value is
    left out. ``(label, words, kind)`` draws the value as a :func:`pill`."""
    kept = [(r[0], str(r[1]).strip(), r[2] if len(r) > 2 else "") for r in rows
            if r[1] not in (None, "") and str(r[1]).strip()]
    if not kept:
        return Part("", "")
    return Part(
        kv_table([(k, pill(v, kind) if kind else _broken(v)) for k, v, kind in kept])
        + _GAP,
        "\n".join(f"{k}: " + "\n  ".join(v.splitlines()) for k, v, _kind in kept))


def listing(headers: list, rows: list, *, heading: str = "", more: int = 0) -> Part:
    """A table of plain strings; a cell ``(words, kind)`` is a pill. ``more``:
    how many rows were left out."""
    if not rows:
        return Part("", "")

    def words(cell):
        return cell[0] if isinstance(cell, tuple) else str(cell)

    html = (section(heading) if heading else "") + data_table(headers, [
        [pill(*c) if isinstance(c, tuple) else escape(str(c)) for c in row] for row in rows])
    text = [f"{heading}:"] if heading else []
    text += ["- " + " · ".join(w for w in (words(c) for c in row) if w) for row in rows]
    if more:
        html += muted(f"And {more} more.")
        text.append(f"- and {more} more")
    html += _GAP
    return Part(html, "\n".join(text))


def link(path: str, label: str) -> Part:
    """A link to a page of this install beside the button. Nothing without an
    address."""
    from core.public_url import public_url

    base = public_url()
    if not base:
        return Part("", "")
    url = f"{base}{path}"
    return Part(
        f'<p style="margin:0 0 18px;font-size:14px;"><a href="{escape(url)}" '
        f'style="color:{PALETTE["text"]};">{escape(label)}</a></p>', f"{label}: {url}")


def _button(path: str, action: str, base: str) -> Part:
    if not (base and path):
        return Part("", "")
    return Part(email_button(f"{base}{path}", action), f"{action}: {base}{path}")


def _why(why: str, off: Off | None, base: str) -> Part:
    """The line at the foot: why this person gets the mail and where that is
    changed."""
    if not why and off is None:
        return Part("", "")
    html, text = escape(why), why
    if off is not None and base:
        url = f"{base}{off.path}"
        html += (f' <a href="{escape(url)}" style="color:{PALETTE["muted"]};">'
                 f'{escape(off.label)}</a>.')
        text += f" {off.label}: {url}"
    elif off is not None:
        html += escape(f" {off.label} under {off.where}.")
        text += f" {off.label} under {off.where}."
    return Part(html.strip(), text.strip())


def compose(subject: str, lead: str, *parts: Part, path: str = "", action: str = "",
            after: tuple = (), why: str = "", off: Off | None = None, kicker: str = "",
            title: str = "", name: str = "", base: str | None = None,
            preheader: str = "") -> Composed:
    """One mail. ``lead``: what happened and what is asked of the reader; it is
    also the line an inbox shows beside the subject. ``path`` and ``action``:
    the one button. ``after``: parts below it. ``why`` and ``off``: the foot.
    ``base``: the install's address; asked for when not given."""
    from core.models import DeploymentSettings
    from core.public_url import public_url

    base = public_url() if base is None else base
    name = name or DeploymentSettings.load().deployment_name or "Danbyte"
    subject = " ".join(str(subject).split())[:200]
    title = title or subject
    foot = _why(why, off, base)
    button = _button(path, action, base)
    body = [Part(_lead_html(lead), lead) if lead else Part("", ""), *parts, button, *after]
    html = render_layout(title, "".join(p.html for p in body), deployment_name=name,
                         kicker=kicker, preheader=preheader or " ".join(lead.split())[:140], why_html=foot.html)
    text = "\n\n".join(t for t in [title, *(p.text for p in body), foot.text and
                                   f"-- \n{foot.text}"] if t)
    return Composed(subject, html, text + "\n")


def _lead_html(text: str) -> str:
    return (f'<p style="margin:0 0 18px;font-size:15px;line-height:1.55;'
            f'color:{PALETTE["text"]};">{_broken(text)}</p>')


def send_mail(mail: Composed, recipients: list[str], **how) -> bool:
    """:func:`send_html_email` for what :func:`compose` made."""
    return send_html_email(mail.subject, recipients, html_body=mail.html, text_body=mail.text,
                           **how)


# ── the logo ─────────────────────────────────────────────────────────────────

LOGO_CID = "logo"
_LOGO_HEIGHT = 24   # CSS px in the header; the file is served at 2x or more

_BUNDLED_LOGO = (
    Path(settings.BASE_DIR) / "frontend" / "dist" / "branding" / "logo-full.png",
    Path(settings.BASE_DIR) / "frontend" / "public" / "branding" / "logo-full.png",
)


def email_logo() -> tuple[bytes, str] | None:
    """The image that heads every mail: the uploaded login logo when the
    install has one, else Danbyte's own. ``(bytes, mime)`` or None when
    neither can be read - the layout then shows the deployment name in bold.
    An SVG upload is skipped: mail clients do not draw SVG."""
    from core.models import DeploymentSettings

    try:
        dep = DeploymentSettings.load()
        if dep.login_logo:
            name = dep.login_logo.name.lower()
            mime = ("image/png" if name.endswith(".png") else
                    "image/jpeg" if name.endswith((".jpg", ".jpeg")) else
                    "image/gif" if name.endswith(".gif") else "")
            if mime:
                with dep.login_logo.open("rb") as fh:
                    return fh.read(), mime
    except Exception as exc:  # noqa: BLE001 - a bad upload must not block mail
        logger.warning("email logo: uploaded logo unreadable: %s", exc)
    return _bundled_logo()


@lru_cache(maxsize=1)
def _bundled_logo() -> tuple[bytes, str] | None:
    for path in _BUNDLED_LOGO:
        if path.is_file():
            return path.read_bytes(), "image/png"
    return None


def logo_size(data: bytes, mime: str) -> tuple[int, int]:
    """The header ``<img>`` size for this logo, height fixed, width to scale -
    a mail client needs both or it reflows when the image lands."""
    try:
        from io import BytesIO

        from PIL import Image

        w, h = Image.open(BytesIO(data)).size
        return max(1, round(w * _LOGO_HEIGHT / h)), _LOGO_HEIGHT
    except Exception:  # noqa: BLE001 - PIL missing or an odd file
        return 120, _LOGO_HEIGHT


def inline_logo_for_preview(html: str) -> str:
    """A rendered mail with its ``cid:logo`` swapped for a ``data:`` URI, so a
    browser (the Settings preview) draws the logo the way a mail client
    will from the inline part."""
    import base64

    logo = email_logo()
    if not logo:
        return html
    data, mime = logo
    uri = f"data:{mime};base64,{base64.b64encode(data).decode()}"
    return html.replace(f"cid:{LOGO_CID}", uri)


# ── layout shell ─────────────────────────────────────────────────────────────

def render_layout(
    title: str,
    body_html: str,
    *,
    deployment_name: str = "Danbyte",
    footer_html: str = "",
    preheader: str = "",
    kicker: str = "",
    logo_src: str = f"cid:{LOGO_CID}",
    why_html: str = "",
) -> str:
    """Wrap ``body_html`` in the email shell: the logo, a kicker on the right,
    the title, the body, a hairline footer.

    ``body_html`` is trusted (built by callers from escaped data via the helpers
    above); ``title`` / ``deployment_name`` / ``preheader`` / ``kicker`` are
    escaped here. ``preheader`` is the hidden inbox-preview line; ``kicker`` is
    the small label beside the logo (e.g. "Monitoring digest"). ``logo_src``
    is ``cid:logo`` for a sent mail - :func:`send_html_email` attaches the
    image - or a ``data:`` URI for an in-app preview. ``why_html``: why the
    reader gets it, built by :func:`compose`.
    """
    name = escape(deployment_name or "Danbyte")
    heading = escape(title)
    pre = escape(preheader) if preheader else ""
    preheader_html = (
        f'<div style="display:none;max-height:0;overflow:hidden;opacity:0;'
        f'color:transparent;height:0;width:0;">{pre}</div>' if pre else ""
    )
    logo = email_logo()
    if logo:
        w, h = logo_size(*logo)
        brand_html = (
            f'<img src="{escape(logo_src)}" width="{w}" height="{h}" alt="{name}" '
            f'style="display:block;width:{w}px;height:{h}px;border:0;">'
        )
    else:
        brand_html = (
            f'<span style="font-size:16px;font-weight:700;letter-spacing:-.01em;'
            f'color:{PALETTE["ink"]};">{name}</span>'
        )
    kicker_html = (
        f'<td style="text-align:right;vertical-align:middle;font-size:11px;'
        f'font-weight:600;letter-spacing:.06em;text-transform:uppercase;'
        f'color:{PALETTE["muted"]};">{escape(kicker)}</td>' if kicker else ""
    )
    footer = footer_html or (
        f'<p style="margin:0;color:{PALETTE["muted"]};font-size:12px;line-height:1.5;">'
        f'Sent by <span style="font-weight:600;color:{PALETTE["ink"]};">{name}</span>.'
        f'{" " + why_html if why_html else ""}</p>'
    )
    return f"""\
<!doctype html>
<html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light only">
<meta name="supported-color-schemes" content="light">
<style>@media (max-width:480px){{.pad{{padding-left:18px !important;padding-right:18px !important;}}}}</style></head>
<body style="margin:0;padding:0;background:{PALETTE['page']};
 font-family:{_FONT};color:{PALETTE['text']};-webkit-font-smoothing:antialiased;">
{preheader_html}
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:{PALETTE['page']};padding:32px 0;">
<tr><td align="center">
<table role="presentation" width="600" cellpadding="0" cellspacing="0"
 style="width:100%;max-width:600px;background:{PALETTE['card']};border:1px solid {PALETTE['line']};">
  <tr><td class="pad" style="padding:22px 36px 18px;border-bottom:1px solid {PALETTE['rule']};">
    <table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr>
      <td style="vertical-align:middle;">{brand_html}</td>
      {kicker_html}
    </tr></table>
  </td></tr>
  <tr><td class="pad" style="padding:30px 36px 34px;">
    <h1 style="margin:0 0 18px;font-size:21px;font-weight:700;line-height:1.3;letter-spacing:-.015em;color:{PALETTE['ink']};">{heading}</h1>
    {body_html}
  </td></tr>
  <tr><td class="pad" style="padding:16px 36px 18px;border-top:1px solid {PALETTE['line']};">
    {footer}
  </td></tr>
</table>
</td></tr></table>
</body></html>"""


# ── send ─────────────────────────────────────────────────────────────────────

def build_message(subject: str, recipients: list[str], *, html_body: str, text_body: str,
                  from_email: str | None, connection, attachments: list | None = None):
    """The message itself, with the logo inside it. Sending it is up to the
    caller."""
    from email.mime.image import MIMEImage

    from django.core.mail import EmailMultiAlternatives

    msg = EmailMultiAlternatives(subject, text_body, from_email, recipients,
                                 connection=connection)
    msg.attach_alternative(html_body, "text/html")
    # The header's logo rides along as an inline part the HTML refers to
    # by Content-ID; a data: URI would be stripped by Gmail and Outlook.
    logo = email_logo() if f"cid:{LOGO_CID}" in html_body else None
    if logo:
        data, mime = logo
        part = MIMEImage(data, _subtype=mime.split("/", 1)[1])
        part.add_header("Content-ID", f"<{LOGO_CID}>")
        part.add_header("Content-Disposition", "inline", filename="logo")
        msg.mixed_subtype = "related"
        msg.attach(part)
    # Files, e.g. an SLA report: ``[(filename, bytes, mimetype), ...]``.
    for name, content, mime in attachments or []:
        msg.attach(name, content, mime)
    return msg


def relay_test(what: str) -> Composed:
    """The test mail of the email settings. It says whether links work, since
    a relay that works doesn't make them."""
    from core.public_url import MISSING, WHERE, public_url

    base = public_url()
    lead = f"This email was sent through {what}."
    if base:
        return compose(
            "Test: email works", lead, facts([("Links lead to", base)]), path="/settings/email",
            action="Open the email settings", kicker="Test",
            why="Someone sent a test to this address.")
    return compose(
        "Test: email works, but links are missing", lead,
        quoted(f"{MISSING} Set it under {WHERE}.", "Links are missing"),
        kicker="Test", why="Someone sent a test to this address.")


def send_test_mail(connection, from_email: str, to: str, what: str) -> None:
    """Send :func:`relay_test` over ``connection``. Raises what went wrong."""
    from core.effective_settings import PRINTING_BACKENDS

    if f"{type(connection).__module__}.EmailBackend" in PRINTING_BACKENDS:
        raise RuntimeError("There is no mail server.")
    mail = relay_test(what)
    build_message(mail.subject, [to], html_body=mail.html, text_body=mail.text,
                  from_email=from_email or None, connection=connection).send(fail_silently=False)


def send_html_email(
    subject: str,
    recipients: list[str],
    *,
    html_body: str,
    text_body: str,
    tenant=None,
    site=None,
    fail_silently: bool = True,
    attachments: list | None = None,
    reader=None,
) -> bool:
    """Send a multipart HTML+text email via the effective SMTP for the tenant/
    site. Returns True if a send was attempted with at least one recipient.

    Does NOT check ``email_enabled`` - callers decide whether the feature is on;
    the connection falls back to Django's configured backend when no SMTP host
    is set (console in dev, locmem in tests).

    ``reader``: the account a personal mail is for. Colleagues whose names
    they may not see (auth_api.people_scope) read "Another user" in it.
    """
    from core.effective_settings import effective_email
    from monitoring.notify import build_email_connection

    recipients = [r.strip() for r in (recipients or []) if r and r.strip()]
    if not recipients:
        return False
    if reader is not None and tenant is not None:
        from auth_api.people_scope import for_viewer

        people = for_viewer(reader, tenant)
        subject, text_body = people.scrub(subject), people.scrub(text_body)
        html_body = people.scrub_html(html_body)

    eff = effective_email(tenant, site)
    from_email = getattr(eff, "email_from", "") or settings.DEFAULT_FROM_EMAIL
    try:
        conn = build_email_connection(eff)
        msg = build_message(subject, recipients, html_body=html_body, text_body=text_body,
                            from_email=from_email, connection=conn, attachments=attachments)
        leaving("a mail server")
        msg.send(fail_silently=False)
        return True
    except Exception as exc:  # noqa: BLE001 - best-effort by default
        if not fail_silently:
            raise
        logger.warning("send_html_email failed (%s): %s", subject, exc)
        return False


def send_text_email(subject: str, recipients: list[str], *, text_body: str, tenant=None) -> bool:
    """Send a plain-text email (no HTML part, no logo) through the effective
    SMTP for ``tenant``. For mail that carries a secret link, where a plain
    body is easiest to check. Best-effort like :func:`send_html_email`."""
    from django.core.mail import EmailMessage

    from core.effective_settings import effective_email
    from monitoring.notify import build_email_connection

    recipients = [r.strip() for r in (recipients or []) if r and r.strip()]
    if not recipients:
        return False
    eff = effective_email(tenant)
    from_email = getattr(eff, "email_from", "") or settings.DEFAULT_FROM_EMAIL
    try:
        conn = build_email_connection(eff)
        EmailMessage(subject, text_body, from_email, recipients, connection=conn).send(
            fail_silently=False
        )
        return True
    except Exception as exc:  # noqa: BLE001 - best-effort
        logger.warning("send_text_email failed (%s): %s", subject, exc)
        return False


#: What a send can fail with that is worth repeating to the admin: SMTP and
#: socket/TLS errors (all ``OSError``), a bad address (``ValueError``) and the
#: ``RuntimeError`` messages Danbyte's own senders raise. Anything else is a
#: bug, logged and not echoed.
SMTP_EXPECTED_ERRORS = (OSError, ValueError, RuntimeError)


def smtp_error_text(exc: Exception) -> str:
    """The mail server's own reply, or the transport error's message - ``""``
    for an exception that is neither."""
    from core.errors import exception_text

    reply = getattr(exc, "smtp_error", None)
    if isinstance(reply, bytes):
        reply = reply.decode("utf-8", "replace")
    if isinstance(reply, str) and reply.strip():
        return " ".join(reply.split())[:300]
    # SMTPRecipientsRefused: {address: (code, reply)} - the first refusal.
    refused = getattr(exc, "recipients", None)
    if isinstance(refused, dict) and refused:
        address, answer = next(iter(refused.items()))
        if isinstance(answer, tuple) and len(answer) == 2:
            code, said = answer
            if isinstance(said, bytes):
                said = said.decode("utf-8", "replace")
            return " ".join(f"{address}: {code} {said}".split())[:300]
    if isinstance(exc, SMTP_EXPECTED_ERRORS):
        return exception_text(exc)
    return ""


def describe_smtp_error(exc: Exception) -> str:
    """A human sentence for an SMTP failure - what went wrong and what to do.

    The raw exceptions ("(421, b'Service not available')") are useless in a
    toast; every test/preview endpoint routes its error through here so the UI
    can say something actionable. An exception that is not a send failure is
    logged with its traceback and described only generically.
    """
    if not isinstance(exc, SMTP_EXPECTED_ERRORS):
        from core.errors import public_error

        return public_error(exc, "Sending failed. The details are in the server log.")
    text = smtp_error_text(exc) or exc.__class__.__name__
    code = getattr(exc, "smtp_code", None)
    if code is None:
        import re

        m = re.search(r"\b(4\d\d|5\d\d)\b", text)
        code = int(m.group(1)) if m else None

    if code == 421:
        return (
            "The mail server refused the connection (421 Service not "
            "available). This usually means the server has temporarily "
            "blocked the IP address of the Danbyte server, often after repeated failed logins. "
            "Wait a while before retrying; more attempts extend the block."
        )
    if code in (534, 535):
        return (
            "The mail server rejected the login (535 Authentication failed). "
            "Check the SMTP username and password in Settings → Email & "
            "Delivery."
        )
    if code in (450, 451, 452):
        return f"The mail server deferred the message ({code}). Try again later."
    if code in (550, 551, 553):
        return f"The mail server rejected the recipient ({code}): {text}"
    if isinstance(exc, (TimeoutError, OSError)) and code is None:
        return (
            f"Couldn't reach the mail server: {text}. Check the SMTP host and "
            "port, and that the Danbyte server can reach it."
        )
    return f"Sending failed: {text}"


def parse_recipients(raw: str) -> list[str]:
    """Split a comma/newline/space-separated recipient string into addresses."""
    import re

    return [a for a in re.split(r"[\s,;]+", raw or "") if a]
