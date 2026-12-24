---
icon: lucide/circle-off
---

# Vulnerabilities: exceptions

Add an exception when a CVE doesn't matter to you, or when you accept it for some time. It then leaves the counts, the
priorities, compliance and the messages. It stays in the list, with the reason.

## Add an exception {#adding-one}

1. Open a **Vulnerabilities** tab, or the **Affected** tab of a CVE.
2. Tick one or more rows and press **Add exception**.
3. Fill in the form and save.

| Field | |
|---|---|
| **Scope** | This device or VM, its platform or application, or **Whole tenant** |
| **Status** | **Not applicable**: it can't happen here. **Risk accepted**: it can, and you accept it until a date |
| **Reason** | Required |
| **Owner** | Who answers for it, a member of the tenant. Required |
| **Expires** | Required for **Risk accepted**, at most 365 days ahead |
| **Advanced** | What the [SBOM](../sbom.md#vulnerabilities-vex) says about it (VEX) |

You can't change the CVE or the scope afterwards. Delete the exception and add another.

When several exceptions fit, the most exact one is shown: the device or VM, then the platform or application, then the
tenant. For Windows hosts found by their build, only exceptions for the host or the tenant count.

## When it expires {#expiry}

An exception counts through its last day. The next day:

- its vulnerabilities are open again;
- the owner is told in the notifications bell;
- one message goes to the tenant's notification channels, if vulnerability messages are on.

Move the date to make it count again. Expired exceptions stay in the list **Exceptions** on the Vulnerabilities page,
with the change log on their own page.

## Permissions {#who-may-do-what}

You need *add*, *change* or *delete* on **Vulnerability exceptions**, and *view* on the device, platform or application.

A user whose role is limited to some sites can only add exceptions for devices and VMs at those sites. To name somebody
else as owner you need the [people picker](../../architecture/access.md#lists-of-people). Otherwise you are the owner.
