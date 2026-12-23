---
icon: lucide/users-round
---

# Editing together

Two people can open the same object and both save. Danbyte shows who else is
there, and warns before one save undoes the other. It never locks an object.

## Who else is here

On a detail page and on an edit page, the top bar shows the pictures of the
other people who have the same object open. The ring says what they do:

| Ring | Meaning |
| --- | --- |
| Grey | Viewing |
| Amber | Editing |

Point at a picture to read it in words: "Anna Holm is editing, since 14:32".
Up to three people are shown, then a number for the rest. Someone with the
object open in two tabs counts once, and editing wins.

People you [may not see](../access/site-separation.md#names-of-colleagues) - the
same people the pickers leave out - appear as a
person icon with the same ring: "Another user is editing". Several of them are
one icon with a number. Danbyte does not send you their name, picture or id.

The names stop within 20 seconds after you sign out, your account is deactivated,
or you may no longer view the object. The page doesn't ask again until you reload
it.

On an edit page, the line beside the title says who else is editing. When they
save, it says so and offers **Reload**.

## When someone saved before you

Save as usual. If somebody changed the object after you opened it, Danbyte
compares what you opened, what you typed, and what is stored now:

- **You changed different fields.** Danbyte says who changed what. **Keep
  both** saves yours and leaves theirs.
- **You changed the same field.** Yours and theirs are shown side by side.
  Pick one for each field and choose **Save**.
- **Tags, links and custom fields** merge one by one: both people's tags stay,
  and a tag one of you removed is gone.

**Drop mine and reload** starts over with what is stored now. **Back to
editing** saves nothing and leaves what you typed.

There is no question when there is nothing to decide:

- the other change is to a field this form doesn't have;
- you both ended at the same value;
- a machine made the change - a check, a discovery, a sync. Its values stay
  unless you typed something else.

The warning covers the edit pages and the dialogs that edit a whole object.
Buttons and cells that change one value write that value only, so they leave
everyone else's fields alone. A dialog opened from a list compares from the
moment it opened.

While you work in a [change set](change-sets.md) there is no warning either:
the save goes into the set and nothing live is written over.

A password, key or other secret is not compared: the last one typed wins.

## For scripts

The API gives every object a version and refuses a write to one that changed,
when asked to. See
[Not overwriting someone else's change](../reference/api.md#edit-versions).

## Related

- [Change log](change-log.md) - every change, and who made it.
- [Planning](planning.md) - record a change now, apply it later.
