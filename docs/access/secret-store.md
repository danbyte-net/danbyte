---
icon: lucide/vault
---

# Secret store

The secret store is where Danbyte keeps passwords and private keys. An administrator of all tenants chooses it under
**Settings → Security → Secret store**. It is off from the start, and these need it:

- [logins](../features/device-access.md) for devices and VMs, shared and personal;
- keys of Wi-Fi networks, IPsec, FHRP groups and routing;
- private keys of [certificate requests](../monitoring/certificates/request.md) and ACME accounts.

## Choose the store {#the-secret-store-for-issuance-keys}

| Store | Where the secrets are |
|---|---|
| Local | In Danbyte's own database, encrypted with `MONITORING_SECRET_KEY` |
| HashiCorp Vault / OpenBao | In your Vault. Danbyte only keeps a reference |
| Azure Key Vault | In your Key Vault. Danbyte only keeps a reference |

A plugin can add others. If a store isn't completely set up, it counts as off.

!!! warning "Keep MONITORING_SECRET_KEY safe"
    Without this key the secrets in the local store can't be read. A backup never has it, so keep a copy in a safe
    place apart from the [backup](../getting-started/backup-restore.md).

### Vault or OpenBao {#vault}

Enter the **Vault address**, the **KV v2 mount** (`danbyte` if you leave it) and a **Vault token**. An internal address
is fine.

!!! warning "HTTP sends the secrets in clear text"
    With **Allow plain HTTP**, the token and all secrets cross the network unencrypted. Use it only on a network you
    trust.

All tenants use the same token, so Vault can't keep them apart. Danbyte does: each tenant has its own folder, and no
login can point at another tenant's folder. Put secrets you write yourself on another mount, or in a folder that isn't a
tenant's, such as `danbyte/data/team/ssh`.

### Azure Key Vault {#azure-key-vault}

1. In Azure, make an app registration with a client secret.
2. Give it **Get**, **Set**, **Delete**, **Purge**, **Recover** and **List** on secrets. On a vault with RBAC, use the
    role *Key Vault Secrets Officer*.
3. In Danbyte, enter the **Key Vault URL**, **Directory (tenant) ID**, **Application (client) ID** and
    **Client secret**.
4. In a national cloud, also enter the **Sign-in endpoint**. Both addresses must use `https://`.

With *purge protection* on, Azure keeps a deleted secret until its own time runs out.

## Change to another store {#switching-stores}

Nothing moves when you change it. New secrets go to the new store, and old ones are still read from the old one. Leave
the settings of the old store until you have moved them:

```sh
# Count first, nothing is changed
.venv/bin/python manage.py migrate_secret_store --from local --to azure
# Move
.venv/bin/python manage.py migrate_secret_store --from local --to azure --apply
```

- Both stores must be set up while it runs.
- Each secret is read back before the old copy is deleted. You can stop it and run it again.
- `--tenant` limits it to one tenant.
- Logins that point at your own path in Vault or Azure are left alone.

!!! warning "Off stops all of it"
    When you turn the store off, nothing can use the saved logins and keys. They aren't deleted.

## Delete what is left over {#removing-orphaned-secrets}

A secret is deleted with its object. If the store couldn't be reached then, the secret stays behind. Find those with:

```sh
# List only
.venv/bin/python manage.py cleanup_secret_store
# Delete in the local store
.venv/bin/python manage.py cleanup_secret_store --delete
# Also in Vault and Azure. This can't be undone
.venv/bin/python manage.py cleanup_secret_store --delete --remote
```

`--tenant` and `--store` limit it. Listing needs **List** in Azure, and `list` on `metadata/` in Vault.

No command prints a secret. What was moved or deleted is in the change log.
