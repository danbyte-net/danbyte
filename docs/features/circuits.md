---
icon: lucide/git-pull-request-arrow
---

# Circuits

A circuit is a line you rent from a provider: internet, MPLS, dark fibre. It has a provider, a circuit ID and two ends. Find them under
**Circuits → Circuits**.

## Add a circuit {#add-a-circuit}

1. Add the [provider](#add-a-provider), and the circuit types you use (**Circuits → Circuit types**).
2. Open **Circuits → Circuits** and press **Add circuit**.
3. Type the **Circuit ID**, the provider's number for the line, and pick the **Provider**.
4. Pick the **Type** and the **Status**, and fill in the dates and the **Commit rate (kbps)**.
5. Save.
6. Add both ends on the **Terminations** tab.

You need *add* on circuits. A provider can have a circuit ID once.

## The two ends {#terminate-a-circuit}

A circuit has an **A side** and a **Z side**.

1. Open the circuit, then **Terminations**, and add a side.
2. As **Endpoint type**, pick one of your sites, or a [provider network](#add-a-provider-network) if the other end isn't yours.
3. Fill in what you know: port speed, cross-connect ID, patch panel and port. **Upstream speed** is for lines that are slower in one direction.
4. Press **Connect cable** and pick the port it is plugged into. See [Cabling a circuit](../dcim/cabling.md#cabling-a-circuit).

You can then follow the cable from the port out to the circuit.

### On a virtual machine {#terminate-on-a-virtual-machine}

A virtual router has no cable. As **Lands on**, pick **VM interface**, then the VM and its interface.

- An interface can have one circuit end. A side has a cable or a VM interface, not both.
- Leave **Site** empty to use the site of the VM. Another site is refused.
- Deleting the VM keeps the end, without the interface.

## Add a provider {#add-a-provider}

1. Open **Circuits → Providers** and press **Add provider**.
2. Type the **Name**.
3. Under **Support**, fill in what you need when you call: contract number, phone, email and **Portal URL**.
4. Set the **Support hours** and the **Account manager**. The page then shows *Available now* or *Outside hours*
5. Save.

### Color {#provider-colors}

The **Color** of a provider is used for its networks on the maps. A network can have its own.

## Add a provider network {#add-a-provider-network}

A provider network is the other end of a line that doesn't end at one of your sites, such as an MPLS cloud or an internet exchange.

1. Open **Circuits → Provider networks** and press **Add provider network**.
2. Pick the **Provider** and type a **Name**. **Service ID** is the provider's number for it.
3. Leave **Color** empty to use the provider's.
4. Save, and pick it as an end of your circuits.

## On the maps {#provider-networks}

| Map | Shows |
|---|---|
| [Topology](topology/layers.md#provider-networks) | A provider network as a card, with a line to each connected device. A circuit between two of your sites is a dashed line {: #circuits-between-two-sites-on-the-topology } |
| [Site map](site-map.md#provider-networks) | A provider network in the middle of the sites it serves |

A line is only drawn when both ends are known: connected by cable, or on a VM.

### The speed of a line {#link-speed-on-the-site-map}

The site map shows a speed on each line. For a circuit it uses the first of these that you filled in:

1. the commit rate
2. the port speeds of the ends, the slower one. With an upstream speed it shows both, `100/20M`
3. the speed of the interfaces it is connected to, the slower one

See [Link speed on the site map](../reference/api/site-map.md#link-speed) for cables and tunnels.

## Follow the availability {#circuit-slas}

A circuit can be in an [SLA](sla/rules.md#check-groups). It is measured on the addresses of the interfaces at its ends, or on an address you pick, such as the
provider's gateway. Maintenance of the provider can be left out.

The **SLA** and **Availability** columns are in the list, and on a provider's **Circuits** tab. **Add to SLA** is on the circuit's **Overview**.

## Delete {#deleting-several-at-once}

Tick rows and press **Delete**. A list first shows what goes and what is kept. A provider or type with circuits is kept. More than 1,000 are
deleted 1,000 at a time.
