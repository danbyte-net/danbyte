---
icon: lucide/file-check
---

# Rules on configurations

A rule can check the configuration of your devices: which lines must be there, and which must not. Danbyte reads the
configuration from [Oxidized](../oxidized.md), from your [runner](../iac-runner.md) or from
[what you saved yourself](../stored-configs.md). It only reads. It never changes a device.

## Make one {#make}

1. [Add a rule](../compliance.md#create-a-rule) and give it a name.
2. Under **Check**, choose **Configuration**.
3. Under **Only objects where**, pick the **Platform**. Commands differ from one platform to the next.
4. Paste the lines under **Must have these lines**, **Must not have these lines**, or both.
5. Press **Try** under **Try it on a device**. You see what is missing, what isn't allowed and what was found.
6. Save.

**Preview** says how many devices the rule is for, and how many of them have a configuration.

## Write the lines {#lines}

- Paste them as the device shows them. Spaces at the end, blank lines and comments don't matter.
- `*` is any text: `ntp server *`. Within a line for Junos it stands for at least one character.
- Write `*` for a password, key or community. Danbyte refuses a line that has one. Words that everybody knows, such as
  `public`, are fine.
- An indented line is looked for under the line above it. So `transport input ssh` can be asked for under
  `line vty 0 4` only.
- What you ask for under **Must have** is fine under **Must not have**. This way you can allow your own NTP servers and
  no others.

### Each block {#blocks}

Open **Blocks and patterns** to check every interface, or anything else that has lines of its own.

| Field | |
|---|---|
| **Look in** | **Each block** checks every block by itself |
| **Blocks that start with** | Which ones, such as `interface GigabitEthernet*` |
| **Only blocks that have** | Leaves out the others. `switchport mode access` keeps the access ports |

A device fails when one block does. For Junos, write the whole path in the lines instead: each block can't be checked
there.

### Patterns {#patterns}

With **Lines are patterns**, each line is a Python pattern. It must fit a whole line. Use `.*telnet.*` for a part.

## Examples {#examples}

| Platform | You want | Must have | Must not have |
|---|---|---|---|
| Cisco IOS | Your time server and no other | `ntp server 192.0.2.1` | `ntp server *` |
| Cisco IOS | Only SSH on the lines | `line vty 0 4`<br>` transport input ssh` | |
| Cisco IOS | Access ports are protected | `spanning-tree portfast`, in blocks `interface *` that have `switchport mode access` | |
| Arista EOS | No community public | | `snmp-server community public*` |
| Juniper Junos | SSH and no Telnet | `set system services ssh` | `set system services telnet` |
| FortiOS | Your time zone | `config system global`<br>`    set timezone *` | |

## Results {#results}

| | Means |
|---|---|
| **Passed** | All is as the rule says |
| **Failed** | A line is missing, or one is there that isn't allowed |
| **Not known** | There is no configuration to look at. It never counts as passed |

Open the rule and go to **Results**. Each device has the source and the day of its configuration. The device's
compliance page shows the lines. **Copy missing lines** copies them with the line they belong under. The number of a
line and **Show in configuration** open the device's configuration at that line.

Passwords and keys are shown as `•••`.

### In the configuration {#marks}

Open the device, then **Software** and **Config**. The lines that break a rule have a tint in the colour of the rule's
severity. Point at one to see which rules, and what is wrong:

| | |
|---|---|
| **Not allowed** | The line must not be there |
| **Must be** | The line is there with another value, such as `transport input telnet ssh` where the rule wants `transport input ssh` |
| **Missing** | This line is there, but one that belongs under it isn't. An interface without `spanning-tree portfast` is marked at `interface …` |

**Must be** is only said of commands that stand once at their place, such as `mtu` or `switchport mode`. It is never
said of those that can stand several times, such as `ntp server`, and not for patterns or lines with `*`. The line it
belongs under is marked with **Missing** as well.

Above the text it says how many lines break how many rules. The arrows go from one to the next, and *Enter* goes to the
name of the rule. What is missing without a line it belongs under is listed there too. **Mark lines** switches the marks
off in this browser. **Copy** and **Download** give the text without them.

The marks are for the text that was checked and no other. An older version from **History** has none. A new one says
**Not checked yet** until Danbyte has checked it.

The configuration that is checked stands first on the **Config** tab. The other source, if there is one, is below it.

You need *view* on compliance rules and *view config* on the device. Virtual machines have the marks too. A rule marks
at most 1,000 lines.

### Not known {#not-known}

| You see | |
|---|---|
| **Waiting to be checked** | Danbyte will read it soon |
| **No configuration yet** | None of the three sources has one, or it is older than 30 days |
| **The last backup didn't work** | Oxidized couldn't read the device |
| **Oxidized doesn't answer** | Danbyte tries again later. An older result stays for now |
| **The configuration stops in the middle** | It wasn't read to its end |

A rule with a line that nothing in the configuration is like, such as `line vty 0 44`, passes when it only says what
must not be there. The result then says *No line "line vty 0 44"*, so that a typing mistake shows.

## When it is checked {#when}

A device is checked when you save the rule, when it has a new configuration, and when its Oxidized node changes. A
device that newly fits **Only objects where** is checked the next night. **Check now** under **Results** tries those
that aren't known again.

## Permissions {#permissions}

| To | You need |
|---|---|
| Write such a rule, or try it | *add* or *change* on compliance rules, and *view config* on **all** devices. For VMs also on all VMs |
| See the lines that were found, and the marks | *view config* on the device |
| See who passes and fails | *view* on compliance rules, and on the device |

!!! note
    Whoever may see rules also sees what they ask and who fails, such as a device that fails *No community public*.

**Block merging** isn't there for these rules: a change in Danbyte doesn't change what runs on a device.
