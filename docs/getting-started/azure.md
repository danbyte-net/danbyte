---
icon: lucide/cloud-upload
---

# Install in Azure

A template makes one server in your Azure subscription and installs Danbyte on it. It takes about 10 minutes.

!!! warning "New"
    This way to install is new. For a server you depend on, use the [installer](installation.md).

## What it makes

| In Azure | What |
|---|---|
| Virtual machine `danbyte` | Ubuntu 24.04, with everything Danbyte needs on it |
| Disk `danbyte-disk` | 64 GB, Standard SSD |
| Public address `danbyte-ip` | An address that stays the same, and a name |
| Network `danbyte-vnet`, with `danbyte-nic` | A network of its own |
| Firewall rules `danbyte-nsg` | Ports 443 and 80 open for everybody. SSH only for the address you give |

Azure bills you for the server, the disk and the public address, also when nobody uses Danbyte. Azure shows the price of each size when you choose one. A server that you stop in the portal costs nothing itself, but the disk and the address still do.

## Before you start

- A subscription where you may make resources.
- Your own public address, if you want to use SSH.
- For your own domain: the right to add a name to its DNS.

## Install

1. Open **[Deploy to Azure](https://portal.azure.com/#create/Microsoft.Template/uri/https%3A%2F%2Fraw.githubusercontent.com%2Fdanbyte-net%2Fdanbyte%2Fmain%2Fdeploy%2Fazure%2Fazuredeploy.json)** and sign in.
2. At **Resource group**, press **Create new** and give it a name, such as `danbyte`. Use it for nothing else.
3. Choose the **Region** and fill in the rest:

    | Field | What to write |
    |---|---|
    | **Admin Username** | Your user name for SSH. Not `danbyte` |
    | **SSH public key source** | **Generate new key pair** makes a key and lets you download it. Or use one you have, and paste the whole line from your `.pub` file |
    | **Allow Ssh From** | Your public address, or a range such as `203.0.113.0/24`. Empty keeps SSH closed |
    | **Vm Size** | At least 2 vCPU and 4 GB of memory. 8 GB is better. See [Sizing](sizing.md) |
    | **Site Name In Azure** | The first part of the name in Azure. Empty makes one |
    | **Your Own Domain** | Your own name for the site, such as `danbyte.example.com`. Empty uses the name in Azure |
    | **Location** | Leave it as it is |

4. Press **Review + create**, then **Create**.
5. When Azure is done, open **Outputs**. `site` is the address of Danbyte and `ssh` is the command to sign in to the server.

**To upload the template yourself,** get `deploy/azure/azuredeploy.json` from Danbyte's source code. Search for **Deploy a custom template** in the portal, press **Build your own template in the editor → Load file** and choose the file.

If Azure made the key, add the file you downloaded to that command: `ssh -i danbyte.pem azureuser@…`. You can only
download it once.

Danbyte is installed after Azure says it is done. That takes about 5 minutes more, and longer on a small server.

**With your own domain,** add a `CNAME` in your DNS now. It goes from your name to the name in Azure, which is the part after `@` in `ssh`.

**If Azure refuses the size,** it isn't sold to you in that region. Write another, such as `Standard_D2s_v5`, or `Standard_D2lds_v5` with 4 GB. It must be x86-64 and generation 2.

## Get the password {#password}

You can read the first password of the user `admin` for one hour after you first show it. Then it is deleted from the server.

**With SSH:**

```bash
sudo danbyte-first-boot password
```

**Without SSH:**

1. In the portal, open the virtual machine `danbyte` and press **Operations → Run command → RunShellScript**.
2. Write this and press **Run**:

    ```bash
    danbyte-first-boot password
    ```

Azure keeps a copy of the answer on the server, in a folder only root can read. People who may see the virtual machine in Azure may be able to read it too.

Then:

1. Open the address and sign in as `admin`. The browser warns about the certificate, because it is self-signed.
2. Change the password at once under [**Preferences → Sign-in & keys → Password**](../reference/app-settings.md#prefs-password).
3. Follow the [first-time setup](../features/onboarding.md).
4. Turn on [two-factor sign-in](../features/sign-in.md#two-factor-sign-in-mfa). Everybody on the internet can open the sign-in page.

If you lost the password, sign in with SSH and set a new one:

```bash
sudo -iu danbyte danbyte users passwd admin
```

## Get a real certificate

1. Under **Settings → Security → Secret store**, choose [**Local**](../access/secret-store.md#the-secret-store-for-issuance-keys).
2. Get a certificate from [Let's Encrypt](../monitoring/certificates/site.md#from-acme), with **HTTP-01, over port 80** and the name of your site.

If the browser still says *Not secure*, close all its windows and open the site again. It remembers that you accepted the
old certificate.

Let's Encrypt limits how many certificates it gives for one domain. All names in Azure share one limit, so it may refuse yours. Try again later, or use your own domain.

## Who may use SSH

Open `danbyte-nsg` in the portal and choose **Inbound security rules** in its menu. Change the source of the rule `ssh`, or add a rule for port 22 with your address as source. You change nothing on the server.

`danbyte-harden status` says that SSH is open for every address. That is the firewall on the server. Azure's is in front of it.

## Update

Update Danbyte [from its own page](upgrading.md#from-danbyte), as on any server. Don't use the template for that. Ubuntu's security updates install by themselves.

## Backup

The disk isn't backed up. Set up [backups](backup-restore.md) to another place, and keep a copy of `/opt/danbyte/danbyte/.env`.

## If it goes wrong {#problems}

With SSH, or with **Run command** and no `sudo`:

```bash
sudo danbyte-first-boot status
```

| It says | Do this |
|---|---|
| **running** | Wait. It goes on by itself after a restart |
| **done** | Danbyte is installed |
| **failed** | It says why. Look at the end of the log: `sudo tail -n 50 /var/lib/danbyte-first-boot/private/install.log`. Then `sudo danbyte-first-boot retry` |
| Command not found | Wait a minute, the server is starting |

**If Azure says *Changing property 'osProfile.customData' is not allowed*,** there is a Danbyte server in that resource
group already. It isn't changed. Open the template again and choose **Create new** at **Resource group**.

## Remove it

Open the resource group in the portal and press **Delete resource group**. This deletes the server, the disk and all data in Danbyte. Nothing is billed after that. If you have a `CNAME`, delete it too.

How it works inside: [The Azure template](../architecture/server.md#azure-template).
