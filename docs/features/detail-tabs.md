---
icon: lucide/panel-top
---

# Tabs on detail pages

An object's page starts on **Overview**, with its other tabs beside it. Most
pages show them all. Pages with many - devices, virtual machines, sites, racks,
prefixes and applications - put related tabs in **groups**, so the bar stays
one row.

## Groups

- Point at a group to open its menu, then pick a tab.
- Click a group's name to open the tab you last used in it. **Components** and
  **Equipment** open the tab they are named after.
- The group with the open tab is filled and names it: **Monitoring** SNMP.
  Click it to see its menu.
- On a touch screen, the first tap opens the menu.

Counts show beside the tabs in the menu. A group shows the sum of its tabs, and
while one of them is open, the name and count of that tab. An
amber dot on a group means a tab in it has drift. A group with a single tab on
this object shows as that tab.

When the window is too narrow for the whole bar, the last groups move into
**More** at the end. The open tab always stays on the bar.

With the keyboard, ++arrow-left++ and ++arrow-right++ move along the bar,
++enter++ opens a menu, ++arrow-up++ and ++arrow-down++ move in it and
++escape++ closes it. ++arrow-right++ on a tab in a menu reaches its pin.

## Pin a tab to the bar {#pin}

Point at a tab in a menu and click its **pin**: the tab moves onto the bar,
before the groups, one click away. Click the pin beside it there to put it back
in its group.

Pins are yours, not the tenant's. They are saved on your account per kind of
page, so a tab pinned on one device is pinned on every device, in every
browser. On an object that doesn't have the tab, the pin does nothing.

## Default tab {#start-tab}

The house at the end of the bar sets the open tab as the default. Every page of
the same kind, such as every device, then starts on it. Press it again to go
back to Overview. The choice is saved in this browser. A link with `?tab=` always opens the tab it names.

## API

Pins are the `tab_pins` key of `GET/PUT /api/me/prefs/`: an object of page
pattern and tab ids, `{"/devices/$id": ["snmp", "routing"]}`. `null` clears
them all.
