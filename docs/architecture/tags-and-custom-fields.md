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
