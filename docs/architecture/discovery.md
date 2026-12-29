---
icon: lucide/scan-search
---

# Discovery: how it works

How [Discovery](../features/discovery.md) reads hosts and ports, with the numbers and the reasons. For developers of
Danbyte. The modules are in `discovery/`, and what touches a host is in `danbyte_checks/`, which Outposts share.

| Module | What it does |
|---|---|
| `scope.py`, `shared_scope.py`, `exempt.py`, `gate.py` | What a profile covers, and what is left alone |
| `runner.py`, `outposts.py`, `outpost_api.py` | Runs, here and on Outposts |
| `danbyte_checks/inventory.py`, `inventory_windows.py`, `discovery/winrm.py` | Reading packages |
| `danbyte_checks/service_scan.py`, `discovery/nmap.py` | Scanning ports |
| `findings.py`, `inventory_findings.py`, `eol_findings.py`, `outpost_findings.py`, `accepting.py`, `automatic.py`, `seen.py` | Findings |
| `software.py`, `os_platform.py`, `os_windows.py`, `advisories.py`, `banner_builds.py` | What a reading feeds |
| `readings.py`, `host_updates.py`, `windows_updates.py` | What each source read about a host, and its updates |

## A run {#run}

A worker trusts nothing but the id of the run. It reads the profile again, and stops if it was turned off, lost its
authorisation, or the user who started it lost the right. The scope is worked out then and not when it was queued, so a
host that has left the tenant isn't contacted.

A scope of a role, region or VRF is decided by the same code that decides which checks a policy gives
(`monitoring.policy_scopes`). The two can then never differ.

Copying a policy's scope is a copy on purpose. If it followed the policy, somebody could widen what is read without a
new authorisation.

Runs have a queue of their own, so that a long one doesn't hold up the vulnerabilities. `inventory_dispatch` runs every
15 minutes: it queues what is due, gives up runs after 6 hours and work that no Outpost took in 30 minutes, and deletes
packages 30 days after they were removed.

## A public address {#public-address}

With `use_public_address` a profile reads a host at the outside of a static 1:1 NAT rule for its primary address.
`connect_addresses.rules_in_force` says which rules count, for Connect and Discovery alike, and
`connect_addresses.outside_of` finds them for the whole scope with one query.

A NAT rule needs no right on the host, so it is [weaker ground](logins.md#other-addresses) than the primary address. Someone
who can write rules could lead a login to a computer of their own. That is why:

- `scope.Limits` judges both addresses: exempt, deny subnets, link-local and the server's target policy.
- The host key must be accepted for that address and port. First use is refused in `inventory_work`, in `_read_all` and in
  `inventory_row`, so that no single mistake opens it.
- WinRM is left out. The name on its certificate would be checked against the DNS name of the outside address, which isn't
  the host's either.
- `_still_there` works everything out again just before each login: run, profile, rights, rule, limits and accepted keys.
  Otherwise a rule changed during a long run would still be followed. It has a database connection of its own, since the
  event loop may not use Django's.
- With *Run now* the rule and both its addresses are looked up with the rights of the user. Without a user, on a
  schedule, the [authorisation](../features/discovery-safety.md#authorisation) covers it. Turning the switch on clears it.
- Two public addresses for one host are no choice that Danbyte can make, so it is left alone.

A result keeps both, `address` and `inside_address`, as text. The API leaves the public address out for a user who may not
view the rule or the addresses.

A scan sends no login, so it isn't checked again before each address. What it finds belongs to the outside address, never
to the host: no key proves who answered. Open ports are kept for each address, so turning the switch on or off closes no
port of the other one.

An older worker that doesn't know the field reads the primary address.

## Signing in {#sign-in}

- The commands are constants. Nothing a user types is ever put in one, and a command that isn't in the list is refused.
- The host key is looked at in the handshake, before anything is sent. With *Accept new host keys* the login goes on the
  same connection, pinned to that key, so that a second connection can't be another host.
- SSH uses only the one login: no agent, no keys or settings of the server's own user.
- After an unreachable host only the other way in (SSH or WinRM) is tried. After a refused key the next login may
  follow, because no password was sent yet.

### WinRM {#winrm}

The certificate is checked for the name that the address has in Danbyte, but the connection goes to the address itself.
The name is never looked up again. The client's certificate and key reach the TLS library through files in memory, never
on disk. There is no code for plain HTTP. Kerberos would need system libraries that Danbyte doesn't ship.

## Windows {#windows-script}

Two scripts run in one login: this one, and [a second](#windows-antivirus) for .NET and the antivirus. Each is started as `powershell -NoProfile -NonInteractive -EncodedCommand <base64>`. The base64 has nothing that
cmd or PowerShell could expand. They write nothing. The first, laid out for reading:

```powershell
$ErrorActionPreference='Stop'
[Console]::OutputEncoding=[Text.Encoding]::UTF8
$cv=Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion'
# Runs one part, and notes 'ok' or the error that kept it from being read
$st=@{}
function W($n,$b) { try { $r=@(& $b); $st[$n]='ok'; $r } catch {
  $st[$n]=[string]$_.FullyQualifiedErrorId+'|'+[string]$_.CategoryInfo.Category } }
$os=W os { Get-CimInstance Win32_OperatingSystem }
$ar=W environment { (Get-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Control\Session Manager\Environment').PROCESSOR_ARCHITECTURE }
$hf=@(W hotfixes { Get-CimInstance Win32_QuickFixEngineering | ForEach-Object {
  [pscustomobject]@{ id=[string]$_.HotFixID; description=[string]$_.Description;
                     installed_on=[string]$_.InstalledOn } } })
$pk=@()
if ($st['hotfixes'] -ne 'ok') { $pk=@(W packages {
  $k=[Microsoft.Win32.Registry]::LocalMachine.OpenSubKey('SOFTWARE\Microsoft\Windows\CurrentVersion\Component Based Servicing\Packages')
  if (-not $k) { throw 'NoPackagesKey' }
  foreach ($n in @($k.GetSubKeyNames() -match '^Package_for_(KB|RollupFix)')) {
    $s=$k.OpenSubKey($n)
    if ($s) {
      if (@(112,128) -contains $s.GetValue('CurrentState')) {
        [pscustomobject]@{ name=[string]$n; high=$s.GetValue('InstallTimeHigh'); low=$s.GetValue('InstallTimeLow') } }
      $s.Close() } } }) }
$pr=@(); $pe=@()
foreach ($v in @(@('HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\*','x64'),
                 @('HKLM:\SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\*','x86'))) {
  $a=$v[1]
  $pr+=@(Get-ItemProperty $v[0] -ErrorAction SilentlyContinue -ErrorVariable +pe |
    Where-Object { $_.DisplayName -and -not $_.SystemComponent -and -not $_.ParentKeyName } |
    ForEach-Object { [pscustomobject]@{ name=[string]$_.DisplayName;
      version=[string]$_.DisplayVersion; publisher=[string]$_.Publisher; arch=$a } }) }
$st['programs']=<'ok', or '|PermissionDenied' when a key in $pe was refused>
$fe=@()
if ([string]$cv.InstallationType -ne 'Client') {
  $fe=@(W features { Get-CimInstance Win32_ServerFeature | ForEach-Object {
    [pscustomobject]@{ id=$_.ID; name=[string]$_.Name } } }) }
[pscustomobject]@{ schema=2; product_name=[string]$cv.ProductName; edition_id=[string]$cv.EditionID;
  display_version=[string]$cv.DisplayVersion; release_id=[string]$cv.ReleaseId;
  current_build=[string]$cv.CurrentBuildNumber; ubr=$cv.UBR;
  installation_type=[string]$cv.InstallationType;
  caption=<Win32_OperatingSystem Caption>; version=<its Version>;
  architecture=<its OSArchitecture>; environment_architecture=[string]$ar; parts=$st;
  hotfixes=$hf; packages=$pk; programs=$pr; features=$fe } | ConvertTo-Json -Depth 4 -Compress
```

`parts` says for each part if it was read or refused. An Outpost from before 0.22 sends `schema` 1 without it, and is
still read. WMI refuses an ordinary user from remote, but the registry doesn't. So hotfixes come from the servicing
packages there when WMI says no. The list can differ from that of `Get-HotFix`.

At most 20,000 programs, 2,000 hotfixes and 1,000 features are kept. Everything the host sends is stripped of control
characters and cut.

`HostOsFact.features` has the names of the roles in the language of the host, and `feature_ids` their numbers in the same order. It is
null when they are not known: the login was refused, or an Outpost from before 0.22 sent only names.

**Hidden programs.** An entry with `SystemComponent` is left out. It is mostly a part of a program that is in the list anyway: WiX, which
many installers are made with, [hides every package it brings along](https://docs.firegiant.com/wix3/xsd/wix/msipackage/) unless its
maker says otherwise. Nothing in the entry tells such a part from a program of its own. Hamachi and ZeroTier hide their package too, and
add a second entry of the same name that is shown, so they are found. ZeroTier leaves that one out when it is installed with
`ZTHEADLESS=Yes`, and is not found then.

### The second script: .NET and antivirus {#windows-antivirus}

Both together would not fit the 8191 characters `cmd.exe` takes. The second (`danbyte_checks/windows_facts.py`) runs on the same
SSH connection or in the same WinRM shell, for at most 45 seconds and never past the time the host has. If it fails, what the first
one read is kept and its parts say `failed`.

`parts` gets four more names: `framework`, `dotnet`, `antivirus` and `defender`. Each value has its source:

| Value | Read from | Documented by Microsoft |
|---|---|---|
| .NET Framework 4.5 and later | `NET Framework Setup\NDP\v4\Full`, `Release`, with Microsoft's table of lowest values | [Yes](https://learn.microsoft.com/dotnet/framework/install/how-to-determine-which-versions-are-installed) |
| .NET Framework 3.5 | `NDP\v3.5`, `Install` | Yes, the same page |
| .NET runtimes and SDKs | The folders `shared\<runtime>\<version>` and `sdk\<version>` under `Program Files\dotnet` and each `InstallLocation` of the 32-bit registry | [Yes](https://learn.microsoft.com/dotnet/core/install/how-to-detect-installed-versions) |
| Antivirus programs, Windows 10 and 11 | WMI `root/SecurityCenter2`, `AntiVirusProduct` | **No**. Only the API of Windows Security is, and it doesn't work on servers |
| Antivirus programs, the other hosts | Drivers in the load order group *FSFilter Anti-Virus*, by the company Microsoft gave the driver name to | [Yes](https://learn.microsoft.com/windows-hardware/drivers/ifs/allocated-altitudes) |
| Defender: on, passive, signatures | WMI `MSFT_MpComputerStatus` | Yes |
| Defender, when WMI refuses | The process `MsMpEng` and the settings `DisableRealtimeMonitoring` and `ForceDefenderPassiveMode` | [Yes](https://learn.microsoft.com/defender-endpoint/microsoft-defender-antivirus-compatibility) |
| Signatures of Defender, when WMI refuses | `Windows Defender\Signature Updates`, `SignaturesLastUpdated` | **No** |

- **Versions of .NET.** The list of programs has the number of the installer: *Microsoft .NET SDK 11.0.100* says 44.11.32122.
  Danbyte uses the version in the name, also for what an older Outpost sends, and drops the programs that the folders already gave.
  A folder that an uninstall left behind has no `<runtime>.deps.json` or `dotnet.dll`, and doesn't count.
- **Three answers.** `HostOsFact.antivirus` is `found`, `none` or `unknown`, and blank when the read didn't ask. Only the list of
  Windows Security can say `none`. The rows are in `HostAntivirus`, and each read replaces them.
- **Defender's service key** is on every Windows. It says "part of Windows" and nothing about being on. Without WMI it is only
  *on* when it runs, no setting turns it off or makes it passive, and no driver of another antivirus is there.
- **On or off for another antivirus** is one part of `productState`. Microsoft doesn't document it. Values other than on and off,
  such as snoozed or expired, are kept as not known.
- **Drivers.** Known makers only: anti-cheat drivers of games are in the same group. A driver says "installed", never "on".
- `Security Center\Provider\Av` in the registry isn't used. It isn't documented and keeps programs that are gone.

The answers in the tests are written by hand in the shape of the script, not recorded on hosts.

### Which product {#windows-products}

Microsoft names products, not builds, and some builds are shared: Windows Server 2025 and Windows 11 24H2 are both
26100. `vulnerabilities/msrc_products.py` has the table:

| Release | Build line | Variants |
|---|---|---|
| Windows Server 2012 | `6.2.9200` | Desktop, Server Core |
| Windows Server 2012 R2 | `6.3.9600` | Desktop, Server Core |
| Windows Server 2016 | `10.0.14393` | Desktop, Server Core |
| Windows Server 2019 | `10.0.17763` | Desktop, Server Core |
| Windows Server 2022 | `10.0.20348` | Desktop, Server Core |
| Windows Server 2022, 23H2 Edition | `10.0.25398` | Server Core only |
| Windows Server 2025 | `10.0.26100` | Desktop, Server Core |
| Windows 10 1607 / 1809 | `10.0.14393` / `10.0.17763` | x64, 32-bit |
| Windows 10 21H2 / 22H2 | `10.0.19044` / `10.0.19045` | x64, ARM64, 32-bit |
| Windows 11 22H2, 23H2, 24H2, 25H2 | `10.0.22621`, `10.0.22631`, `10.0.26100`, `10.0.26200` | x64, ARM64 |
| Windows 11 26H1, 26H2 | `10.0.28000`, `10.0.26300` | x64, ARM64 |

Desktop and Server Core are separate products, and so is each architecture of a client. When one of these isn't known, a
CVE counts only if all variants agree. Hotfixes are shown but not used: updates are cumulative, so the build says it
all.

The registry of Windows 11 still says *Windows 10*. A client with build 22000 or higher is named Windows 11.

### Which platform {#windows-platform}

`os_windows.py` takes the release from the same table as the CVEs, so that the two never call a host two things. The editions of a client with longer support have a platform of their own, because a platform has one date for the end of support. Desktop and Server Core share one. The end-of-life cycle follows from both, such as `11-26h2-w` for Pro and `11-24h2-e` for Enterprise. A build that isn't in the table gets what the host itself says. If that contradicts the build, only *Windows 11* is left, or nothing.

### Updates {#windows-updates}

`HostUpdate` has a row for each. A read without an answer about them changes none: the account was refused, Windows gave an error, or the Outpost is too old. What was known stays, with its day. WMI writes the month first in every language, and some updates have a raw FILETIME. A day in the future is dropped.

The build of a cumulative update gets its KB number only when Microsoft's document names one for it. A month with two of each says nothing about which is whose.

`HostOsFact` has the day of the newest update and when the list was last read. The two fields belong to no OS: a package
manager can fill them later.

`windows_updates.known` reads from Microsoft's monthly documents which build a KB brought on each release. It is cached
until another document is stored. `verdicts` is one SQL expression over the hosts, so lists filter and count it in the database.

Some releases take the same updates (`SHARED`): a PC on 26300.10251 calls its cumulative update 26100.10251.

## What sources read {#readings}

`HostReading` has a row for each host, field and source, written when the source reads (`core.host_reads.report`), and whether it differed then. A list asks only for rows that differ or whose record has changed since, so opening a page compares nothing for the whole fleet.

A name in a certificate is often another one than the host's, so it is only used for an empty field. Serial numbers that makers leave as a filler, such as *To be filled by O.E.M.*, are dropped.

## One profile, two runs {#two-kinds}

`InventoryProfile.kinds` is what a profile does: `service_scan`, `inventory`, or both. The columns are `kind` and
`also_kind`. A worker from before 0.22 only knows `kind`, so during an upgrade it does that one and never signs in
because of the other.

Each kind is an `InventoryRun` of its own with its own result, ports first. A profile has at most one open run of each
kind. `last_run_at` belongs to the profile, so one interval counts for both.

## Open ports {#service-scan}

An ordinary TCP connection from an ordinary process: no raw packets, no SYN scan and no root.

| | Limit |
|---|---:|
| Connection | 1.5 s, no second try |
| TLS handshake | 4.5 s |
| What the host says first | 2 s, 2 KB |
| Web page | 5 s, 64 KB |
| Kept of a banner | 512 characters |

- A port that refuses is an answer: the host is there. If no port was open and none refused, the result is
  `unreachable`, and ports known from before count as gone. A run in which no address answered is `nothing_read`.
- A redirect is written down and never followed.
- A page with the title *Danbyte* gets one more request, for `/api/health/`. That address is open to everybody and says
  the version. So Danbyte is found behind nginx, whose name is the one in the `Server` header. nmap doesn't do this.
- A certificate isn't checked. Judging it is the certificate inventory's work.
- What a host sends is stored as plain text and never run.

### Naming a program {#the-recog-data}

First Danbyte's own rules for the most common servers, then the data of [Recog](https://github.com/rapid7/recog) by
Rapid7 (BSD-2-Clause). Only its data is shipped, converted to JSON, with the licence and hashes in
`danbyte_checks/data/RECOG-NOTICE`.

`scripts/recog_build.py` converts it at build time and refuses a file whose hash isn't the pinned one. Its patterns run
on text that a host chose, and Python's regular expressions have no time limit. So a pattern that is slow on hostile
text is dropped at build time, and at most 512 characters are matched.

To update: read the changes upstream, set the new tag, commit and hashes in the script, run
`python3 -I scripts/recog_build.py <dir>`, look through the dropped patterns and the changed JSON, run
`manage.py test discovery`, and update `RECOG-NOTICE`.

### nmap {#nmap}

Danbyte builds all arguments itself, from fixed flags and numbers with limits:

```text
nmap -sT -sV --version-intensity <0-5> --unprivileged -Pn -n
     -p <ports> -T<2-4> --max-rate <connects per second>
     --max-retries 1 --host-timeout 300s --max-hostgroup <hosts at once>
     -oX - <IP addresses>
```

Targets are addresses, never names. There are no scripts, since those could try passwords, use exploits or send results
to others. It runs without a shell, never as root, in an empty folder, with at most 32 MB of output and 5 hours. The XML
may only have nmap's own DOCTYPE.

nmap isn't bundled, and its data files are never read, because of its licence.

## Findings {#findings}

Findings are worked out from what was seen and aren't stored. What is stored is what somebody accepted
(`AcceptedFinding`) or ignored. So *take back* can delete exactly what was made, and leaves alone what was changed
since.

They are accepted in the order they need each other: the application before its install, the service before the software
on it. Each is a small transaction, so that one that is refused doesn't hold up the others.

`AUTOMATIC` in `automatic.py` says for every kind if it may be accepted without a user, so that a new kind has to
choose. What decides which login a host gets is never accepted by itself: a shared login can follow the platform. It
runs with the rights of the user who authorised the profile, asked again each time, and never above the level they
authorised.

The finding `eol` (`eol_findings.py`) is about an application, not a port or a host. An open port and a read both lead to
it, so it needs *view* on IP addresses or on installed software, and an ignore is kept by its id in
`InventoryFindingDecision`. The clear names are worked out first, then who has them: a fixed number of queries. Removing
the product on the page of the application is kept as an ignore too, so that no run sets it again. What counts as clear
is in [Lifecycle](lifecycle.md#clear-products).

The host of an Outpost (`outpost_findings.py`) is a finding of kind `software` with an id of its own,
`software:outpost:<device or virtual_machine>:<id>`. An Outpost has no port to scan, so the address of its heartbeat is
compared with IPAM. `agent_ip` is therefore the source of the connection as our own proxy saw it
(`DANBYTE_TRUSTED_PROXY_DEPTH`), never what the agent sends. One address with two Outposts or two hosts gives nothing.
The name the agent gives only sets the confidence, because behind NAT the address is the router's. No run finds it, so it is
never accepted automatically.

Its install has `version_source` `outpost`. `heartbeat()` keeps the version: when the version or the address changed, else
once a day, remembered in the cache. A version that somebody enters clears `version_source`, and the install is then left
alone. `observed_version` stays blank: a read of packages clears that field, and deletes a discovery install that has it
when no package brings it any more.

A service whose port is closed later isn't deleted. The scan may have been blocked.

## On an Outpost {#outposts}

The server does all that decides: the scope, what is left alone, the authorisation, the logins and the keys. It queues
work for each host with the *id* of the login. The password is read when the Outpost takes the work, once, for its own
tenant, with `Cache-Control: no-store`.

What comes back is treated as foreign: only for hosts it took, only the ports it was given, with names and versions that
pass the parsers. The server works out fingerprints of host keys itself.

The server never steps in for an Outpost. From where it stands, the same address could be another host, under an
authorisation that was given for the Outpost's network.

An Outpost takes a batch at a time: twice *Hosts at once*, or about ten minutes of connections for a scan, at most 256
addresses.

## Tests

`discovery/tests_*.py`.
