"""What the server itself makes sure a person said, in the chat.

The prompt asks the model to check with the person first, but a model can be
talked out of that by text in a record. So two things don't depend on it, when
a write would be live:

* **A delete** isn't run when the model calls the tool. The person gets a
  question that Danbyte wrote, with the names, and only the press of its button
  deletes: the browser sends the question's id, which the model never sees.
* **More than a few changes in one answer** need the person to have answered a
  question of the assistant just before.

A write that goes into a change set is reviewed there, so it needs neither.
The question waits in the cache, one for each conversation, and the next
message of the conversation takes it away. If it is lost, it is asked again.
"""
from __future__ import annotations

import uuid

from django.core.cache import cache

from agents import dispatch
from auth_api.write_modes import FULL

#: Live changes in one answer that nobody was asked about.
FREE_CHANGES = 2
#: Deletes in one question.
MAX_DELETES = 20
WAITS = 60 * 60

DELETE, KEEP = "Delete", "Keep"

ASK_FIRST = (
    f"More than {FREE_CHANGES} changes in one answer need the person's word first. Nothing "
    "more was changed. Say what is done and what you want to do, and ask with `ask_user`; "
    "go on after they answered.")


def _key(conversation) -> str:
    return f"chat-asked:{conversation.pk}"


def keep(conversation, deletes: list[dict]) -> str:
    """Remember that this answer ended in a question. Returns its id."""
    pk = str(uuid.uuid4())
    cache.set(_key(conversation), {"id": pk, "deletes": deletes}, WAITS)
    return pk


def take(conversation) -> dict | None:
    """The question the person's message answers, once."""
    found = cache.get(_key(conversation))
    if found is not None and not cache.delete(_key(conversation)):
        return None  # another message was faster
    return found


def wanted(ctx, arguments: dict) -> dict:
    """The object a delete is about, for the question."""
    slug, _prefix, _viewset = dispatch.resolve_for_write(
        arguments.get("type") or "", ctx.settings)
    if not dispatch.can(ctx.user, ctx.tenant, slug, "delete"):
        raise dispatch.ToolError(f"You can't delete a {slug} with this person's rights.")
    pk = dispatch.id_of(ctx.principal, slug, arguments.get("id") or "", ctx.settings)
    row = dispatch.get_object(ctx.principal, slug, pk, settings_row=ctx.settings)["object"]
    model = dispatch.model_of(slug)
    return {"type": slug, "id": str(row.get("id") or pk), "was": dispatch.label_of(row),
            "shown": str(dispatch.label_of(row) or row.get("ip_address") or row.get("cid")
                         or row.get("label") or row.get("display") or pk)[:120],
            "kind": str(model._meta.verbose_name) if model else slug}


def question(deletes: list[dict]) -> dict:
    """The ``ask`` frame for these deletes."""
    names = [f"{d['kind']} {d['shown']}" for d in deletes]
    title = f"Delete {names[0]}?" if len(names) == 1 else f"Delete these {len(names)}?"
    return {
        "asked": "" if len(names) == 1 else title,
        "steps": [{
            "name": "delete", "title": title, "endpoint": "", "object_type": "",
            "placeholder": "", "free_text": False,
            "choices": [{"label": DELETE, "hint": ", ".join(names) if len(names) > 1 else ""},
                        {"label": KEEP, "hint": ""}],
        }],
        "deletes": deletes, "press": True,
    }


def must_ask(ctx, tool) -> bool:
    """Whether this change needs a word of the person before it."""
    return (tool.writes and ctx.mode == FULL and not ctx.answered
            and ctx.changed >= FREE_CHANGES)
