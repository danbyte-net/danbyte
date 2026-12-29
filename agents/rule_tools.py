"""The assistant's way to compliance rules and tag rules (#616).

``rule_guide`` says what a rule can ask, ``rule_check`` drafts one and tries it on the
hosts, ``rule_save`` saves a draft that was checked. Only that: what is saved is what the
person was shown, not what the model writes the second time. In a chat it also has to be
from an earlier answer, so that a person has seen it.

The work is ``compliance.drafts``, called through the API like every other tool.
"""
from __future__ import annotations

import uuid

from django.core.cache import cache

from . import dispatch
from .dispatch import ToolError

KINDS = {"compliance": "compliancerule", "tag": "tagrule"}
FORMS = {"compliancerule": "compliance-rules", "tagrule": "tag-rules"}
#: Host names in one answer.
SHOWN = 10
KEPT = 24 * 3600


def slug_of(kind: str) -> str:
    kind = str(kind or "").strip().lower().removesuffix("_rule").removesuffix(" rule")
    slug = KINDS.get(kind, kind)
    if slug not in FORMS:
        raise ToolError("`kind` is compliance or tag.")
    return slug


def may_name(settings_row, ref: str) -> bool:
    """Whether the assistant may see names of this catalog here."""
    from compliance.fields import ref_model

    return may_see(settings_row, ref_model(ref)._meta.model_name)


def may_see(settings_row, slug: str) -> bool:
    allowed = getattr(settings_row, "allowed_types", None) or []
    return not allowed or dispatch._normalise(slug) in {dispatch._normalise(t) for t in allowed}


def guide(ctx, kind: str = "", object_types=None, id: str = "", **_kw) -> dict:
    from compliance import drafts

    slug = slug_of(kind)
    dispatch.resolve(slug, ctx.settings)
    types = object_types if isinstance(object_types, list) else [object_types] \
        if object_types else []
    now = None
    if id:
        now = dispatch.get_object(ctx.principal, slug, id, settings_row=ctx.settings)["object"]
        types = types or now.get("object_types") or []
    if not (drafts.may_view(ctx.user, ctx.tenant, slug)
            or drafts.may_write(ctx.user, ctx.tenant, slug, bool(id))):
        raise ToolError("You can't view these rules.")
    out = drafts.guide(slug, ctx.tenant, ctx.user, types,
                       lambda ref: may_name(ctx.settings, ref))
    if now is not None:
        out["now"] = drafts.with_names(
            slug, as_body(slug, now), ctx.tenant, ctx.user,
            lambda ref: may_name(ctx.settings, ref))
    return out


def as_body(slug: str, row: dict) -> dict:
    """What the API answers for a rule, as it is sent."""
    body = {k: v for k, v in row.items() if v is not None}
    if slug == "tagrule":
        body["steps"] = [{"version": s.get("version"), "tag_ids": [t["id"] for t in s["tags"]]}
                         for s in row.get("steps") or ()]
        if row.get("not_allowed"):
            body["not_allowed_severity"] = row["not_allowed"]["severity"]
    else:
        for key in ("fail_tag", "pass_tag"):
            body[f"{key}_ids"] = [t["id"] for t in row.get(f"{key}s") or ()]
    return body


def draft(ctx, slug: str, rule, ident: str = "") -> dict:
    """The API's answer about a draft (:func:`compliance.drafts.read`)."""
    payload = {"rule": dispatch_object(rule)}
    if ident:
        payload["id"] = dispatch.id_of(ctx.principal, slug, ident, settings_row=ctx.settings)
    return dispatch.post_action(ctx.principal, slug, "draft", payload,
                                settings_row=ctx.settings) | {"id": payload.get("id", "")}


def dispatch_object(value) -> dict:
    """An object, also when the model sent it as JSON text."""
    import json

    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            value = None
    if not isinstance(value, dict):
        raise ToolError("`rule` is an object. Call `rule_guide` to see what it takes.")
    return value


def told(ctx, slug: str, got: dict) -> dict:
    """What a model may read of a draft: problems, how many hosts, a few names."""
    tags = {}
    if got.get("new_tags"):
        tags["not_made_yet"] = [t["name"] for t in got["new_tags"]]
    if got.get("used_tags"):
        tags["existing_tag_used"] = [
            f"{t['tag']} for {t['asked']}" if may_name(ctx.settings, "tag") else t["asked"]
            for t in got["used_tags"]]
    if got.get("open") and not got["problems"]:
        return {"ok": False, "open": got["open"], **tags,
                "do": "The rest is right. Ask for what is open, with answers to click."}
    if not got["ok"]:
        out = []
        for p in got["problems"][:20]:
            line = {"at": p["path"], "problem": p["detail"]}
            if p.get("options"):
                if may_name(ctx.settings, p["ref"]):
                    line["there_is"] = [o["label"] for o in p["options"]]
                else:
                    line["problem"] = "This name can't be looked up for the assistant here. " \
                                      "Ask the person to choose it in the form."
            out.append(line)
        return {"ok": False, "problems": out,
                "do": "Correct it and check again: `there_is` has the names that exist. Ask "
                      "only when nothing says which one is meant, with those as answers."}
    return {"ok": True, **tags, **numbers(ctx, slug, got["preview"])}


def numbers(ctx, slug: str, preview: dict) -> dict:
    if preview.get("error"):
        return {"error": preview["error"]}
    names = may_see(ctx.settings, "device") and may_see(ctx.settings, "virtualmachine")
    if slug == "tagrule":
        out = {"get_the_tag": preview["tag"], "lose_the_tag": preview["untag"],
               "not_checked": preview["not_checked"], "notes": preview["notes"]}
        hosts = [h.get("object_repr") or h.get("name") for h in preview["hosts"]]
    else:
        rows = preview["by_type"].values()
        out = {"objects": sum(r["in_scope"] for r in rows),
               "fail": sum(r["failing"] for r in rows),
               "not_checked": sum(r.get("unknown", 0) for r in rows),
               "notes": [n for r in rows for n in r.get("notes", ())]}
        if any("with_config" in r for r in rows):   # nothing was judged
            del out["fail"], out["not_checked"]
            out["have_a_configuration"] = sum(r["with_config"] for r in rows)
        elif preview.get("not_checked"):
            out["notes"].append(preview["not_checked"])
        hosts = [f"{s['repr']}: {s['detail']}" if s.get("detail") else s["repr"]
                 for r in rows for s in r["sample"]]
    if names:
        out["some"] = [h for h in hosts if h][:SHOWN]
    return out


# ─── drafts that were shown ──────────────────────────────────────────────────


def _key(pk) -> str:
    return f"rule-draft:{pk}"


def keep(ctx, slug: str, got: dict) -> str:
    pk = str(uuid.uuid4())
    cache.set(_key(pk), {
        "user": str(ctx.user.pk), "tenant": str(ctx.tenant.pk), "kind": slug,
        "id": got.get("id") or "", "body": got["body"], "refs": got["refs"],
        "new_tags": got["new_tags"],
        "turn": getattr(ctx, "turn", "")}, KEPT)
    return pk


def kept(user, tenant, pk) -> dict | None:
    """A draft, for the person who had it made."""
    try:
        row = cache.get(_key(uuid.UUID(str(pk))))
    except ValueError:
        return None
    if row and (row["user"], row["tenant"]) == (str(user.pk), str(tenant.pk)):
        return row
    return None


def form_link(slug: str, ident: str, pk: str) -> str:
    at = f"{ident}/edit" if ident else "new"
    return f"/{FORMS[slug]}/{at}?draft={pk}"


def check(ctx, kind: str = "", rule=None, id: str = "", **_kw) -> dict:
    slug = slug_of(kind)
    got = draft(ctx, slug, rule, id)
    out = told(ctx, slug, got)
    if not got["ok"] or out.get("error"):
        return out
    if got["new_tags"] and ctx.writes_enabled and got["may_add_tags"]:
        return {**out, "ok": False, "do": (
            "Nothing else is wrong. Ask whether to make the tag, with the rule "
            "in the same question. After a yes make it with `create`, and check again.")}
    pk = keep(ctx, slug, got)
    return {**out, "draft": pk, "changes_rule": got.get("id") or None,
            "name": got["body"].get("name") or "", "kind": slug,
            "open_in_form": form_link(slug, got.get("id") or "", pk),
            **({"tag": "It isn't made yet, and you can't make it here. The person adds it in "
                       "the form: say so, and don't ask whether to save."}
               if got["new_tags"] else {}),
            "do": "Say in plain words what the rule does, what you assumed and how many hosts it "
                  "is about, and that it can be opened in the form. Then ask whether to save "
                  "it. After a yes, call `rule_save` with this draft."}


def save(ctx, draft: str = "", **_kw) -> dict:
    row = kept(ctx.user, ctx.tenant, draft)
    if row is None:
        raise ToolError("There is no such draft. Run `rule_check` first.")
    turn = getattr(ctx, "turn", "")
    if turn and row["turn"] == turn:
        raise ToolError("The person has not seen this draft yet. Show what it does, and ask "
                        "with `ask_user` before saving it.")
    if row.get("new_tags"):
        raise ToolError("It needs a tag that isn't made yet. Make it, and run `rule_check` "
                        "again.")
    body = row["body"]
    if row["id"]:
        return dispatch.update_object(ctx.principal, row["kind"], row["id"], body,
                                      settings_row=ctx.settings)
    if not body.get("name"):
        raise ToolError("The rule needs a name. Run `rule_check` with one.")
    return dispatch.create_object(ctx.principal, row["kind"], body, settings_row=ctx.settings)


def shown_first(ctx, type: str) -> None:
    """In a chat a rule is only saved as a draft that the person was shown."""
    if getattr(ctx, "turn", "") and dispatch._normalise(type) in FORMS:
        raise ToolError("Use `rule_check` and then `rule_save` for these rules.")


def card(payload: dict) -> dict | None:
    """The draft beside the answer in the chat."""
    if not payload.get("draft"):
        return None
    facts = [(label, payload[key]) for key, label in (
        ("objects", "Objects"), ("fail", "Fail"), ("get_the_tag", "Get the tag"),
        ("lose_the_tag", "Lose the tag"), ("not_checked", "Not checked")) if key in payload]
    return {
        "type": payload["kind"], "id": payload["draft"], "draft": payload["draft"],
        "title": payload["name"] or "Rule", "url": payload["open_in_form"],
        "description": "", "status": None, "image": None, "latitude": None, "longitude": None,
        "facts": [{"label": k, "value": f"{v:,}", "url": None} for k, v in facts],
        "created": False, "updated": False, "proposed": None, "change_set": None,
    }
