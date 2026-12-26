---
icon: lucide/shield-check
---

# Support contracts and warranties

Enter your support contracts, and see which devices are covered and which contract ends next.

## Add a contract {#contracts}

1. Open **Software & lifecycle → Support contracts** and add one. It needs a manufacturer and a **Contract number**.
2. Enter **Start** and **End**. The end is the last day that is covered. Empty means that it has no end.
3. Save, open the tab **Devices** and press **Add devices**.
4. Pick them, or paste their **Serial numbers**, one on each line.

Serial numbers that match no device, or more than one, are listed. Nothing is guessed.

You can also [import](import-export.md) contracts and their devices. The contract itself, as PDF, goes on the tab
**Documents**.

**Warranty end** on a device's form is the last day of its warranty. It counts as coverage too.

## Is it covered? {#coverage-status}

The latest of a device's contracts and its warranty decides:

| Status | When |
|---|---|
| *Covered* | The end is far away, or there is none |
| *Expiring* | It ends within 90 days |
| *Expired* | All have ended |
| *Not covered* | No contract and no warranty |

An administrator of the tenant changes the 90 days under **Settings → Vulnerabilities & lifecycle → Support coverage**,
to 1 to 730.

You see it on the device's **Overview**, in the column **Coverage** in the list of devices, in the
[Lifecycle list](lifecycle-overview.md) and in a widget on the [dashboard](dashboard.md). The device's page also tells
you when a contract runs longer than the maker supports the hardware.

## Get a message {#notifications}

Pick channels under **Notifications** on the contract. They get one message when it is about to end and one when it has
ended. The [summary email](email.md#email-digest) lists them too.

## Use it in compliance {#compliance-rules}

The check **Support coverage** in a [compliance](compliance.md) rule fails devices that are *Expired*, *Not covered* or
*Expiring*, as you choose.

## Permissions {#permissions}

| To | You need |
|---|---|
| See and change contracts | **Support contracts** |
| Add devices to a contract | *add* on **Support coverage**, and *view* on the contract and the devices |
| See what a contract costs | *view cost* on **Support contracts** |

- Only superusers and administrators have *view cost* from the start. Without it, the cost is left out everywhere, also
  in exports, the API and the change log.
- A user limited to some sites sees and counts only the devices at those sites.
