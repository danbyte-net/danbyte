"""SSH checks keep signing in after the upgrade, at virtual machines and at
addresses of no machine too."""
from django.db import migrations


def _signs_in(template):
    try:
        secret = template.secret_params or {}
    except Exception:  # noqa: BLE001 - unreadable with this install's key: as if it does
        return True
    return isinstance(secret, dict) and bool(secret.get("password") or secret.get("private_key"))


def _port(state, params):
    own = ((state.assignment.overrides if state.assignment else None) or {}).get("params") or {}
    try:
        return int({**(params or {}), **own}.get("port") or 22)
    except (TypeError, ValueError):
        return None


def keep_checks_signing_in(apps, schema_editor):
    """0131 kept the keys of devices for the SSH checks that sign in to them.
    The same for a virtual machine and for an address of no machine: the
    accepted key, else the one noted for the machine, else the one the check
    itself wrote down when it ran last. For the checks alone, as there. What is
    left without one is counted on the upgrade card."""
    get = lambda name: apps.get_model("monitoring", name)  # noqa: E731
    Key, Acceptance = get("SSHHostKey"), get("HostKeyAcceptance")
    templates = {t.pk: t.params for t in get("CheckTemplate").objects.filter(kind="ssh")
                 if _signs_in(t)}
    for state in get("CheckState").objects.filter(template_id__in=templates).select_related(
            "target_ip", "assignment").iterator():
        ip, port = state.target_ip, _port(state, templates[state.template_id])
        address = str(ip.ip_address or "").split("/")[0]
        if not address or port is None:
            continue
        host = {"device_id": ip.assigned_device_id} if ip.assigned_device_id else (
            {"virtual_machine_id": ip.assigned_vm_id} if ip.assigned_vm_id else
            {"ip_address_id": ip.pk})
        keys = Key.objects.filter(tenant_id=ip.tenant_id, **host)
        if Acceptance.objects.filter(key__in=keys, address=address, port=port).exists():
            continue
        trusted = list(keys.filter(uploaded=True)) or list(
            keys.filter(observed=True).order_by("-last_seen")[:1])
        shown = (state.last_detail or {}).get("host_key") if isinstance(
            state.last_detail, dict) else None
        if not trusted and isinstance(shown, dict) and all(
                shown.get(k) for k in ("fingerprint", "key_type", "public_key")):
            trusted = [Key.objects.create(
                tenant_id=ip.tenant_id, fingerprint_sha256=shown["fingerprint"][:64],
                key_type=shown["key_type"][:64], public_key=shown["public_key"], observed=True,
                first_seen=state.last_checked, last_seen=state.last_checked, **host)]
        Acceptance.objects.bulk_create(
            [Acceptance(key_id=k.pk, address=address, port=port, checks_only=True)
             for k in trusted], ignore_conflicts=True)


class Migration(migrations.Migration):

    dependencies = [("monitoring", "0132_host_keys_of_addresses")]

    operations = [migrations.RunPython(keep_checks_signing_in, migrations.RunPython.noop)]
