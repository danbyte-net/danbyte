---
icon: lucide/file-code
---

# Export templates

An export template makes a text file from your objects: a list for another program, a DNS zone, a report. For the config of a device, see [Config templates](config-templates.md), which are made the same way.

## Make one {#create-a-template}

1. Open **Customize → Export templates** and press **Add export template**.
2. Pick the **Object type**, such as devices.
3. Write the template in [Jinja2](https://jinja.palletsprojects.com/en/stable/templates/):

    ```jinja
    {% for d in objects %}
    {{ d.name }},{{ d.serial_number }}
    {% endfor %}
    Total: {{ count }}
    ```

4. Press **Run preview** to see the result with your own data.
5. Set the **File extension** and save.

Mistakes in the template are marked while you type. **Render & download** in the list makes the file.
{ #preview-and-download }

`objects` has the objects you may see, and `count` how many there are. For all variables and filters, see [Variables in templates](../reference/template-variables.md).
{ #what-you-can-use-in-a-template }

## Older versions {#versions-and-restore}

The **Versions** tab has every text that was saved. Tick one to compare it with the present one, or two to compare them. **Restore this version** saves it again as a new one. How far back it goes depends on how long the [change log](change-log.md) is kept.

## Limits {#limits}

| | At most |
|---|---:|
| Objects | 50,000, and 200 in the preview |
| Time | 30 seconds |
| Size of the result | 32 MB |

An administrator can [change the last two](../reference/settings.md#template-render-limits-danbyte_template_render_). The file is always text, never a web page: HTML is downloaded as plain text.

## Permissions

You need *add*, *change* or *delete* on export templates. A template shows each person only what they may see themselves.

The calls are on [Automation API](../reference/api/automation.md#templates). How it works inside: [Automation: how it works](../architecture/automation.md#templates).
