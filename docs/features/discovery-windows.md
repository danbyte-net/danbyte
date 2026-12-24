---
icon: lucide/monitor
---

# Discovery: Windows hosts

Danbyte reads the build, updates, programs and server roles of a Windows host, over SSH or WinRM. It then knows exactly
which CVEs are fixed, from Microsoft's own data.

An ordinary user on the host is enough for most of it.

## Prepare the host with SSH {#over-ssh}

SSH is the easier way. As an administrator on the host, in PowerShell:

```powershell
Add-WindowsCapability -Online -Name OpenSSH.Server~~~~0.0.1.0
Start-Service sshd
Set-Service sshd -StartupType Automatic
```

1. Allow port 22 from the Danbyte server in the firewall.
2. Make a user for Danbyte. For a key, put the public key in `%USERPROFILE%\.ssh\authorized_keys` of that user. For a
    member of Administrators it is `C:\ProgramData\ssh\administrators_authorized_keys`.
3. In Danbyte, add the [login](discovery-credentials.md) and accept the [host key](discovery-credentials.md#host-keys),
    as for Linux.

`cmd` and `powershell` must start for this user.

## Prepare the host with WinRM {#over-winrm}

For hosts without SSH. Danbyte only uses WinRM over HTTPS, on port 5986, with a certificate on both sides. A host's
certificate that isn't trusted is always refused.

Kerberos, NTLM, Basic and CredSSP don't work. Neither does WinRM without HTTPS, or from an Outpost.

1. On the host, make an HTTPS listener. Its certificate must name the host's DNS name as it is in Danbyte, or its IP
    address if Danbyte has no name:

    ```powershell
    New-Item -Path WSMan:\localhost\Listener -Transport HTTPS -Address * -CertificateThumbPrint <thumbprint> -Force
    ```

2. Turn on certificates for signing in:

    ```powershell
    Set-Item -Path WSMan:\localhost\Service\Auth\Certificate -Value $true
    ```

3. Make a *local* user, and add it to **Remote Management Users**. A domain user doesn't work.
4. Make a client certificate for it, with *Client Authentication* and the user as principal name, usually
    `user@localhost`. The host must trust its CA.
5. Tie the certificate to the user:

    ```powershell
    New-Item -Path WSMan:\localhost\ClientCertificate -Subject <upn> -URI * -Issuer <issuer CA thumbprint> -Credential (Get-Credential) -Force
    ```

6. Allow port 5986 from the Danbyte server in the firewall.
7. In Danbyte, turn on **Settings → Monitoring → Discovery → Host discovery → WinRM over HTTPS**.
8. Add a login of the kind **WinRM certificate**, with the certificate and its private key.

The Danbyte server must trust the CA of the host's certificate. Install its root on the server, or name a file with it
in `DANBYTE_DISCOVERY_WINRM_CA_BUNDLE`.

## What it can read {#what-a-standard-account-can-read}

Danbyte runs [one fixed PowerShell script](../architecture/discovery.md#windows-script) that only reads. It needs
Windows PowerShell 5.1, which Windows Server 2016 and Windows 10 and later have.

| | Administrator | Ordinary user |
|---|---|---|
| Release, edition and build | Yes | Yes |
| Programs | Yes | Yes |
| Architecture | Yes | Yes |
| Updates | Yes | From the registry. A cumulative update then has its build and no KB number |
| Roles and features of a server | Yes | No |

The tab **Packages** says for each what happened, such as *the account may not read them*.

### Let an ordinary user read the rest {#give-one-account-the-right-to-ask-wmi}

For the KB numbers and the server roles, give the user one right. Don't make it an administrator.

1. On the host, run `wmimgmt.msc`. Right-click **WMI Control** and choose **Properties**.
2. On **Security**, choose **Root**, then **CIMV2**, and press **Security**.
3. Add the user. Tick **Enable Account** and **Remote Enable**, and nothing else.
4. Read the host again. If it is still refused, restart the host once.

The user can then ask WMI for everything there that ordinary users of the host may see. This is
[Microsoft's own way](https://learn.microsoft.com/en-us/windows/win32/wmisdk/securing-a-remote-wmi-connection#allowing-users-access-to-a-specific-wmi-namespace).

## See the result {#what-is-stored}

On the device or VM, **Software → Packages** has the build and the programs, and **Software → Updates** the
[updates](#updates). **Software → Vulnerabilities** has the CVEs, with *OS build* under **Via**.

Programs aren't compared with CVEs. To do that, [map the application](vulnerabilities/mappings.md) to a product.

### Updates {#updates}

**Software → Updates** lists the updates of the host, the newest first. At the top is when it was last updated, and when Danbyte read it. The KB number leads to Microsoft's page.

![The updates of a Windows PC, with KB number, build and day](../assets/discovery/windows-updates.png)

An update without a KB number has its **Build**. With [Microsoft's data](#getting-the-data), Danbyte adds the number when it knows it.
{ #no-updates }

| You see | Do this |
|---|---|
| *The account may not read the updates.* | [Give it the right to](#give-one-account-the-right-to-ask-wmi) |
| *The updates could not be read.* | Read the host again. The error of Windows is below it |
| *The updates are not known yet.* | Read the host again. If an Outpost reads it, update the Outpost first |
| *The last read of this host did not get them* | The list is from an earlier read. Point at the icon for the reason |

To see which hosts have a KB, or weren't updated for long, use [Windows updates](windows-updates.md).

### Platform {#platform}

A read suggests the platform of the release, such as *Windows 11 26H2* or *Windows Server 2022*. It stands [beside the field](discovery-findings.md#found-values), and nothing changes until you accept it.

Use one platform for each release, because support ends for each on its own day. Enterprise and Education are supported a year longer, so they get their own, such as *Windows 11 24H2 Enterprise*. If you only have a general platform, *Windows 11* or *Windows Server*, that is used.

### OS build not matched {#which-product-a-host-is}

Danbyte never guesses. It says this when:

- the build isn't in its [table](../architecture/discovery.md#windows-products). It has Windows Server 2012 to 2025,
  Windows 10 1607 to 22H2 and Windows 11 22H2 to 26H2;
- the name of the system and its build don't fit together;
- the host didn't give the last part of its build.

## Get Microsoft's data {#getting-the-data}

| Source of the [vulnerability data](vulnerabilities/data.md) | What to do |
|---|---|
| Server | Nothing. **Get Microsoft updates** is on. It starts when Discovery has read the first Windows host |
| Browser, or file import | Import Microsoft's files, one for each month |

Only the names of months are sent to Microsoft, never the host or its build.
