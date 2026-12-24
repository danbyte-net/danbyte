---
icon: lucide/bell-ring
---

# PRTG: alerts and maintenance

Use PRTG's status in Danbyte's [alerts](../../monitoring/alerts.md) and [SLAs](../sla.md), and share acknowledgements
and maintenance between the two.

## Get alerts from PRTG {#the-prtg-check}

1. Under **Monitoring → Engines**, add an engine of the kind **PRTG**.
2. Edit the connection on the **PRTG** page and add the engine under **Engines**.
3. Set the engine on the sites or locations that PRTG covers.
4. Add a [check](../../monitoring/checks.md) of the type **PRTG** to an address, or in a policy.

The check has the worst status of the device's sensors. To follow only some, fill in one of these on the check:

| Field | Example |
|---|---|
| `sensor_type` | `ping`, or the name PRTG shows, `Ping v2` |
| `sensor_tag` | `pingsensor` |

From here a PRTG check works as any other check: rules, silences, escalation and notifications.

The check is **unknown**, and raises no alert, when:

- PRTG has no device for the address, or several;
- the device is paused, or no sensor fits the type and tag;
- the last read failed, or is older than three times **Read every**.

## What PRTG's statuses become {#status-mapping}

Change the first six under **Status mapping** on the connection.

| PRTG | Danbyte |
|---|---|
| Up | Up |
| Warning, Unusual, Down (Partial) | Degraded |
| Down, Down (Acknowledged) | Down |
| Paused, Unknown, No Probe, Scanning, None | Always unknown |
| Not Licensed (over the limit of your PRTG licence) | Always unknown |

A device has the worst status of its sensors. Paused sensors are left out. A device whose sensors are all paused is
unknown.

## Acknowledgements {#acknowledgements}

**Acknowledgements both ways** on the connection is on from the start.

| You acknowledge | Then |
|---|---|
| An alert in Danbyte that comes from a PRTG check | The sensors behind it that are down are acknowledged in PRTG, with your name and note |
| Sensors in PRTG | The alert in Danbyte is acknowledged after the next read, when all sensors behind it are acknowledged |

PRTG can't undo an acknowledgement. If you take it back in Danbyte, it stays in PRTG.

## Maintenance {#maintenance-windows}

Turn on **Pause for maintenance windows** on the connection. When a confirmed window that silences devices starts,
Danbyte pauses those devices in PRTG until it ends.

- The pause comes within one read interval of the start.
- It follows when you move, shorten or cancel the window.
- When windows overlap, the pause lasts until the last one ends.
- A device somebody paused in PRTG is left alone. Danbyte only resumes its own pauses.

## Hear of changes at once {#push-notifications}

PRTG can tell Danbyte when a sensor changes. Danbyte then reads that device within seconds.

1. Edit the connection, turn on **Accept push notifications** and save.
2. On **Overview**, press **Make token** and copy the URL. It is shown once.
3. In PRTG, open **Setup → Account Settings → Notification Templates** and add one with **Execute HTTP Action**:

    | Field | Value |
    |---|---|
    | URL | The URL you copied |
    | HTTP Method | POST |
    | Payload | `sensorid=%sensorid&deviceid=%deviceid&laststatus=%laststatus` |

4. Add a trigger for a state change with this template on PRTG's root group. All sensors then use it.

**New token** makes a new URL, and the old one stops working. Danbyte accepts 60 notifications a minute for each
connection. The normal reads go on, so nothing is lost when one doesn't arrive.
