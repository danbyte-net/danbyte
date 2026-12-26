---
icon: lucide/sparkles
---

# Automatic tags

A rule adds a tag to the devices and virtual machines that match, and takes it off when they no longer do. It can look at the
programs, software, services and open ports on a host, and at every other field, such as the site or the role.

To see hosts as failed in Governance as well, make a [rule on software](compliance/software.md).

## A host with SQL Server is a database host

You need *change* on tags and on the hosts, and *view* on installed software.

1. Open **Governance → [Rules](rules.md)**, press **Add rule** and choose **Find hosts and tag them**.
2. Under **Where**, type `sql server` and choose the program from the list. The list shows how many hosts have it.
3. Under **Add tag**, choose **Database**. If you don't have the tag yet, type its name and choose **Add tag “Database”**.
4. Look at **Preview**: "Would tag 14 hosts", with the hosts and what was found on them.
5. Press **Create rule**.

You can also [say it to the assistant](assistant.md#on-a-form), which fills in the form.

The rule's **Hosts** tab fills within a few seconds. A new host gets the tag after Danbyte has read it.

A tag that a rule set is an outline. A tag that someone set is filled. Point at an outlined one to see which rule set it, and when.

## Turn on a ready-made rule

Danbyte has 24 rules you can turn on, such as no antivirus, remote control programs, programs older than a version, or an open Telnet port.
None is on by itself. You need the same rights as for a rule of your own.

1. Open **Governance → [Rules](rules.md)** and choose **More → Ready-made rules**. **Hosts** shows how many hosts each rule fits now.
2. Press a rule to see those hosts, what was found on them, and the programs it looks for. Untick the ones you don't want.
3. Tick **Enabled**. To use another tag, press the pencil beside it.
4. Tick **Not allowed** if the hosts should also count as failed in **Governance → Compliance**. You choose the severity at the
   bottom of the page.
5. Press **Turn on …**. Nothing changes before that.

Each one becomes a rule of yours. **Open rule** goes to it. If you change its name or what it looks for, the list shows
**Changed** and leaves your changes alone.

Untick **Enabled** to turn a rule off. The rule stays, and its tag goes from the hosts. To take away **Not allowed**, edit the rule.

| Rules about | Which |
|---|---|
| Antivirus | No antivirus is on, Old antivirus signatures |
| Updates | Programs older than a version, .NET older than a version, No recent Windows update, Operating system out of support |
| Programs | Remote control programs, AI tools, Games, File sharing and private cloud storage, Private VPN, Scanning and password tools, A program you need is missing |
| Open ports | Logins without encryption, Remote desktop is open, Database is open, Industrial device |
| What a host is | Database server, Web server, Hypervisor or container host, Domain controller |
| A program in the wrong place | PC programs on a server, Server program on a PC, Remote control on a SCADA machine |

- **Not known yet** means that Danbyte has not read what the rule looks at. The link beside it opens [Discovery](discovery.md).
- **Needs an answer from you** asks for something only you know, such as which device roles are servers. You answer it once, and
  the other rules use it too.
- For **Programs older than a version** and **.NET older than a version**, you set the version of each program. Danbyte proposes the oldest one that is still
  supported if [end-of-life data](lifecycle.md) is on. Without a version, a program is left out.

## Different tags by version

Use this to mark what is too old: PostgreSQL 14 or older gets OBSOLETE, 15 and 16 get "Upgrade needed".

1. In the rule, press **Different tags by version**.
2. In the first row, choose **This or older** and enter `14`. Choose the tag OBSOLETE.
3. In the second row, choose **Between** and enter `15` and `16`. Choose the tag "Upgrade needed".
4. Press **Version** to add a row, or **Create rule**.

The first row that fits is used. A host with version 17 fits no row and gets no tag. How versions are compared is in
[Rules on software](compliance/software.md#versions).

## Leave a host out

1. Open the rule and its **Hosts** tab.
2. Press **Don't tag this host** beside the host. The tag goes at once.

The host is then under **Exceptions**. Press **Check again** there to take it back in.

In the form of a device you can't take off a tag that a rule set. The form has a link to the rule instead.

## When a tag comes and goes

| What happens | The tag |
|---|---|
| Danbyte reads a host | Is added or removed on that host, within a minute |
| An interface, its cable, link or address changes | The same, if the rule asks for interfaces |
| Its operating system goes out of support, or gets other dates | Is added or removed the same night, or at once when the dates change |
| The platform is gone from a host, or has no date any more | Is removed, if the rule asks for [OS support](compliance/checks.md#os-support) |
| The program is gone from a host | Is removed |
| Danbyte could not read the host, or not everything on it | Stays as it is |
| You change or switch off the rule, or delete it | Is removed from the hosts the rule set it on |
| Two rules set the same tag | Stays until neither of them matches |

Danbyte also looks at all hosts once a night. The host's **Change log** has one line for each change, with the name of the rule.

Two choices in the rule change this:

- **Keep the tag when it no longer matches** leaves the tag on the host. If you then delete the rule, it stays as if you had set
  it by hand.
- **Also remove the tag where it was set by hand** makes the rule decide alone. Without it, a tag that you set by hand stays.
  The preview lists the hosts that would lose it.

## Tags from a compliance rule

A compliance rule can tag the hosts that fail it, and the hosts that pass.

1. Open the rule under **Governance → [Rules](rules.md)** and press **Edit**.
2. Under **Tags**, choose a tag for **While this fails, add**, for **While this passes, add**, or two different ones for both.
3. Press **Save rule**.

| The host | Tag for failing | Tag for passing |
|---|---|---|
| Fails, also when it is acknowledged or snoozed | Is added | Is removed |
| Was checked and passes | Is removed | Is added |
| Is no longer checked | Stays until the next check | Is removed |
| Isn't one the rule is about | Is removed | Is removed |

Only devices and virtual machines get tags. End-of-life, vulnerability and software target checks have no tag for passing,
because they also pass hosts that Danbyte knows too little about.

The rule's page says how many hosts have each of the two tags.

## Also not allowed

A tag rule can make a compliance rule at the same time, so the host also counts as failed in **Governance → Compliance**.

1. In the tag rule, tick **Also not allowed** and choose a **Severity**.
2. Press **Create rule** or **Save rule**.

The new rule is called "… not allowed" and fails on the hosts that get the tag. It follows the tag rule until you change its
conditions. The two are one line under **Governance → Rules**. When you delete or turn off that line, you choose whether the check goes
too. You need *add* on compliance rules.

The tag rule sets the tag of the hosts that fail. For those that pass, edit the new rule and choose one under **While this passes, add**.

## Tags a rule can't use

A tag that gives access can't be set by a rule. Otherwise whoever installs a program on a host could decide which login Danbyte
uses there. This is refused both ways: such a tag in a rule, and a tag of a rule in one of these places:

- a shared login or a personal login
- a permission that is limited to a tag
- an approval rule
- a monitoring policy with checks that sign in, and a PRTG policy

Other places can use the tag, such as alert rules, SLAs and config contexts. The preview says which ones do.

A rule also can't ask for a tag that another rule sets. Use what the first rule asks for instead.

## Who may do it

| To | You need |
|---|---|
| See the rules | *view* on tags |
| Add, change or delete a rule, or leave a host out | *change* on tags, and *change* on the hosts |

A rule reaches the hosts that the person who saved it may change. If that person is limited to one site, so is the rule. When
they lose the right, the rule shows **Stopped** and its tags stay. Save the rule again to run it with your own rights.

With [site separation](../access/site-separation.md) on, you don't see a rule with a tag that belongs to another site.

Use the API: [Tags and custom fields API](../reference/api/tags-and-custom-fields.md#a-tag-rule).
