---
icon: lucide/hand
---

# ServiceNow without the script

What the [setup script](../servicenow.md#setting-up-servicenow) does, by hand. The names of menus differ a little between releases. You need no plugins.

1. **User Administration → Users → New.** Make a user such as `danbyte.sync` with a first and a last name, since the form in step 3 finds users by name. Set **Identity type** to *Machine*, or tick *Web service access only*. Give it the role `cmdb_read`, never `admin`.

    ![The user in ServiceNow, with a name and the identity type Machine](../../assets/servicenow/integration-user.webp){ width="420" }

2. **System Properties → All Properties.** Set `glide.oauth.inbound.client.credential.grant_type.enabled` to `true`. If it isn't there, make it as true/false. That empties the caches, so do it outside working hours.
3. Make the OAuth application as in [steps 4 to 6](../servicenow.md#setting-up-servicenow). If the field for the user is missing, add it with **Configure → Form Builder**.
4. In Danbyte, press **Test connection**. For tables it can't read, make read rules for the user.

| Table | Without it |
|---|---|
| `cmdb_ci_netgear`, `cmdb_ci_server` | No devices |
| `cmn_location` | No sites |
| `cmdb_model`, `core_company` | No models, no manufacturers |
| `alm_hardware` | Nothing ordered or in stock |
| `sys_dictionary`, `sys_db_object`, `sys_glide_object`, `sys_choice` | Columns have no types or choices |

An instance without this grant can use a user name and password: pick that under **Sign-in** in Danbyte.

## Undo

The script on the **Undo** tab removes the role `danbyte_read` and its rules. The user, the OAuth application and the property stay. Delete the first two yourself. Others may use the property.
