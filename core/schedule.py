"""What Danbyte runs periodically, and how often - for every install shape.

``manage.py run_scheduler`` reads this table and runs every task from one
long-lived process: the ``danbyte-scheduler`` unit on bare metal, the
``scheduler`` service in a container install. Each run is a fork of that
process, so a job no longer pays for a Python and Django start-up of its own.

A few tasks keep their own systemd timer on bare metal (``own_timer``): the ones
that write the app tree or certificates and so run under a different sandbox,
the auto-upgrade that stops the scheduler while it works, and the backups.
``core/tests_schedule.py`` holds those timers, the Makefile and this table to
one another.

Adding periodic work means: write the management command and add one row here
(plus a ``.service``/``.timer`` pair only for an ``own_timer`` task).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time, timedelta
from functools import cached_property

MINUTE = 60
#: How long after its time a daily job counts as late.
LATE_AFTER = timedelta(hours=1)


@dataclass(frozen=True)
class ScheduledTask:
    """One periodic job: a systemd unit, and the commands its timer fires."""

    #: systemd unit basename, minus the .service/.timer suffix.
    unit: str
    #: Management commands, run in order (a couple of units run two). A command
    #: may have arguments after it.
    commands: tuple[str, ...]
    #: Fixed interval in seconds, mirroring ``OnCalendar=*:0/N``.
    every: int | None = None
    #: Wall-clock times ("HH:MM"), mirroring ``OnCalendar=*-*-* HH:MM:SS``.
    at: tuple[str, ...] = ()
    #: Whether a container install runs it. Upgrading is the one thing a
    #: container does *not* do for itself - the image is the unit of upgrade -
    #: so the auto-upgrade beat is bare-metal only.
    in_container: bool = True
    #: What the Jobs page calls it, and one line on what it does.
    title: str = ""
    does: str = ""
    #: What a person misses while it is off. Asked before it is switched off.
    stops: str = ""
    #: Why it has no switch: Danbyte's own health needs it, or it has a setting
    #: of its own.
    fixed: str = ""
    #: *Run now* may start it. Not one that sends mail to people.
    by_hand: bool = True
    #: The names ``record_run`` logs its runs under; its own name when empty.
    runs: tuple[str, ...] = ()
    #: Bare metal runs it as its own systemd timer, not in the scheduler.
    own_timer: bool = False
    #: Unit of a task that, when both fall due together, should finish first
    #: (briefly waited for - see ``core.beat.AFTER_WAIT``).
    after: str | None = None
    #: A command for short rounds between two runs, and every how many seconds.
    #: Only the scheduler does these: a timer or cron runs ``commands`` alone.
    between: str = ""
    between_every: int = 0
    #: Its start and end are logged at debug level.
    quiet: bool = False

    @property
    def name(self) -> str:
        """The short name logs, ``--run`` and ``DANBYTE_SCHEDULER_OFF`` use."""
        return self.unit.removeprefix("danbyte-")

    @cached_property
    def round(self) -> ScheduledTask | None:
        """The short round in between, with a slot and a lock of its own: the
        run itself never has to wait for one."""
        if not self.between:
            return None
        return ScheduledTask(unit=f"{self.unit}-between", commands=(self.between,),
                             every=self.between_every, quiet=True)

    def slot(self, now: datetime) -> str | None:
        """A key that changes exactly when this task next becomes due, or None
        when it is not due yet today.

        Comparing slots rather than tracking deadlines means a scheduler that
        was asleep, restarted, or a second late still runs each occurrence once,
        and never runs an occurrence twice - the same catch-up behaviour
        ``Persistent=true`` gives the systemd timers.
        """
        if self.every:
            # Counted on the local clock, so *:0/N means :00, :N, ... here as
            # it does in OnCalendar=, half-hour time zones included.
            offset = now.utcoffset().total_seconds() if now.tzinfo else 0
            return str(int(now.timestamp() + offset) // self.every)
        # Wall-clock: due once per calendar day per listed time, and only once
        # that time has passed. Before the first one, nothing is due.
        passed = [t for t in sorted(self.at) if now.strftime("%H:%M") >= t]
        return f"{now:%Y-%m-%d}:{passed[-1]}" if passed else None

    @property
    def run_names(self) -> tuple[str, ...]:
        return self.runs or (self.name,)

    def is_late(self, now: datetime, began: datetime) -> bool:
        """Whether turns went by since ``began``: three of a job that runs every
        few minutes, or one of a daily job that is over by :data:`LATE_AFTER`.
        ``began``: its last start, or when it could first run if that is later."""
        if self.every:
            return (now - began).total_seconds() > 3 * self.every + MINUTE
        # The wall clock of the day it falls on, as in next_at.
        naive = (now - LATE_AFTER).replace(tzinfo=None)
        times = [datetime.combine(naive.date() - timedelta(days=d), time.fromisoformat(t))
                 for d in (0, 1) for t in self.at]
        return began < max(t for t in times if t <= naive).astimezone()

    def next_at(self, now: datetime) -> datetime:
        """When it is due next, on the clock of ``now`` (:meth:`slot`)."""
        if self.every:
            seconds = now.timestamp() + now.utcoffset().total_seconds()
            return (now + timedelta(seconds=self.every - seconds % self.every)).replace(
                microsecond=0)
        # The wall clock of the day it falls on: that day may have another offset.
        naive = now.replace(tzinfo=None)
        times = [datetime.combine(naive.date() + timedelta(days=d), time.fromisoformat(t))
                 for d in (0, 1) for t in sorted(self.at)]
        return next(t for t in times if t > naive).astimezone()

    @property
    def cadence(self) -> str:
        if self.every:
            mins = self.every // 60
            return "every minute" if mins == 1 else f"every {mins} minutes"
        if len(self.at) > 2:  # spread evenly over the day
            return f"every {24 // len(self.at)} hours"
        return "daily at " + ", ".join(sorted(self.at))


#: Materialising the effective checks is what makes them dispatchable, so when
#: both fall due together dispatch waits for materialise (``after``): a fresh
#: install measures something on its first pass instead of reporting "0 due"
#: until the next materialise.
SCHEDULE: tuple[ScheduledTask, ...] = (
    ScheduledTask(
        unit="danbyte-materialise",
        commands=("materialise_checks",),
        every=5 * MINUTE,
        title="Assign checks to addresses",
        does="Works out which address gets which checks.",
        stops="New addresses get no checks, and changed check settings are not used.",
    ),
    ScheduledTask(
        unit="danbyte-rollups",
        commands=("rollup_checks",),
        every=5 * MINUTE,
        title="Summarize check history",
        does="Makes hourly and daily figures from the check results.",
        stops="Availability charts and SLA figures stop. History older than the kept check "
              "results is lost.",
        runs=("rollup-checks",),
    ),
    ScheduledTask(
        unit="danbyte-sla",
        commands=("sla_compute",),
        every=15 * MINUTE,
        title="SLA figures",
        does="Calculates the figures of every SLA and closes finished periods.",
        stops="SLA figures stay as they are, and finished periods are not closed.",
        runs=("sla-compute",),
    ),
    ScheduledTask(
        unit="danbyte-sla-burn",
        commands=("sla_burn",),
        every=MINUTE,
        title="SLA burn alerts",
        does="Looks for SLAs that use up their allowed downtime too fast.",
        stops="No alert comes when an SLA uses up its allowed downtime too fast.",
    ),
    ScheduledTask(
        unit="danbyte-dispatch",
        commands=("dispatch_checks",),
        every=MINUTE,
        after="danbyte-materialise",
        # Each check has its own second (monitoring.worker.next_turn). Without
        # these, all that are due in a minute start at second 0.
        between="dispatch_checks --between",
        between_every=10,
        title="Run checks",
        does="Starts every check that is due.",
        stops="Checks stop. Statuses stay as they are, and no new alerts come.",
    ),
    ScheduledTask(
        unit="danbyte-drift-dispatch",
        commands=("drift_dispatch",),
        every=MINUTE,
        title="Configuration drift",
        does="Compares devices with Danbyte through your automation targets.",
        stops="Differences between devices and Danbyte are no longer found.",
        runs=("drift",),
    ),
    ScheduledTask(
        unit="danbyte-drive-outposts",
        commands=("drive_outposts",),
        every=MINUTE,
        title="Outposts over SSH",
        does="Runs the checks of Outposts that Danbyte reaches over SSH.",
        stops="Outposts reached over SSH stop checking. Other Outposts go on.",
        runs=("outposts",),
    ),
    ScheduledTask(
        unit="danbyte-alert-maintenance",
        commands=("alert_maintenance",),
        every=MINUTE,
        title="Alert follow-up",
        does="Sends reminders, escalates alerts, closes finished ones, and mails the next person "
             "on call.",
        stops="Alerts are late: no reminders, no escalation, and nobody after the first person "
              "on call gets a mail.",
    ),
    ScheduledTask(
        unit="danbyte-oncall",
        commands=("oncall_turns",),
        every=MINUTE,
        title="On-call turns",
        does="Writes down who is on call, for the past in the schedule.",
        stops="A changed rotation then also changes the past in the schedule.",
    ),
    ScheduledTask(
        unit="danbyte-pagerduty",
        commands=("pagerduty_sync",),
        every=MINUTE,
        title="PagerDuty",
        does="Reads who acknowledged an alert in PagerDuty, and sends what PagerDuty missed.",
        stops="An alert acknowledged in PagerDuty stays open here. What PagerDuty did not take is "
              "not sent again.",
    ),
    ScheduledTask(
        unit="danbyte-external-sync",
        commands=("external_sync",),
        every=MINUTE,
        title="External syncs",
        does="Starts the DHCP, DNS, virtualization, ServiceNow and Catalyst syncs that are due.",
        stops="Changes in these systems no longer reach Danbyte by themselves.",
    ),
    ScheduledTask(
        unit="danbyte-zabbix-sync",
        commands=("zabbix_sync",),
        every=MINUTE,
        title="Zabbix sync",
        does="Starts the Zabbix syncs that are due.",
        stops="Hosts and statuses from Zabbix stay as they are.",
    ),
    ScheduledTask(
        unit="danbyte-extmon-sync",
        commands=("extmon_sync",),
        every=MINUTE,
        title="PRTG sync",
        does="Reads statuses from PRTG when they are due.",
        stops="Statuses from PRTG stay as they are.",
    ),
    ScheduledTask(
        unit="danbyte-oxidized-sync",
        commands=("oxidized_sync",),
        every=MINUTE,
        title="Oxidized sync",
        does="Starts the Oxidized syncs that are due.",
        stops="New backups and nodes in Oxidized are no longer seen by themselves.",
    ),
    ScheduledTask(
        unit="danbyte-discover",
        commands=("discover_subnets",),
        every=5 * MINUTE,
        title="Discover addresses",
        does="Scans the prefixes that have discovery on.",
        stops="New addresses are no longer found. Outposts go on scanning theirs.",
    ),
    ScheduledTask(
        unit="danbyte-snmp-poll",
        commands=("dispatch_snmp_polls",),
        every=5 * MINUTE,
        title="SNMP polls",
        does="Starts the SNMP polls that are due.",
        stops="Interfaces, MAC addresses and neighbors from SNMP stay as they are.",
    ),
    ScheduledTask(
        unit="danbyte-utilization",
        commands=("check_utilization",),
        every=15 * MINUTE,
        title="Utilization alerts",
        does="Checks how full prefixes and switches are.",
        stops="No alert comes when a prefix or a switch gets full.",
    ),
    ScheduledTask(
        unit="danbyte-hardware",
        commands=("poll_hardware",),
        every=30 * MINUTE,
        title="Hardware health",
        does="Reads the state of disks, fans and power supplies.",
        stops="A failed disk, fan or power supply is no longer noticed.",
    ),
    ScheduledTask(
        unit="danbyte-auto-upgrade",
        commands=("auto_upgrade",),
        every=20 * MINUTE,
        in_container=False,
        # The upgrade it starts stops the scheduler; it writes the app tree.
        own_timer=True,
        title="Automatic updates",
        does="Installs a new release when automatic updates are on.",
        fixed="Automatic updates have their own setting in Settings → Updates.",
    ),
    ScheduledTask(
        unit="danbyte-acme-renew",
        commands=("acme_renew",),
        at=("00:00", "04:00", "08:00", "12:00", "16:00", "20:00"),
        # Writes certificates in the app tree: the code-writing sandbox.
        own_timer=True,
        title="Renew certificates",
        does="Renews certificates from ACME before they expire.",
        fixed="Always on: a certificate that expires can lock everyone out.",
    ),
    ScheduledTask(
        unit="danbyte-update-check",
        commands=("update_check",),
        at=("00:50", "06:50", "12:50", "18:50"),
        title="Look for new releases",
        does="Reads the list of Danbyte releases.",
        stops="Danbyte no longer tells you about new releases.",
    ),
    ScheduledTask(
        unit="danbyte-prune",
        commands=(
            "prune_check_results", "prune_changelog", "prune_stored_configs", "prune_problems",
            "housekeeping",
        ),
        at=("04:17",),
        # housekeeping writes the app tree: its own sandbox paths.
        own_timer=True,
        title="Delete old data",
        does="Deletes old check results, change log entries and files.",
        fixed="Always on: the disk fills up without it. How long data is kept is in Settings.",
        runs=("prune-results", "prune-changelog", "prune-stored-configs", "prune-problems",
              "housekeeping"),
    ),
    ScheduledTask(
        unit="danbyte-backups",
        commands=("run_backups",),
        every=5 * MINUTE,
        # Kept apart, as the backup path has always been.
        own_timer=True,
        title="Start backups",
        does="Starts the backup schedules that are due.",
        fixed="Each backup schedule has its own switch in Settings → Backups.",
    ),
    ScheduledTask(
        unit="danbyte-scripts",
        commands=("run_scripts", "sweep_deploy_pipelines"),
        every=MINUTE,
        title="Scheduled scripts",
        does="Starts the scripts that are due and ends deployment steps that wait too long.",
        stops="Scheduled scripts no longer start. A deployment step without an answer waits "
              "forever.",
    ),
    ScheduledTask(
        unit="danbyte-deploy-results",
        commands=("deploy_results",),
        every=MINUTE,
        title="Results from AWX",
        does="Asks AWX how the jobs of deploy runs ended.",
        stops="Deploy runs in AWX stay as they are. A pipeline that waits for one fails at its "
              "timeout.",
    ),
    ScheduledTask(
        unit="danbyte-background-runs",
        commands=("background_runs",),
        every=MINUTE,
        title="Continue interrupted work",
        does="Continues imports, exports and queued jobs that were interrupted.",
        fixed="Always on: an interrupted import or job would never finish.",
    ),
    ScheduledTask(
        unit="danbyte-search-reindex",
        commands=("rebuild_search_index", "list_summaries"),
        at=("03:40",),
        title="Rebuild search and lists",
        does="Corrects the search index, the MAC address list and port usage.",
        stops="Search, the MAC address list and port usage can slowly become wrong.",
        runs=("search-reindex", "list-summaries"),
    ),
    ScheduledTask(
        unit="danbyte-cleanup",
        commands=("cleanup_stale_ips", "reconcile_flow_requirements"),
        at=("04:42",),
        title="Delete old discovered addresses",
        does="Deletes discovered addresses that are gone, where cleanup is on, and corrects "
             "application flows.",
        stops="Discovered addresses that are gone stay in the list, and application flows can "
              "become wrong.",
        runs=("cleanup-ips", "flow-requirements"),
    ),
    ScheduledTask(
        unit="danbyte-compliance-connections",
        commands=("compliance_connections",),
        at=("02:45",),
        title="Connection rules",
        does="Checks uplinks, power and single points of failure.",
        stops="Compliance results for uplinks and power stay as they are.",
    ),
    ScheduledTask(
        unit="danbyte-compliance-config",
        commands=("compliance_config",),
        at=("02:20",),
        title="Configuration rules",
        does="Looks for devices the configuration rules haven't read yet.",
        stops="A device that comes under a rule later isn't checked until its next backup.",
    ),
    ScheduledTask(
        unit="danbyte-automatic-tags",
        commands=("automatic_tags",),
        at=("03:10",),
        title="Automatic tags",
        does="Looks at all hosts again for the rules that set tags.",
        stops="Tags still follow what is read on a host, but not a read that got too old.",
    ),
    ScheduledTask(
        unit="danbyte-document-linkcheck",
        commands=("document_linkcheck",),
        at=("05:15",),
        title="Check document links",
        does="Opens every linked document to see if it still exists.",
        stops="Broken document links are no longer marked.",
    ),
    ScheduledTask(
        unit="danbyte-eol-refresh",
        commands=("eol_refresh",),
        at=("05:35",),
        title="End-of-life data",
        does="Downloads end-of-life dates, when that is on.",
        stops="End-of-life dates stay as they are.",
    ),
    ScheduledTask(
        unit="danbyte-vuln-refresh",
        commands=("vuln_refresh", "vuln_maintenance"),
        at=("05:50",),
        title="Vulnerability data",
        does="Downloads vulnerabilities, when that is on, and ends expired exceptions.",
        stops="New vulnerabilities are no longer found, and exceptions do not expire.",
        runs=("vuln-refresh", "vuln-maintenance"),
    ),
    ScheduledTask(
        unit="danbyte-vuln-record-ids",
        commands=("vuln_record_ids",),
        every=5 * MINUTE,
        title="Vulnerability records by CVE",
        does="Files what Debian, Ubuntu and Alpine say about a CVE under that CVE.",
        stops="Records from before 0.22 stay beside their CVE, without KEV and EPSS.",
    ),
    ScheduledTask(
        unit="danbyte-inventory",
        commands=("inventory_dispatch",),
        every=15 * MINUTE,
        title="Discovery profiles",
        does="Starts the profiles that are due: open ports and installed software.",
        stops="Services and packages stay as they are, so vulnerabilities can be missed.",
    ),
    ScheduledTask(
        unit="danbyte-certificate-expiry",
        commands=("certificate_expiry",),
        at=("06:30",),
        title="Certificate expiry alerts",
        does="Looks for certificates that expire soon and renews Danbyte's own.",
        stops="No alert comes before a certificate expires, and Danbyte's own is not renewed.",
    ),
    ScheduledTask(
        unit="danbyte-digest",
        commands=("send_digest",),
        at=("07:00",),
        title="Summary email",
        does="Sends the summary email.",
        stops="The summary email is not sent.",
        by_hand=False,
    ),
    ScheduledTask(
        unit="danbyte-task-reminders",
        commands=("send_task_reminders",),
        at=("06:45",),
        title="Task reminders",
        does="Emails users about their tasks, late deliveries and planned changes.",
        stops="Nobody is reminded of tasks, late deliveries and planned changes.",
        by_hand=False,
        runs=("task_reminders",),
    ),
)


def container_schedule() -> tuple[ScheduledTask, ...]:
    return tuple(t for t in SCHEDULE if t.in_container)


def scheduler_tasks(bare_metal: bool) -> tuple[ScheduledTask, ...]:
    """What ``run_scheduler`` runs: in a container every task a container
    runs; on bare metal all but the ones with a timer of their own."""
    if bare_metal:
        return tuple(t for t in SCHEDULE if not t.own_timer)
    return container_schedule()


def timer_tasks() -> tuple[ScheduledTask, ...]:
    """The tasks bare metal still runs as systemd timers."""
    return tuple(t for t in SCHEDULE if t.own_timer)


def find(name: str) -> ScheduledTask | None:
    """A task by its short name (``dispatch``) or unit (``danbyte-dispatch``)."""
    for task in SCHEDULE:
        if name in (task.name, task.unit):
            return task
    return None
