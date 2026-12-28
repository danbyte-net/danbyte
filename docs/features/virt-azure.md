---
icon: lucide/cloudy
---

# Microsoft Azure

Danbyte reads the virtual networks and virtual machines of the Azure subscriptions you choose. Since 0.23. It can't change, start or stop anything in Azure. How syncs and reviews work is on [Integrations](external-sync.md).

!!! note "Check the first sync"
    This was only tested with a copy made from Microsoft's documentation, not with a real subscription. Leave the mode on **Review** at first.

## Connect it {#connect}

### 1. Register an application in Azure {#app}

1. Sign in to the [Microsoft Entra admin center](https://entra.microsoft.com). You need at least the role *Cloud Application Administrator*.
2. Open **Entra ID → App registrations** and press **New registration**. Give it a name, such as `danbyte-read`, for accounts in this directory only.
3. On its **Overview**, copy the **Directory (tenant) ID** and the **Application (client) ID**.
4. Open **Certificates & secrets → Client secrets** and press **New client secret**. Copy its **Value** now. Azure shows it only once.

### 2. Give it the role Reader {#role}

Do this for each subscription that Danbyte may read. You need the right to assign roles there.

1. In the [Azure portal](https://portal.azure.com), open **Subscriptions** and the subscription.
2. Open **Access control (IAM)**, press **Add → Add role assignment** and pick the role **Reader**.
3. Under **Members**, press **Select members**, search for the name of the application and select it.
4. Press **Review + assign**. A new role can take 10 minutes to work.

### 3. Add it in Danbyte {#add}

1. Turn on **Azure sync** under **Settings → Integrations → Integrations**.
2. Open **Integrations → Virtualization sources**, press **Add source** and pick **Microsoft Azure**.
3. Enter the two IDs and the client secret.
4. On the **Subscriptions** tab, turn on what Danbyte may read, and press **Save and sync**.
5. If it asks **Where is West Europe?**, pick a site or make one. Networks and VMs come in without a site until then.
6. Accept the networks and VMs under **Review**. Addresses follow when their network is in Danbyte.

A subscription that you give access to later shows as **New** and waits. When you turn one off, what is in Danbyte stays.

## What you get {#what-you-get}

| In Azure | In Danbyte |
|---|---|
| Virtual network | A prefix for each address range, with the status *container* |
| Subnet | A prefix in it. The first address is the gateway |
| Virtual machine | VM with CPU, memory, disks and interfaces |
| Private address of a VM | IP address in the prefix of its subnet |
| Public address | IP address, with its DNS name. Also one that no VM uses |
| Public address on a VM | A static NAT rule to its private address, if you leave that on |
| Subscription and region | Cluster, such as *Production / West Europe* |
| Resource group | VM group |

IPv6 works like IPv4, but Danbyte sets no gateway. The card **At** *source* on the VM shows its size, image, region and Azure tags.

A new VM gets the status *Active*. If Azure has turned it off, its power shows that. Azure only says the name and version of the operating system while a VM runs, so Danbyte keeps the last one.

### DNS names of public addresses {#dns-names}

- An empty DNS name is filled in from Azure, also on an address you had already.
- A name that the sync set follows Azure. If the label is removed in Azure, the name here is emptied.
- A name that you wrote stays. If you empty a name that the sync set, it stays empty until the name in Azure changes.

### Names of regions {#regions}

A placement rule may have the name, *West Europe*, or Azure's code, `westeurope`. A cluster that 0.23.0-dev1 made has the code in its name and keeps it. You may rename it to *Production / West Europe*.

## DNS zones {#dns}

Danbyte can read the private and public DNS zones of the subscriptions you chose. It is off until you turn it on, and it needs no more than the role Reader. It never changes a zone.

1. Open the **DNS zones** tab of the source and press **Read DNS zones**. The zones are listed after the next sync, also under **IPAM → DNS**.
2. Turn on **Reconcile** for each zone that Danbyte must compare. The next sync compares its A, AAAA and PTR records with your addresses, as on [DNS](windows-dns.md#reconciliation-opt-in-per-zone).

The page of a zone says whether it is private or public, and to which virtual networks it is linked. Two resource groups can each have a zone of the same name; the **Resource group** column tells them apart. **Live records** shows its records of every type as they are in Azure now.

### Which address a record means {#dns-vrf}

The same private address can be in several VRFs. Danbyte only fills in a name when it is sure which address is meant:

| Zone | Where Danbyte looks |
|---|---|
| Private | In the VRFs of the virtual networks that the zone is linked to |
| Public | For public addresses only, in the **Address VRF** of the source |

If it isn't sure, the record says why, and nothing is changed:

| It says | What it means |
|---|---|
| in several VRFs | Two linked networks have the address |
| virtual network not in Danbyte yet | Accept the network under **Review**, or let Danbyte read its subscription |
| VRF not known | The zone is linked to no network, or a public zone has a private address |

### Good to know {#dns-more}

- A public address can have a name from Azure and another one in a zone. The [name from Azure](#dns-names) stays, and the other one is listed as **Name differs**. After you press **Accept**, the name from the zone stays.
- A zone that is deleted in Azure says **No longer in Azure**. Its records stay until you delete the zone here.
- If the zones can't be read, the rest of the sync goes on and the zones stay as they are. The **Skipped** tab says why.
- An alias record is only compared when Azure gives its address.

## VRFs and ranges used twice {#vrf}

Two virtual networks can use the same range. Danbyte never puts both in one VRF.

| Virtual networks | What happens |
|---|---|
| **One VRF for all** | All go in the **Address VRF**. One whose range is used by another gets its own VRF |
| **A VRF for each** | Each gets its own VRF |

If you have a prefix or address in the range already, the review asks which VRF the network is in, also in automatic mode:

- **It is the same network**: your prefix is used and stays as it is.
- **A new VRF**: it is another network that has the same range.
- **A VRF you have**.

To move a network later, change the VRF of its prefixes. New subnets and addresses then go there too.

## Gone in Azure {#gone}

Danbyte deletes nothing. The review lists it as **No longer in Azure**. For a VM, **Mark offline** changes its status. For a network, subnet or public address, **Mark deprecated** does. Only a NAT rule that the sync made is deleted when its public address leaves the VM.

If a subscription can't be read, the sync fails and changes nothing.

## What is left out {#left-out}

- VMs that a scale set made. The source shows how many. One that is in Danbyte already stays up to date.
- Address blocks on a network card. They are counted too.
- Addresses of load balancers, private endpoints and other services
- Network security groups, routes and costs. Peerings are only shown on the **Networks** tab.
- Azure Government and Azure in China

## Common errors {#errors}

| Danbyte says | What to do |
|---|---|
| The client secret is wrong | Copy the *Value*, not the *Secret ID* |
| The client secret has expired | Make a new one in Azure and enter it here |
| There are none for this application | Give it the role Reader on the subscription, then wait 10 minutes |
| Can't read *a subscription* | Its role was removed, or is only on a resource group. It must be on the subscription |
| Request limit | Nothing. The next sync tries again |

For a report, **Download diagnostics** on the source gives a file without names, addresses or IDs.

## Permissions {#rights}

| To | You need |
|---|---|
| Choose subscriptions, test, sync | *change* on virtualization sources |
| Accept | *change* on virtualization changes, and the right to add VMs, prefixes and IP addresses at the site |
| Let it add a VRF | *add* on VRFs |
| Say where a region is | *add* on placement rules, and *add* on sites to make one |

How it works inside: [Integrations: how it works](../architecture/integrations.md#azure).
