---
icon: lucide/wifi
---

# Wireless

A wireless LAN is a Wi-Fi network (SSID) with its security settings and the VLAN it leads to. Find them under **Wireless → Wireless LANs**.
Access points are [devices](../dcim/devices.md), and their antennas are on [Device types](../dcim/device-catalog/components.md#antennas).

## Add a wireless LAN {#add-a-wireless-lan-ssid}

1. Open **Wireless → Wireless LANs** and press **Add wireless LAN**.
2. Type the **SSID**.
3. Pick the **VLAN** it leads to.
4. Pick the **Security mode**, and the **Cipher** and **PMF** if you know them.
5. For a personal mode, type the **Pre-shared key**.
6. Save.

You need *add* on wireless LANs. An empty field means that it isn't documented.

**Groups** keep SSIDs together, such as *Corporate* and *Guest*. Add them under **Wireless → Wireless LAN groups**. A group with SSIDs in it can't be
deleted.

## Which settings fit together {#security-settings-that-go-together}

The form offers only what fits the mode:

| Mode | Cipher | PMF | Has a key |
|---|---|---|---|
| WPA2-Personal | Auto, AES-CCMP, TKIP | Any | Yes |
| WPA2-Enterprise | Auto, AES-CCMP, TKIP | Any | No |
| WPA3-Personal (SAE) | Auto, AES-CCMP, GCMP-256 | Required | Yes |
| WPA3-Enterprise | Auto, AES-CCMP, GCMP-256 | Required | No |
| WPA2/WPA3 together | Auto, AES-CCMP | Optional or required | Personal only |
| Enhanced Open (OWE) | Auto, AES-CCMP, GCMP-256 | Required | No |
| Open | None | Disabled | No |
| WEP | None | Disabled | Yes |

WPA Personal and WPA Enterprise are there for old networks.

PMF means Protected Management Frames. Filter the list by **PMF** to find the SSIDs without it.

## The key {#the-pre-shared-key}

- The key is kept in the [secret store](../reference/app-settings.md#security-secrets). Without one, a key can't be saved. The other fields can.
- On an SSID that has a key, leave the field empty to keep it.
- The eye shows the key. You need *reveal* on wireless LANs, and must [confirm it's you](../access/prove-its-you.md). It is written to the change log.
- Changing to a mode without a key deletes the key. The form says so first. So does deleting the SSID.

In the API, a change to a mode without a key is refused unless you also send `"psk": null`.

## Delete several {#deleting-several-at-once}

Tick them and press **Delete**. A list first shows what goes, and what is kept because it is in use. More than 1,000 are deleted 1,000 at a time.
