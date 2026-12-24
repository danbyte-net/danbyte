---
icon: lucide/tags
---

# Tags and custom fields

A **tag** is a short word that you put on any object, such as `prod` or `core`. A **custom field** adds a field of your own to a kind of object, such as a warranty date.

| Use | When |
|---|---|
| A tag | You want to find or group objects of different kinds |
| A custom field | Every object of a kind should have a value |

Danbyte can also set a tag by itself, by what is installed on a host. See [Automatic tags](automatic-tags.md).

## Tags {#tags}

1. Open **Customize → Tags** and press **Add tag**.
2. Type a **Name** and pick a **Color** if you like.
3. Save, and pick the tag on the form of an object.

You need *add* on tags. You can also make one while you fill in the form of an object.

A name can be used once in the tenant, and `Prod` is the same as `prod`. The list shows how many objects have each tag. Open one to see them.

A tag marked **global** is from an older version, and all tenants have it. Only a superuser can change it.

### Join two tags {#merging-tags}

1. Choose **Merge into…** on the row of the tag that should go.
2. Pick the one to keep. Danbyte says how many objects change.
3. Press **Merge**.

You need *change* and *delete* on tags. The kept tag must be for the same site, or for more: a tag of one site can go into one for all sites, but not the other way.

An old installation can have two tags with the same name. A line above the list then says so, and **Show** lists them.

## Custom fields {#custom-fields}

1. Open **Customize → Custom fields** and press **Add custom field**.
2. Type a **Key**, the name for scripts, and a **Label**, the name on the screen.
3. Pick the **Type**.
4. Under **Applies to**, tick the kinds of objects, such as devices.
5. Save.

It is now on the form and the page of those objects, and a [column](table-preferences.md#customizing-a-table) in their lists. You need *add* on custom fields.

| Type | For |
|---|---|
| Text, text area | Short and long texts |
| Integer, decimal | Numbers |
| Boolean | Yes or no |
| Date, URL | |
| Select, multiselect | One or several from your list of choices |
| Object reference | Another object in Danbyte, such as a VLAN, a rack or a user |

| Option | What it does |
|---|---|
| **Required** | An object can't be saved without a value |
| **Default value** | The value of new objects |
| **Hidden** | The values stay and can be searched, but aren't shown |

!!! warning
    When you make a field required, existing objects without a value can't be saved from their form until someone fills it in.

Under **Scope**, choose **Show only** or **Hide** to have the field on some objects only: by device type, device role, tag, VLAN range or prefix.

### Put them in groups {#custom-field-groups}

With many fields, add groups under **Customize → Custom field groups**, and pick the **Group** on each field. The groups become headings on forms and pages. A lower **Weight** puts
one higher, and **Start collapsed** folds it. Deleting a group keeps its fields.

## For one site only

With [site separation](../access/local-catalogs.md), a tag or field can belong to one site. Only users of that site are offered it.

Use the API: [Tags and custom fields API](../reference/api/tags-and-custom-fields.md). How it works inside: [Tags and custom fields: how it works](../architecture/tags-and-custom-fields.md).
