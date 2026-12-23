"""An accepted SSH host key counts for the address it was accepted for.

Before, it counted for the machine, whatever its address became. Those accepted
until now are bound to the address each machine has at this moment, on the ports
its logins use, so nobody is asked again for nothing.

SSH checks that sign in took any key at all. From here they take an accepted one
only, so the keys they were seen signing in to are kept for the checks alone: a
stored login of the machine is not sent on the strength of those."""
import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


SSH = ("ssh_key", "ssh_password")


def _bare(ip):
    return str(ip.ip_address).split("/")[0] if ip is not None and ip.ip_address else ""


def _signs_in(template):
    try:
        secret = template.secret_params or {}
    except Exception:  # noqa: BLE001 - unreadable with this install's key: as if it does
        return True
    return isinstance(secret, dict) and bool(secret.get("password") or secret.get("private_key"))


def bind_accepted_keys(apps, schema_editor):
    get = lambda name: apps.get_model("monitoring", name)  # noqa: E731
    Key, Acceptance = get("SSHHostKey"), get("HostKeyAcceptance")

    shared, own = {}, {}
    for tenant, port in get("SharedCredential").objects.filter(kind__in=SSH).values_list(
            "tenant_id", "port"):
        shared.setdefault(tenant, set()).add(port or 22)
    for device, vm, port in get("DeviceCredential").objects.filter(kind__in=SSH).values_list(
            "device_id", "virtual_machine_id", "port"):
        own.setdefault(device or vm, set()).add(port or 22)

    rows = []
    for key in Key.objects.filter(uploaded=True).select_related(
            "device__primary_ip", "device__oob_ip", "virtual_machine__primary_ip").iterator():
        host = key.device or key.virtual_machine
        address = _bare(host.primary_ip) or _bare(getattr(host, "oob_ip", None))
        if address:
            rows += [Acceptance(key_id=key.pk, address=address, port=port) for port in sorted(
                {22} | shared.get(key.tenant_id, set()) | own.get(host.pk, set()))]
    Acceptance.objects.bulk_create(rows, batch_size=1000)

    rows = []
    templates = {t.pk: t for t in get("CheckTemplate").objects.filter(kind="ssh").defer(
        "secret_params")}
    signing = {pk for pk, t in templates.items() if _signs_in(t)}
    for state in get("CheckState").objects.filter(template_id__in=signing).select_related(
            "target_ip", "assignment").iterator():
        ip = state.target_ip
        params = {**(templates[state.template_id].params or {}),
                  **(((state.assignment.overrides if state.assignment else None) or {}).get(
                      "params") or {})}
        try:
            port = int(params.get("port") or 22)
        except (TypeError, ValueError):
            continue
        if not ip.assigned_device_id or not _bare(ip):
            continue  # only a device's keys were noted
        # The accepted ones, else the one it saw last.
        keys = Key.objects.filter(tenant_id=ip.tenant_id, device_id=ip.assigned_device_id)
        accepted = list(keys.filter(uploaded=True))
        seen = accepted or list(keys.filter(observed=True).order_by("-last_seen")[:1])
        rows += [Acceptance(key_id=k.pk, address=_bare(ip), port=port, checks_only=True)
                 for k in seen]
    Acceptance.objects.bulk_create(rows, batch_size=1000, ignore_conflicts=True)


class Migration(migrations.Migration):

    dependencies = [
        ('monitoring', '0130_personal_logins'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='HostKeyAcceptance',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('address', models.GenericIPAddressField()),
                ('port', models.PositiveIntegerField(default=22)),
                ('checks_only', models.BooleanField(default=False)),
                ('accepted_at', models.DateTimeField(auto_now_add=True)),
                ('accepted_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('key', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='acceptances', to='monitoring.sshhostkey')),
            ],
            options={
                'constraints': [models.UniqueConstraint(fields=('key', 'address', 'port'), name='uniq_host_key_acceptance')],
            },
        ),
        migrations.RunPython(bind_accepted_keys, migrations.RunPython.noop),
    ]
