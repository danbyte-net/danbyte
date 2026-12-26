---
icon: lucide/puzzle
---

# Plugins

A plugin adds something to Danbyte, such as pages, checks or another place for alerts. You install it on the server and turn it on for each tenant.

!!! danger "Only install plugins you trust"
    A plugin runs inside Danbyte and can read and change everything, also passwords.

## Install one {#install}

1. On the server, as the service user, install the package and name its module in `.env`. With several, put commas between them:

    ```bash
    sudo -iu danbyte
    cd ~/danbyte
    .venv/bin/pip install danbyte-acme-plugin
    echo 'PLUGINS=danbyte_acme_plugin' >> .env
    ```

2. In Danbyte, open [**Settings → Integrations → Plugins**](../reference/app-settings.md#integrations) and press **Apply changes**. It changes the database and restarts Danbyte. You need to be a superuser.
3. Turn it on for the tenant, on the same page.

### Without internet access {#upload}

Press **Upload plugin** and choose the source as `.tar.gz` or `.zip`. Then press **Apply changes**. Packages that the plugin needs must be installed by hand first.

Set `DANBYTE_PLUGIN_DIR` in `.env` to a folder outside the application, so that uploaded plugins outlive an upgrade.

## If it doesn't load

The page says **incompatible** or **error** beside the plugin, with the reason. Danbyte runs without it.

## Remove one

Turning it off hides its pages and keeps its data. To remove it, take it out of `PLUGINS` and restart, or use **Delete** for an uploaded one. Its tables stay in the database.

## Built-in plugins {#built-in-plugins}

Some parts of Danbyte are plugins too and say **Built-in**. You only turn them on or off.

To write one, see [Plugins: how to write one](../architecture/plugins.md).
