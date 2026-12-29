"""No endpoint names a person the reader may not see (auth_api.people_scope).

Ada works at site A. Zubo works at site B, and left traces everywhere at
site A before the names were cut to people who share a site: every row Danbyte
can hold is made here with Zubo as each person it links and as each name it
keeps as text. Then every URL under /api/ that can be read is read as Ada, and
none may answer with his username, name, address, picture or id.

A new model or endpoint is covered without touching this file.
"""
from __future__ import annotations

import datetime
import json
import re
import uuid

from django.apps import apps
from django.contrib.auth import get_user_model
from django.db import models, transaction
from django.test import override_settings
from django.urls import URLPattern, URLResolver, get_resolver
from django.utils import timezone
from rest_framework.test import APIClient, APITestCase

from api.models import Site
from auth_api.models import ObjectPermission, UserProfile
from core.models import Organization, Tenant, TenantSettings

User = get_user_model()
ZUBO_ID = 918273645
MARKS = re.compile(r"zubo|hiddenson|918273645|zz-avatar|5aab0000", re.I)

#: Text columns that keep a person's name.
NAMES = re.compile(r"^(user_name|author_name|actor_name|owner_name|\w+_by_name)$")
#: JSON columns that keep who did it under ``by``.
NAMED_JSON = frozenset({
    ("prtg.prtgchange", "detail"), ("prtg.prtgdevicelink", "last_apply"),
    ("monitoring.alert", "detail"), ("monitoring.rootcauseincident", "detail"),
})
#: Models that are the account itself or its own things: read by nobody else.
OWN = frozenset({
    "auth.user", "auth_api.userprofile", "auth_api.apitoken", "auth_api.userpreference",
    "admin.logentry", "core.bookmark", "core.bookmarkfolder", "core.savedfilterdefault",
    "core.notification", "sessions.session",
})

#: Who is on call reads with name and phone for everybody who may view the
#: team: that is what the right is for (docs/architecture/on-call.md). Exports,
#: search and the change log still hide him.
SHOWN = re.compile(r"^/api/oncall/(?!people/)")


class Factory:
    """One row of any model, at site A, by Zubo."""

    def __init__(self, tenant, site, person):
        self.tenant, self.site, self.person = tenant, site, person
        self.n = 100
        self.failed: dict[str, str] = {}
        self.made: dict = {}
        self.zubo_contact = uuid.UUID("5aab0000-0000-4000-8000-00000000dead")

    def value(self, f):
        name = f.name
        if name == "visibility":
            return next(v for v in ("global", "tenant", "shared", f.default)
                        if v in dict(f.flatchoices))
        if f.flatchoices:
            return f.flatchoices[0][0]
        if "cidr" in name or name == "prefix":
            return "10.77.0.0/16"
        if "address" in name and isinstance(f, models.GenericIPAddressField):
            return "10.77.0.5"
        if "start" in name and not isinstance(f, models.DateField):
            return "10.77.0.10"
        if "color" in name:
            return "#2563eb"
        if isinstance(f, models.SlugField) or name in ("slug", "key"):
            return f"demo-{self.n}"
        if isinstance(f, models.DateTimeField):
            return timezone.now() + datetime.timedelta(minutes=self.n % 50)
        if isinstance(f, models.DateField):
            return datetime.date(2027, 1, 1)
        if isinstance(f, models.CharField | models.TextField):
            return f"Demo {self.n}"[: f.max_length or 60]
        if isinstance(f, models.DecimalField | models.FloatField):
            return 1
        if isinstance(f, models.IntegerField):
            return self.n % 200 + 1
        if isinstance(f, models.JSONField):
            return {}
        return None

    def get(self, model, depth=0):
        if model is Tenant:
            return self.tenant
        if model is Site:
            return self.site
        if model is User:
            return self.person
        label = model._meta.label_lower
        if label not in self.made:
            self.made[label] = (model._default_manager.order_by("pk").first() if depth > 6
                                else self.make(model, depth))
        return self.made[label]

    def make(self, model, depth=0):
        self.n += 1
        kw = {}
        for f in model._meta.concrete_fields:
            if isinstance(f, models.ForeignKey):
                if f.related_model is User:
                    kw[f.name] = self.person
                elif f.related_model in (Tenant, Site):
                    kw[f.name] = self.get(f.related_model)
                elif (not f.null and not f.primary_key) or (
                        f.related_model._meta.label_lower == "api.contact"):
                    kw[f.name] = self.get(f.related_model, depth + 1)
                continue
            if NAMES.match(f.name):
                kw[f.name] = "zubo"
                continue
            if f.name in ("custom_fields", "cf_values"):
                kw[f.name] = {"buddy": str(ZUBO_ID), "spoc": str(self.zubo_contact)}
                continue
            # About the site itself, so whoever works there reads the row.
            if f.name in ("object_type", "object_id", "object_site_id"):
                kw[f.name] = "api.site" if f.name == "object_type" else str(self.site.pk)
                continue
            if f.name == "visibility":
                kw[f.name] = self.value(f)
                continue
            if (model._meta.label_lower, f.name) in NAMED_JSON:
                kw[f.name] = {"by": "zubo", "log": [{"by": "Zubo Hiddenson"}]}
                continue
            if f.name == "locate_by":
                kw[f.name] = "zubo"
            if isinstance(f, models.DateField) and f.name in ("planned_for", "due_date"):
                kw[f.name] = timezone.now().date()
                continue
            if (f.primary_key or f.null or getattr(f, "auto_now", False)
                    or getattr(f, "auto_now_add", False)):
                continue
            if f.has_default() or (f.blank and isinstance(f, models.CharField | models.TextField)):
                continue
            kw[f.name] = self.value(f)
        if model._meta.label_lower == "api.portreservation":
            kw["interface"] = self.get(apps.get_model("api.Interface"))
        if model._meta.label_lower == "api.applicationflowrequirement":
            kw.update(source_kind="self", destination_kind="any")
        if model._meta.label_lower == "monitoring.slaagreement":
            kw["provided_for"] = "contact"
        if model._meta.label_lower == "monitoring.sshhostkey":
            kw.update(device=self.get(apps.get_model("api.Device")), public_key="AAAA",
                      key_type="ssh-ed25519")
        if model._meta.label_lower in ("prtg.prtgsensoroverride", "monitoring.loginpick"):
            kw["device"] = self.get(apps.get_model("api.Device"))
        if model._meta.app_label == "compliance":
            kw = {k: "device" if k == "object_type" and v == "api.site" else v
                  for k, v in kw.items()}
        if model._meta.label_lower == "api.contactassignment":
            # The contacts of a site are known to the people there: not of one.
            kw.update(object_type="api.device",
                      object_id=str(self.get(apps.get_model("api.Device")).pk))
        if model._meta.label_lower == "api.contact":
            kw.update(id=self.zubo_contact, name="Zubo Hiddenson", email="zubo@example.com")
        if model._meta.label_lower == "monitoring.alert":
            kw["target_ip"] = self.get(apps.get_model("api.IPAddress"))
        if model._meta.label_lower == "monitoring.checkassignment":
            kw["prefix"] = self.get(apps.get_model("api.Prefix"))
        if model._meta.label_lower in ("profiles.deviceprofileassignment",
                                       "compliance.tagruleexception"):
            kw["device"] = self.get(apps.get_model("api.Device"))
        try:
            with transaction.atomic():
                row = model._default_manager.create(**kw)
        except Exception as exc:  # noqa: BLE001 - said by the coverage test
            self.failed[model._meta.label_lower] = f"{type(exc).__name__}: {exc}"[:160]
            return None
        for f in model._meta.many_to_many:
            if f.related_model is User:
                getattr(row, f.name).add(self.person)
        return row


def user_links(model) -> bool:
    return any(getattr(f, "related_model", None) is User and not f.auto_created
               for f in model._meta.get_fields()) \
        or any(NAMES.match(f.name) for f in model._meta.concrete_fields)


def api_routes():
    """``(path template, view class or None, route kwargs, action)`` of every
    URL under /api/."""
    out = []

    def walk(patterns, prefix):
        for p in patterns:
            route = prefix + str(p.pattern)
            if isinstance(p, URLResolver):
                walk(p.url_patterns, route)
            elif isinstance(p, URLPattern):
                out.append((route, p.callback))

    walk(get_resolver().url_patterns, "")
    return [(r, cb) for r, cb in out if r.lstrip("^").startswith("api/")]


@override_settings(API_STRICT_QUERY_PARAMS=False, DISCOVERY_ENABLED=True)
class SweepTests(APITestCase):
    """See the module docstring."""

    maxDiff = None

    @classmethod
    def setUpTestData(cls):
        org = Organization.objects.create(name="O", slug="o")
        cls.tenant = Tenant.objects.create(org=org, name="T", slug="t")
        cls.a = Site.objects.create(tenant=cls.tenant, name="Site A")
        cls.b = Site.objects.create(tenant=cls.tenant, name="Site B")
        cls.ada = cls.person("ada", "Ada", "Aarup", cls.a)
        cls.zubo = cls.person("zubo", "Zubo", "Hiddenson", cls.b, pk=ZUBO_ID)
        cls.zubo.profile.avatar = "avatars/zz-avatar.webp"
        cls.zubo.profile.save()
        cls.make_everything()
        TenantSettings.objects.update_or_create(
            tenant=cls.tenant,
            defaults={"override_separation": True, "people_visibility": "site"})

    @classmethod
    def person(cls, username, first, last, site, pk=None):
        u = User.objects.create_user(
            username, password="x", email=f"{username}@example.com", first_name=first,
            last_name=last, **({"id": pk} if pk else {}))
        UserProfile.objects.create(user=u, role="custom").tenants.add(cls.tenant)
        from auth_api.object_types import ACCESS_TYPES, ACTIONS, registry_payload

        # All there is to grant but the accounts themselves, at one site.
        p = ObjectPermission.objects.create(
            name=f"{username} at {site.name}", actions=list(ACTIONS),
            object_types=[t["slug"] for t in registry_payload() if t["slug"] not in ACCESS_TYPES])
        p.tenants.add(cls.tenant)
        p.sites.add(site)
        p.users.add(u)
        return u

    @classmethod
    def make_everything(cls):
        cls.factory = Factory(cls.tenant, cls.a, cls.zubo)
        cls.rows: dict = {}
        from customization.models import CustomField

        for key, model in (("buddy", "user"), ("spoc", "contact")):
            CustomField.objects.create(
                tenant=cls.tenant, key=key, label=key, type="object", related_model=model,
                applies_to=[m._meta.model_name for m in apps.get_models()])
        for model in apps.get_models():
            label = model._meta.label_lower
            if label in OWN or not model._meta.managed or model in (Tenant, Site, User) \
                    or model._meta.app_label in ("contenttypes", "auth", "auth_api", "axes",
                                                 "otp_totp", "otp_static", "django_rq"):
                continue
            row = cls.factory.get(model)
            if row is not None:
                cls.rows[label] = row

    def test_every_model_that_links_a_person_was_made(self):
        missing = {
            m._meta.label_lower: self.factory.failed.get(m._meta.label_lower, "?")
            for m in apps.get_models()
            if user_links(m) and m._meta.label_lower not in OWN and m._meta.managed
            and m._meta.app_label not in ("auth", "auth_api", "admin")
            and m._meta.label_lower not in self.rows
        }
        self.assertEqual(missing, {})

    def test_the_sweep_would_catch_him(self):
        """With names shown to the whole tenant the same reads do find Zubo:
        the sweep looks where people are."""
        TenantSettings.objects.update(people_visibility="tenant")
        hits = self.sweep()
        self.assertGreater(len(hits), 80)

    def test_nothing_names_him(self):
        found = {k: v for k, v in self.sweep().items() if not SHOWN.match(k)}
        self.assertEqual(found, {}, "\n" + "\n".join(f"{k}: {v}" for k, v in found.items()))

    def extra(self) -> list[str]:
        """Reads that say nothing without a question."""
        from auth_api.object_types import registry_payload

        day = timezone.now().date()
        rows = [f"/api/planning/calendar/?start={day}&end={day + datetime.timedelta(days=20)}",
                f"/api/deliveries/recipients/?site={self.a.pk}",
                "/api/search/?q=zubo", "/api/people/?search=zubo",
                "/api/contacts/?search=zubo", "/api/contacts/?ordering=name",
                f"/api/journal/?object_type=api.site&object_id={self.a.pk}",
                f"/api/changelog/?object_type=api.site&object_id={self.a.pk}",
                f"/api/contact-assignments/?object_type=api.site&object_id={self.a.pk}"]
        rows += [f"/api/io/{slug}/export/?fmt=csv" for slug in (
            t["slug"] for t in registry_payload())]
        entries = self.rows["audit.changelogentry"].__class__.objects.all()
        return rows + [f"/api/changelog/{pk}/" for pk in entries.values_list("pk", flat=True)[:400]]

    def sweep(self) -> dict[str, str]:
        from integrations.models import IntegrationSettings

        on = {f.name: True for f in IntegrationSettings._meta.fields
              if isinstance(f, models.BooleanField) and f.name.endswith("_enabled")}
        IntegrationSettings.objects.update_or_create(tenant=self.tenant, defaults=on)
        client = APIClient(raise_request_exception=False)
        client.force_login(self.ada)
        s = client.session
        s["current_tenant_id"] = str(self.tenant.pk)
        s.save()
        found = {}
        for route, callback in [*api_routes(), *((p, None) for p in self.extra())]:
            for path in self.paths(route, callback) if callback else [route]:
                sid = transaction.savepoint()
                try:
                    r = client.get(path)
                    body = (b"".join(r.streaming_content) if r.streaming else r.content)
                except Exception:  # noqa: BLE001 - half-made rows; not what is tested
                    continue
                finally:
                    transaction.savepoint_rollback(sid)
                if not str(r.get("Content-Type", "")).startswith(
                        ("application/json", "text/", "image/svg")):
                    continue
                text = body.decode("utf-8", "replace")
                # What was asked for, said back.
                m = MARKS.search(text.replace('"q":"zubo"', ""))
                if m:
                    found[path] = text[max(0, m.start() - 90): m.end() + 30]
        return found

    def paths(self, route, callback):
        route = route.replace("^", "").replace("$", "").replace("\\", "")
        if re.search(r"format|logout|schema|docs", route):
            return []
        cls = getattr(callback, "cls", None)
        queryset = getattr(cls, "queryset", None)
        model = getattr(queryset, "model", None)
        row = self.rows.get(model._meta.label_lower) if model is not None else None
        path = re.sub(r"\(\?P<(\w+)>[^)]*\)\+?|<(?:\w+:)?(\w+)>",
                      lambda m: self.fill(m.group(1) or m.group(2), row), route)
        if "\0" in path:
            return []
        out = ["/" + path]
        if row is not None and row.pk and "(" not in path:
            label = model._meta.label_lower
            out += [f"/{path}?object_type={label}&object_id={row.pk}"] if "journal" in path else []
        return [p for p in out if "(" not in p and "[" not in p]

    def fill(self, name, row):
        if name in ("pk", "id") and row is not None:
            return str(row.pk)
        for label, r in self.rows.items():
            if label.split(".")[1] == name.removesuffix("_id").replace("_", ""):
                return str(r.pk)
        return str(row.pk) if row is not None and name.endswith(("pk", "id")) else "\0"

    def test_change_log_and_journal_of_everything(self):
        client = APIClient()
        client.force_login(self.ada)
        s = client.session
        s["current_tenant_id"] = str(self.tenant.pk)
        s.save()
        for url in ("/api/changelog/?page_size=500", "/api/journal/?page_size=500",
                    "/api/changelog/users/", "/api/changelog/?user=zubo",
                    "/api/changelog/?user=Another user"):
            r = client.get(url)
            self.assertIsNone(MARKS.search(r.content.decode()), url)
        self.assertEqual(json.loads(client.get("/api/changelog/?user=zubo").content)["count"], 0)
