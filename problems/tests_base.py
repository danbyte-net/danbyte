"""What the tests of problems start from."""
from __future__ import annotations

import datetime as dt

from django.core import mail
from django.utils import timezone

from api.models import (
    Application,
    Device,
    DeviceRole,
    DeviceType,
    IPAddress,
    Manufacturer,
    Prefix,
    Site,
)
from api.test_utils import status_for
from core.models import DeploymentSettings
from oncall import steps
from oncall.tests_api import Base as OnCallBase

from .models import Problem, ProblemRule, ProblemRulePick

P = "/api/problems/"
RULES = f"{P}rules/"
MIN = dt.timedelta(minutes=1)


class Base(OnCallBase):
    """Servers in the south are the Network team's: Anna on call, Bo after her,
    Boss the fallback. Uma may view devices there and is on no team."""

    def setUp(self):
        super().setUp()
        dep = DeploymentSettings.load()
        dep.email_enabled, dep.public_base_url = True, "https://d.example"
        dep.save()
        self.now = timezone.now()
        self.south = Site.objects.create(tenant=self.tenant, name="South")
        self.north = Site.objects.create(tenant=self.tenant, name="North")
        self.maker = Manufacturer.objects.create(tenant=self.tenant, name="Dell", slug="dell")
        self.model = DeviceType.objects.create(
            tenant=self.tenant, manufacturer=self.maker, model="R650")
        self.server = DeviceRole.objects.create(tenant=self.tenant, name="Server", slug="server")
        self.net = self.team(members=[self.anna, self.bo], handover_mail=False)
        self.shift(self.net, self.anna, start=-1, end=60)
        self.dev = self.device("srv1")
        self.rule = self.a_rule("Servers", object_types=["device"])
        self.uma = self.user("uma")

    def device(self, name, site=None, **kw):
        kw.setdefault("tenant", self.tenant)
        if kw["tenant"] == self.tenant:
            kw = {"site": site or self.south, "role": self.server, "device_type": self.model, **kw}
        return Device.objects.create(name=name, **kw)

    def ip(self, address, **kw):
        prefix, _made = Prefix.objects.get_or_create(
            tenant=self.tenant, cidr="10.0.0.0/8",
            defaults={"status": status_for(self.tenant, "container")})
        return IPAddress.objects.create(
            tenant=self.tenant, ip_address=address, prefix=prefix, **kw)

    def app(self, name):
        return Application.objects.create(
            tenant=self.tenant, name=name, slug=name.lower())

    def user(self, name, types=("device", "application"), sites=(), actions=("view",)):
        u = self.person(name, (list(types), list(actions), list(sites)))
        u.email = f"{name}@example.com"
        u.save()
        return u

    def a_rule(self, name, *, picks=(), excluded=(), team=None, **kw) -> ProblemRule:
        kw.setdefault("hours", {})
        kw.setdefault("position", ProblemRule.objects.count())
        lists = {k: kw.pop(k) for k in (
            "sites", "roles", "device_types", "manufacturers", "tags", "visible_groups") if k in kw}
        rule = ProblemRule.objects.create(
            tenant=self.tenant, name=name, team=team or self.net,
            limits=[k for k in lists if k != "visible_groups"], **kw)
        for k, v in lists.items():
            getattr(rule, k).set(v)
        for objects, exclude in ((picks, False), (excluded, True)):
            for o in objects:
                ProblemRulePick.objects.create(rule=rule, object_type=o._meta.model_name,
                                               object_id=o.pk, exclude=exclude)
        return rule

    def about(self, obj, want=200):
        return self.get(f"{P}for/?object_type={obj._meta.model_name}&object_id={obj.pk}", want)

    def do(self, url, want=201, **data):
        """A POST, and the jobs it leaves behind."""
        with self.captureOnCommitCallbacks(execute=True):
            return self.post(url, want, **data)

    def report(self, user, obj=None, want=201, **kw):
        self.login(user)
        obj = obj or self.dev
        kw.setdefault("text", "It is broken")
        return self.do(f"{P}reports/", want, object_type=obj._meta.model_name,
                       object_id=str(obj.pk), **kw)

    def later(self, minutes):
        return steps.run(self.tenant.pk, timezone.now() + minutes * MIN)

    def to(self):
        """Who got the mails so far, in order; and forget them."""
        out = [m.to[0].split("@")[0] for m in mail.outbox]
        mail.outbox.clear()
        return out

    def the_problem(self) -> Problem:
        return Problem.objects.get()
