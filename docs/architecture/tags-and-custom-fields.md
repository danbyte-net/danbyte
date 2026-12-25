---
icon: lucide/tags
---

# Tags and custom fields: how it works

How [tags and custom fields](../features/tags-and-custom-fields.md) are built. For developers of Danbyte and of plugins.

## Tags

A tag belongs to a tenant, and with site separation it can belong to a site (`owning_site`). A tag without a tenant is from before tags had one. Every tenant sees it, and only a superuser can write it.

- A name is unique in the tenant by a constraint. On top of it, `Tag.clean` and `TagManageSerializer` refuse a name that the tenant already sees, without regard to case. This is only checked for new names: pairs from before stay until someone merges them.
- Imports and syncs look for a tag with `core.tags.find_visible_tag(name, tenant)`, so that they don't make a second one.
- `core.TaggedItem` is our own, because objects have a UUID and the one of taggit stores numbers.
- `ConfigContext.tags` is a plain relation and not a tagged item. It holds which tags a context matches. A merge moves these too.
- Black or white text on a color is chosen by its luminance, `0.299 r + 0.587 g + 0.114 b`. Above 0.6 it is black, so amber has black text and green has white.

## Ready-made rules

The list of [ready-made rules](../features/automatic-tags.md#turn-on-a-ready-made-rule) is data in `compliance/ready_made.py`, not rows
in the database. Turning one on makes a normal `TagRule` with the key in `ready_made`. "Operating system out of support" makes a
compliance rule with a tag for failing. It uses the check **End-of-life status**, which is older than the condition
[OS support](compliance.md#os-support).

- **Names must be proven.** Each program says where its name was seen in the Windows list of programs or in a Linux package. A name
  that nobody has seen there stays out, because a rule that never matches looks like a clean network.
  `scripts/ready_made_names.py` refreshes the test data.
- **Changed** is not stored. The options are read back from the rule's condition with `Use.chosen_in`, and the condition is built again.
  If the two differ, somebody edited it, or a later Danbyte has another list for that rule. An existing rule is never rewritten.
- **Versions** come from the end-of-life catalog. PuTTY and 7-Zip have none there, so theirs are in the file, and are no longer
  proposed 183 days after their date.
- **.NET Framework** 3.5 stays beside a newer one and is still supported. So the rule asks for "no Framework of this version or newer",
  while for .NET one old runtime is enough. It is a rule of its own because nobody reads .NET on Linux, and those hosts would be
  "not checked" in the rule on programs.
- **Windows roles** are matched by the number in `Win32_ServerFeature.ID`, because their names are in the language of Windows.
  `compliance/windows_roles.py` has the English name of each, from
  [Microsoft's list](https://learn.microsoft.com/windows/win32/wmisdk/win32-serverfeature). A name that isn't in it is compared with
  the names on the host. A host whose list lacks "File and Storage Services" is not in English, so it then answers "not checked" and
  not "no". So does a server that was read before its numbers were.
- **Ports instead of a role** only count where the roles were not read. A role that was read as missing wins over open ports.

## Custom fields

The values are JSON on the object, by key. The definitions are in `customization/`. Every model with `CustomFieldsMixin` is offered by itself, also those of plugins.

An object reference is stored as an id. Its name is looked up with the permissions of the reader. A deleted object, or one the reader can't view, shows its id. For users and groups, the picker offers the members of the tenant to anyone who can edit an object with such a field, because listing all accounts would need more rights.

A group is an object and not a text on the field, so that it is renamed in one place and a typing error can't split it. It changes only how fields are shown. In the Ansible inventory they stay a flat list.

## Plugins {#for-plugins}

Call these from `AppConfig.ready()` (`customization/object_registry.py`):

| | |
|---|---|
| `register_customizable_model(slug, label)` | Offers your model for custom fields, if it doesn't use the mixin |
| `register_reference_model(ReferenceModel(…))` | Lets a field point to your model |

| Field of `ReferenceModel` | |
|---|---|
| `tenant_field` | The path to the tenant, such as `"device__tenant"`. `None` means that all tenants share the model |
| `label_field` | Which field is the name, or `None` for `__str__`. Use `None` when the name alone isn't clear: `Gi2/1` needs its device |
| `select_related` | Relations that `__str__` reads |

!!! warning
    Never set `tenant_field` to `None` because a path doesn't work. The model would then be open to other tenants.

`customization/tests_reference_registry.py` checks every entry, also those of plugins.
