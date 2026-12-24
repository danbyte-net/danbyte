"""Container builds and CI never pull from Docker Hub.

Docker Hub throttles anonymous pulls, which failed release builds on shared
runners. Base images come from ECR Public's copy of the official images, and
BuildKit itself from mirror.gcr.io. An unqualified image name (``postgres:17``)
means Docker Hub, so every image reference must name its registry.
"""
import re
import subprocess
from pathlib import Path

import yaml
from django.conf import settings
from django.test import SimpleTestCase

ROOT = Path(settings.BASE_DIR)
HUB_HOSTS = {"docker.io", "index.docker.io", "registry-1.docker.io", "registry.hub.docker.com"}


def dockerfiles():
    return sorted({*ROOT.glob("Dockerfile*"), *ROOT.glob("Containerfile*"),
                   *ROOT.glob("deploy/**/Dockerfile*")})


def compose_files():
    return sorted(ROOT.glob("docker-compose*.yml")) + sorted(ROOT.glob("compose*.y*ml"))


def workflow_files():
    return sorted((ROOT / ".github" / "workflows").glob("*.y*ml"))


def hub_problem(ref: str) -> str | None:
    """Why ``ref`` pulls from Docker Hub, or None when it names another
    registry. The first path component is a registry only when it has a dot,
    a port or is ``localhost`` - Docker's own rule."""
    if "$" in ref:
        return "unresolved variable"
    first, sep, _ = ref.partition("/")
    if not sep or not ("." in first or ":" in first or first == "localhost"):
        return "unqualified, so Docker Hub"
    if first.lower() in HUB_HOSTS:
        return "Docker Hub"
    return None


def _expand(ref: str, defaults: dict) -> str:
    """``${VAR:-default}``, ``${VAR}`` and ``$VAR`` from ``defaults`` (or the
    inline default); anything unknown is left in place."""
    def sub(m):
        name, default = m.group(1) or m.group(3), m.group(2)
        return defaults.get(name, default if default is not None else m.group(0))

    return re.sub(r"\$\{(\w+)(?::?-([^}]*))?\}|\$(\w+)", sub, ref)


def dockerfile_images(path: Path):
    """``(line, image)`` for every FROM and ``COPY --from`` that pulls."""
    args: dict = {}
    stages: set = set()
    seen_from = False
    for n, raw in enumerate(path.read_text().splitlines(), 1):
        line = raw.strip()
        if m := re.match(r"(?i)ARG\s+(\w+)=(\S+)", line):
            if not seen_from:
                args.setdefault(m.group(1), m.group(2).strip("\"'"))
        elif m := re.match(r"(?i)FROM\s+(?:--platform=\S+\s+)?(\S+)(?:\s+AS\s+(\S+))?", line):
            seen_from = True
            image = _expand(m.group(1), args)
            if image.lower() not in stages and image != "scratch":
                yield n, image
            if m.group(2):
                stages.add(m.group(2).lower())
        elif m := re.search(r"(?i)--from=(\S+)", line):
            ref = _expand(m.group(1), args)
            if ref.lower() not in stages and not ref.isdigit():
                yield n, ref


def compose_images(path: Path):
    doc = yaml.safe_load(path.read_text()) or {}
    for name, service in (doc.get("services") or {}).items():
        if "image" in service and "build" not in service:  # a built image is a local tag
            yield name, _expand(service["image"], {})


def workflow_images(path: Path):
    """Service and job containers, ``docker://`` actions and ``image=``
    options (BuildKit's driver image)."""
    def walk(node, key=None):
        if isinstance(node, dict):
            for k, v in node.items():
                if k != "matrix":  # matrix values are names, not references
                    yield from walk(v, k)
        elif isinstance(node, list):
            for v in node:
                yield from walk(v, key)
        elif isinstance(node, str):
            if key in ("image", "container"):
                yield node
            elif key == "uses" and node.startswith("docker://"):
                yield node.removeprefix("docker://")
            else:
                yield from re.findall(r"(?<![\w-])image=([^\s,\"']+)", node)

    doc = yaml.load(path.read_text(), Loader=yaml.BaseLoader) or {}
    yield from walk(doc.get("jobs") or {})


class ContainerImageSourceTests(SimpleTestCase):
    def test_files_are_found(self):
        self.assertTrue(dockerfiles())
        self.assertTrue(compose_files())
        self.assertTrue(workflow_files())

    def test_no_file_names_docker_hub(self):
        for path in [*dockerfiles(), *compose_files(), *workflow_files()]:
            with self.subTest(file=path.name):
                self.assertNotRegex(path.read_text(), r"(?i)\bdocker\.io\b")

    def test_dockerfile_has_no_syntax_directive(self):
        """``# syntax=`` makes BuildKit fetch its Dockerfile frontend from
        Docker Hub; the built-in parser is used instead."""
        for path in dockerfiles():
            with self.subTest(file=path.name):
                self.assertNotRegex(path.read_text(), r"(?im)^\s*#\s*syntax\s*=")

    def test_dockerfile_base_images_name_their_registry(self):
        for path in dockerfiles():
            images = list(dockerfile_images(path))
            self.assertTrue(images, path.name)
            for line, image in images:
                with self.subTest(file=path.name, line=line, image=image):
                    self.assertIsNone(hub_problem(image))

    def test_compose_images_name_their_registry(self):
        for path in compose_files():
            for service, image in compose_images(path):
                with self.subTest(file=path.name, service=service, image=image):
                    self.assertIsNone(hub_problem(image))

    def test_workflow_images_name_their_registry(self):
        found = 0
        for path in workflow_files():
            for image in workflow_images(path):
                found += 1
                with self.subTest(file=path.name, image=image):
                    self.assertIsNone(hub_problem(image))
        self.assertTrue(found)


class HubProblemTests(SimpleTestCase):
    def test_docker_hub_references_are_caught(self):
        for ref in ("postgres:17", "library/postgres:17", "moby/buildkit:latest",
                    "docker.io/library/postgres:17", "index.docker.io/x/y", "${REG}/node:22"):
            with self.subTest(ref=ref):
                self.assertIsNotNone(hub_problem(ref))

    def test_other_registries_pass(self):
        for ref in ("public.ecr.aws/docker/library/postgres:17", "ghcr.io/o/danbyte-app:1",
                    "mirror.gcr.io/moby/buildkit:buildx-stable-1", "localhost/x:1",
                    "registry.local:5000/library/redis:7"):
            with self.subTest(ref=ref):
                self.assertIsNone(hub_problem(ref))

    def test_variables_resolve_to_their_defaults(self):
        self.assertEqual(
            _expand("${R:-public.ecr.aws/docker/library}/redis:7", {}),
            "public.ecr.aws/docker/library/redis:7",
        )
        self.assertEqual(_expand("${R}/node:22", {"R": "ghcr.io/m"}), "ghcr.io/m/node:22")
        self.assertEqual(_expand("$R/node:22", {"R": "ghcr.io/m"}), "ghcr.io/m/node:22")


class DwgConverterImageTests(SimpleTestCase):
    """The runtime image carries LibreDWG's dwg2dxf, built statically on
    Alpine by deploy/cad/build-dwg2dxf.sh (pinned, checksummed GNU release),
    and points DANBYTE_CAD_CONVERTER at it. The release bundle exports the
    same stage (``cad-dist``)."""

    def stages(self) -> dict:
        out, name = {}, None
        for line in (ROOT / "Dockerfile").read_text().splitlines():
            if m := re.match(r"(?i)FROM\s+\S+\s+AS\s+(\S+)", line.strip()):
                name = m.group(1).lower()
            if name:
                out.setdefault(name, []).append(line)
        return {k: "\n".join(v) for k, v in out.items()}

    def test_build_runs_the_shared_static_recipe(self):
        tools = self.stages()["cad-tools"]
        self.assertRegex(tools, r"FROM \S+/alpine:\d+\.\d+ AS cad-tools")
        self.assertIn("COPY deploy/cad/build-dwg2dxf.sh", tools)
        self.assertIn("build-dwg2dxf.sh /out", tools)
        # No second copy of the pin: the script holds version and hash.
        self.assertNotIn("LIBREDWG_SHA256", tools)

    def test_cad_dist_is_the_build_output_alone(self):
        dist = self.stages()["cad-dist"]
        self.assertIn("FROM scratch AS cad-dist", dist)
        self.assertIn("COPY --from=cad-tools /out/ /", dist)

    def test_runtime_is_still_the_last_stage(self):
        self.assertEqual(list(self.stages())[-1], "runtime")

    def test_runtime_gets_the_binary_and_the_setting(self):
        from api.cad_render import CONVERTERS

        runtime = self.stages()["runtime"]
        self.assertIn("COPY --from=cad-tools /out/bin/dwg2dxf /usr/local/bin/dwg2dxf", runtime)
        self.assertIn("COPY --from=cad-tools /out/LICENSE.libredwg", runtime)
        self.assertIn("ENV DANBYTE_CAD_CONVERTER=/usr/local/bin/dwg2dxf", runtime)
        self.assertEqual(CONVERTERS["dwg2dxf"], "libredwg")

    def test_a_local_vendor_folder_stays_out_of_the_image(self):
        self.assertIn("vendor", (ROOT / ".dockerignore").read_text().split())


class RegistryOverrideTests(SimpleTestCase):
    """docker-compose.ghcr.yml runs the published images (#543): every service
    docker-compose.prod.yml builds gets the image the release workflow pushes
    for its build target."""

    TARGET_IMAGE = {"runtime": "danbyte-app", "frontend": "danbyte-frontend", "web": "danbyte-web"}

    def load(self, name):
        return yaml.load((ROOT / name).read_text(), Loader=yaml.SafeLoader)

    def test_every_built_service_pulls_its_release_image(self):
        prod = self.load("docker-compose.prod.yml")["services"]
        ghcr = self.load("docker-compose.ghcr.yml")["services"]
        built = {name: svc["build"]["target"] for name, svc in prod.items() if "build" in svc}
        self.assertEqual(set(ghcr), set(built))
        for name, target in built.items():
            self.assertEqual(
                ghcr[name]["image"],
                f"ghcr.io/danbyte-net/{self.TARGET_IMAGE[target]}:${{DANBYTE_IMAGE_TAG:-latest}}",
                name)

    def test_only_a_final_release_moves_latest(self):
        """Who names no tag gets ``latest`` at the next pull: never a test release."""
        workflow = yaml.safe_load(
            (ROOT / ".github" / "workflows" / "container.yml").read_text())
        step = next(s for s in workflow["jobs"]["build"]["steps"] if s.get("id") == "meta")
        for event, tag, moves in (
                ("push", "v0.22.0", True), ("push", "v0.22.0-dev5", False),
                ("push", "v0.22.0-rc1", False), ("workflow_dispatch", "v0.22.0", False)):
            script = step["run"]
            for name, value in (
                    ("github.repository_owner", "Danbyte-Net"),
                    ("github.event.inputs.tag || github.ref_name", tag),
                    ("matrix.image", "danbyte-app"), ("github.event_name", event)):
                script = script.replace("${{ " + name + " }}", value)
            self.assertNotIn("${{", script)
            script = script.replace('>> "$GITHUB_OUTPUT"', "")
            out = subprocess.run(["bash", "-ec", script], capture_output=True, text=True,
                                 check=True).stdout
            base = "ghcr.io/danbyte-net/danbyte-app"
            self.assertEqual(
                out.strip(),
                f"tags={base}:{tag[1:]}" + f",{base}:latest" * moves, (event, tag))

    def test_the_workflow_pushes_those_images(self):
        workflow = (ROOT / ".github" / "workflows" / "container.yml").read_text()
        for image in self.TARGET_IMAGE.values():
            self.assertIn(f"image: {image}", workflow)
