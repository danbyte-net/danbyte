"""``/api/model-packs/``: 3D model packs installed in the app
(api.model_pack_install, docs/dcim/model-packs.md#api).

Reading takes view on device types; adding, installing and forgetting a
pack take what installing one takes (api.model_pack_install.may_install).
Every row is the active tenant's own. A bundle is a row of ``kind`` bundle;
the packs installed from it are rows of their own, naming it in ``bundle``.
"""
from __future__ import annotations

from rest_framework import permissions, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response

from . import model_pack_install as mpi
from .models import ModelPack
from .pagination import StandardResultsSetPagination


def _user(u) -> str | None:
    return u.get_username() if u is not None else None


class ModelPackSerializer(serializers.ModelSerializer):
    """A pack in the list: what it is, where it came from, where it stands."""

    progress = serializers.SerializerMethodField()
    created_by = serializers.SerializerMethodField()
    installed_by = serializers.SerializerMethodField()
    types = serializers.SerializerMethodField()
    installable = serializers.SerializerMethodField()
    check_errors = serializers.SerializerMethodField()
    check_warnings = serializers.SerializerMethodField()
    bundle = serializers.SerializerMethodField()

    class Meta:
        model = ModelPack
        fields = [
            "id", "kind", "slug", "name", "version", "license", "author", "source",
            "source_url", "filename", "sha256", "size", "status", "progress", "error",
            "replace_photos", "overwrite", "auto_install", "requires", "bundle",
            "types", "installable", "check_errors", "check_warnings",
            "created_at", "created_by", "installed_at", "installed_by",
        ]
        read_only_fields = fields

    def get_progress(self, obj):
        return mpi.live_progress(obj)

    def get_created_by(self, obj):
        return _user(obj.created_by)

    def get_installed_by(self, obj):
        return _user(obj.installed_by) if obj.installed_at else None

    def get_types(self, obj):
        if obj.kind == "bundle" and not obj.installed_at:
            return sum(int((r.get("import") or {}).get("created") or 0)
                       + int((r.get("import") or {}).get("matched") or 0)
                       for r in mpi._sections(obj))
        r = obj.result if obj.installed_at else (obj.report or {}).get("import") or {}
        return int(r.get("created") or 0) + int(r.get("matched") or 0)

    def get_installable(self, obj):
        return mpi.installable(obj)

    def _count(self, obj, key):
        if obj.kind == "bundle":
            own = sum(1 for p in (obj.report or {}).get("problems") or []
                      if isinstance(p, dict) and p.get("level") == key[:-1])
            return own + sum(int((r.get("check") or {}).get(key) or 0)
                             for r in mpi._sections(obj))
        return int(((obj.report or {}).get("check") or {}).get(key) or 0)

    def get_check_errors(self, obj):
        return self._count(obj, "errors")

    def get_check_warnings(self, obj):
        return self._count(obj, "warnings")

    def get_bundle(self, obj):
        if not obj.bundle_slug:
            return None
        return {"id": str(obj.bundle_id) if obj.bundle_id else None, "slug": obj.bundle_slug,
                "name": obj.bundle_name, "version": obj.bundle_version}


class ModelPackDetailSerializer(ModelPackSerializer):
    """One pack: the list fields, the check and dry run (``report``), what
    the install changed (``result``), its files and its other copies."""

    history = serializers.SerializerMethodField()
    needs = serializers.SerializerMethodField()

    class Meta(ModelPackSerializer.Meta):
        fields = [*ModelPackSerializer.Meta.fields, "report", "result", "files", "history",
                  "needs"]
        read_only_fields = fields

    def get_needs(self, obj):
        """The packs this one requires, as they stand now."""
        if obj.kind != "pack" or not obj.requires:
            return []
        return mpi.needs(obj.tenant, obj.requires, version=obj.version)

    def get_history(self, obj):
        if not obj.slug:
            return []
        rows = (ModelPack.objects.filter(tenant_id=obj.tenant_id, slug=obj.slug, kind=obj.kind,
                                         status__in=("installed", "replaced"))
                .exclude(pk=obj.pk).select_related("installed_by")
                .order_by("-installed_at")[:20])
        return [{"id": str(p.pk), "version": p.version, "status": p.status,
                 "installed_at": p.installed_at.isoformat() if p.installed_at else None,
                 "installed_by": _user(p.installed_by)} for p in rows]


class ModelPackViewSet(viewsets.GenericViewSet):
    permission_classes = [permissions.IsAuthenticated]
    pagination_class = StandardResultsSetPagination
    serializer_class = ModelPackSerializer
    queryset = ModelPack.objects.all()
    parser_classes = [JSONParser, MultiPartParser, FormParser]

    def _tenant(self):
        from .views import _get_active_tenant

        tenant = _get_active_tenant(self.request)
        if tenant is None:
            raise PermissionDenied("No active tenant selected.")
        return tenant

    def _viewer(self):
        tenant = self._tenant()
        if not mpi.may_view(self.request.user, tenant):
            raise PermissionDenied("You can't view device types.")
        return tenant

    def _installer(self):
        tenant = self._tenant()
        if not mpi.may_install(self.request.user, tenant):
            raise PermissionDenied("Installing model packs takes tenant admin rights with "
                                   "add and change on device and module types.")
        return tenant

    def get_queryset(self):
        tenant = self._viewer()
        return (ModelPack.objects.filter(tenant=tenant)
                .select_related("created_by", "installed_by"))

    def _get(self, pk):
        try:
            obj = self.get_queryset().filter(pk=pk).first()
        except (ValueError, Exception):  # noqa: BLE001 - a malformed id
            obj = None
        if obj is None:
            raise NotFound()
        return obj

    def list(self, request):
        qs = self.get_queryset()
        raw = request.query_params.get("status")
        if raw:
            wanted = [s for s in raw.split(",") if s]
            known = {c for c, _ in ModelPack.STATUS_CHOICES}
            bad = [s for s in wanted if s not in known]
            if bad:
                raise ValidationError({"status": f"Not a status: {', '.join(bad)}."})
            qs = qs.filter(status__in=wanted)
        kind = request.query_params.get("kind")
        if kind:
            if kind not in {c for c, _ in ModelPack.KIND_CHOICES}:
                raise ValidationError({"kind": "pack or bundle."})
            qs = qs.filter(kind=kind)
        page = self.paginate_queryset(qs)
        rows = ModelPackSerializer(page if page is not None else qs, many=True).data
        return self.get_paginated_response(rows) if page is not None else Response(rows)

    def retrieve(self, request, pk=None):
        return Response(ModelPackDetailSerializer(self._get(pk)).data)

    def create(self, request):
        """Add a pack: a multipart ``file`` (.zip) or a JSON ``url``. Its
        check starts at once; poll the row until ``status`` leaves
        ``checking``."""
        tenant = self._installer()
        if not isinstance(request.data, dict):
            raise ValidationError({"url": 'Send a JSON object: {"url": "https://…"}, or a file.'})
        upload = request.FILES.get("file")
        url = request.data.get("url") if upload is None else None
        try:
            if upload is not None:
                pack = mpi.start_upload(tenant, request.user, upload)
            elif isinstance(url, str) and url.strip():
                pack = mpi.start_url(tenant, request.user, url)
            else:
                raise ValidationError({"file": "Upload a .zip or give a url."})
        except mpi.InstallRefused as exc:
            return Response({exc.field: str(exc)}, status=exc.status)
        return Response(ModelPackDetailSerializer(pack).data, status=status.HTTP_202_ACCEPTED)

    @action(detail=True, methods=["post"])
    def install(self, request, pk=None):
        """Install a checked pack or bundle. Body: ``{"replace_photos": bool,
        "overwrite": bool, "packs": [id, …], "with": [id, …]}`` (overwrite:
        Update from pack, api.model_pack_update; packs: a bundle's packs to
        install, default all without check errors; with: missing required
        packs to fetch from the pack catalog first)."""
        self._installer()
        pack = self._get(pk)
        data = request.data if isinstance(request.data, dict) else None
        if data is None:
            raise ValidationError({"replace_photos": 'Send a JSON object: {"replace_photos": false}.'})
        replace = data.get("replace_photos", False)
        if not isinstance(replace, bool):
            raise ValidationError({"replace_photos": "true or false."})
        overwrite = data.get("overwrite", False)
        if not isinstance(overwrite, bool):
            raise ValidationError({"overwrite": "true or false."})
        lists = {}
        for key in ("packs", "with"):
            val = data.get(key)
            if val is not None and (not isinstance(val, list) or len(val) > 100
                                    or not all(isinstance(v, str) for v in val)):
                raise ValidationError({key: "A list of pack ids."})
            lists[key] = val
        try:
            pack = mpi.start_install(pack, request.user, replace_photos=replace,
                                     overwrite=overwrite, packs=lists["packs"],
                                     with_packs=lists["with"])
        except mpi.InstallRefused as exc:
            return Response({exc.field: str(exc)}, status=exc.status)
        return Response(ModelPackDetailSerializer(pack).data, status=status.HTTP_202_ACCEPTED)

    def destroy(self, request, pk=None):
        """Forget a pack: the record and its archive go, the device and
        module types it made or changed stay. Forgetting a bundle leaves the
        packs installed from it (they keep its name)."""
        self._installer()
        pack = self._get(pk)
        if pack.status in mpi.ACTIVE:
            return Response({"detail": "The pack is being checked or installed."},
                            status=status.HTTP_409_CONFLICT)
        mpi.discard(pack)
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=False, methods=["get"])
    def library(self, request):
        """The public device library (api.model_pack_library): its packs and
        bundles with this tenant's installed version and ``status``
        (not_installed, installed, update_available), and its types. Cached
        for an hour; ``?refresh=1`` (installers only) reads it again.
        Airgapped or with no catalog URL: ``{"offline": true, "detail"}``,
        without a network call."""
        from . import model_pack_library as lib

        tenant = self._viewer()
        can_install = mpi.may_install(request.user, tenant)
        offline = lib.offline_detail()
        if offline:
            return Response({"offline": True, "detail": offline, "can_install": can_install})
        refresh = request.query_params.get("refresh") in ("1", "true")
        if refresh and not can_install:
            raise PermissionDenied("Refreshing the device library takes the rights to "
                                   "install packs.")
        try:
            data = lib.load(refresh=refresh)
        except lib.LibraryUnavailable as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_502_BAD_GATEWAY)
        return Response({
            "offline": False,
            "can_install": can_install,
            "generated": data["generated"],
            "fetched_at": data["fetched_at"],
            "packs": lib.annotate(tenant, data["packs"]),
            "devices": data["devices"],
        })

    @action(detail=False, methods=["post"], url_path="library/install")
    def library_install(self, request):
        """Fetch and check a library pack or bundle by ``{"id": "…"}``: its
        zip URL and SHA-256 come from the library, never the request. The
        row then goes on like any pack URL (check, then ``install``). With
        ``"auto": true`` it installs by itself once the check finds nothing
        to review (api.model_pack_install.auto_review); otherwise it waits
        on Settings → Device library like any other."""
        from . import model_pack_library as lib

        tenant = self._installer()
        pid = request.data.get("id") if isinstance(request.data, dict) else None
        if not isinstance(pid, str) or not pid.strip():
            raise ValidationError({"id": "A pack id from the library."})
        auto = request.data.get("auto", False)
        if not isinstance(auto, bool):
            raise ValidationError({"auto": "true or false."})
        offline = lib.offline_detail()
        if offline:
            return Response({"detail": offline}, status=status.HTTP_400_BAD_REQUEST)
        try:
            row = lib.find(pid.strip())
        except lib.LibraryUnavailable as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_502_BAD_GATEWAY)
        if row is None:
            raise ValidationError({"id": "Not a pack in the device library."})
        try:
            pack = mpi.start_url(tenant, request.user, row["url"], sha256=row["sha256"],
                                 auto=auto)
        except mpi.InstallRefused as exc:
            return Response({"detail": str(exc)}, status=exc.status)
        return Response(ModelPackDetailSerializer(pack).data, status=status.HTTP_202_ACCEPTED)

    @action(detail=False, methods=["get"])
    def limits(self, request):
        """What the install dialog needs: the upload cap, where downloads may
        come from, and whether the caller may install."""
        from .devicetype_import import airgap_refusal

        tenant = self._viewer()
        return Response({
            "max_bytes": mpi.max_bytes(),
            "source_url": mpi.source_url(),
            "catalog_url": mpi.catalog_url(),
            "allowed_hosts": mpi.allowed_hosts(),
            "downloads": airgap_refusal() is None,
            "can_install": mpi.may_install(request.user, tenant),
        })
