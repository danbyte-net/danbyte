---
icon: lucide/calendar-x
---

# End-of-life data

Danbyte can get the end-of-life dates of operating systems and software from [endoflife.date](https://endoflife.date).
You say which product each platform or application is, and the dates follow.

## Turn it on {#turn-it-on}

An administrator of all tenants does this. It is off from the start.

1. Open **Settings → Vulnerabilities & lifecycle → End-of-life data**.
2. Turn on **Enabled** and **endoflife.date**, and save.
3. Press **Refresh now**. After that it is read every day at 05:35.

**Days before the end** says from when something is *Support ending*, 180 days unless you change it. It also counts for
dates you enter yourself.

### Without internet access {#airgapped-installs}

1. On another computer, save `https://endoflife.date/api/v1/products/full` as a file.
2. Press **Import file** on the same card.

Or enter your own mirror as **Source URL**. It must use `https://`, and an internal address must first be
[allowed](../reference/app-settings.md#network-allowed).

## Say what a platform is {#map-a-platform}

1. Open the platform and press **Map** on the card **End of life**.
2. Pick the **Product**. Likely ones are first, under *Suggested*.
3. Pick the **Cycle**, such as 22.04. Save.

When the name says it clearly, such as *Ubuntu 22.04*, the card shows it as **Suggested**. Press **Use** and you are done.

You need *change* on the platform. A platform has only one cycle, so make one for each release: *Debian 12* and *Debian
13*, not only *Debian*. [Discovery](discovery-packages.md#platform-proposals) can propose the right one for each host.

If a product or cycle disappears from endoflife.date, the last dates stay, marked *Not in catalog*.

## Say what an application is {#map-an-application}

Do the same on an [application](applications.md), but pick only the product. The cycle comes from the version of each
install: `16.4` is cycle 16.

An application that [Discovery](discovery-findings.md) adds gets its product by itself when the name fits one product.
One that you already have gets the finding **Set end-of-life product**. If you remove a product, Discovery doesn't
propose it again.

## Add a product of your own {#custom-products}

For software that endoflife.date doesn't have, such as your own.

1. Open **Software & lifecycle → End-of-life products** and add one, with a **Name**.
2. On its page, press **Add cycle** for each release.

| Field | |
|---|---|
| **Cycle** | The start of the version. `3.2` counts for `3.2.7`. The longest that fits is used |
| **Released**, **Active support until**, **End of life**, **Extended support until** | The dates |
| **Latest version** | The newest release |
| **End of life reached** | When it is over and you don't know the date |

You then pick it like any other product, with the mark *Custom*. Other tenants don't see it. A product that is in use
can't be deleted. The **Key** can't be changed later.

## Where you see it {#status}

On the platform, in the column **End of life** in the lists of platforms, devices and VMs, on the tab **Installed**, and
in the [Lifecycle list](lifecycle-overview.md).

| Status | When |
|---|---|
| *Supported* | The end is far away, or the source says it is maintained |
| *Support ending* | The end is near |
| *End of life* | It has passed |
| *Unknown* | No product is set |

## Use it in compliance {#compliance-rules}

The check **End-of-life status** in a [compliance](compliance.md) rule fails devices and VMs whose platform is *End of
life*, *Support ending* or *Unknown*, as you choose. **Include installed software** also looks at the applications on
them.

Conditions of any rule can also ask for the [support of the operating
system](compliance/checks.md#os-support), together with other things.
