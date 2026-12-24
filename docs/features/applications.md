---
icon: lucide/app-window
---

# Applications

Record which software runs on which device or VM, and in which version. You then see what
[loses support](lifecycle-overview.md), what has [known vulnerabilities](vulnerabilities.md), and which
[traffic](application-flows.md) it needs.

| To | See |
|---|---|
| Write down which traffic an application needs, and draw it | [Application flows](application-flows.md) |
| Export the list for a customer or a scanner | [SBOM](sbom.md) |
| Use the API | [Applications API](../reference/api/applications.md) |

## Add an application {#the-catalog}

1. Open **Software & lifecycle → Applications** and add one, such as *PostgreSQL*.
2. Choose a **Parent** if you want a tree: *Payments › Checkout › checkout-api*.
3. Save.

A parent can't be deleted while it has children, and an application not while it is installed or has flows.

## Say where it is installed {#installed-software}

1. Open the device or VM and go to **Software → Installed**.
2. Press **Add software**. Pick the application and enter the **Version**.

You can also do it from the application, on the tab **Installed on**, or [import](import-export.md) a file.

| Field | |
|---|---|
| **Cycle** | The release that decides the end of life. Empty takes it from the version: `16.4` is 16 |
| **Services** | The [services](../dcim/devices.md#the-device-page) it answers on, such as `http` and `https` for nginx |
| **Released**, **End of support** | Your own dates. They are used before those of the cycle |
| **License**, **Package URL**, **CPE** | For the [SBOM](sbom.md). Empty uses the application's |

To get the dates, [say which product it is](end-of-life-data.md#map-an-application) on the card **End of life** of the
application.

## Let Discovery fill it in {#package-names}

[Discovery](discovery-packages.md#applications-from-packages) reads the packages on your hosts. Under **Package names**
on the application, say which of them are this application, one on each line:

| Entry | Takes |
|---|---|
| `deb:nginx` | The package on Debian and Ubuntu |
| `rpm:httpd` | The RPM package |
| `deb:postgresql-1*` | `postgresql-16`, `postgresql-17` and so on |
| `nginx` | It as a deb, rpm or apk package |
| `generic:Mozilla Firefox*` | A Windows program |

`*` is the only wildcard, and 50 entries are the most. An install you made yourself keeps your version. If Discovery
reads another, the tab says so.

## Install several at once {#application-groups}

A group is a list of applications, such as all that a web server runs.

1. Open **Software & lifecycle → Application groups** and add one.
2. On its tab **Applications**, add the applications, with a version if you like. **Include children** also takes those
    below.
3. On a device or VM, go to **Installed** and press **Assign group**. You can also choose groups in the form of a new
    device.

| When you | Then |
|---|---|
| Assign a group | Each application is installed, unless the host already has it |
| Add an application to it, or remove one | All hosts with the group follow |
| Change a version | Installs that nobody has changed follow |
| Take the group away | Its installs are deleted. Those you have changed stay |

A group that is in use can't be deleted. A [device profile](device-profiles.md) can assign groups for you. Ansible gets
them as `app_group_<slug>`, see [the inventory](iac-runner.md).

## Permissions {#permissions}

| To | You need |
|---|---|
| Change applications and groups | *change* on **Applications** or **Application groups**. They belong to the whole tenant |
| Record what is installed | *add* on **Installed software**. It follows the site of the device or VM |
| Assign a group | *add* on the group's assignments and on installed software. To take it away, *delete* on both |

How it works inside: [Applications: how it works](../architecture/applications.md).
