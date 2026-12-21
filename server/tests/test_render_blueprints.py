"""The Render Blueprints: the template an organization copies, and agathaOS's own.

deploy/render/render.yaml is the template of an organization's deployment
repository (decision record 0180, docs/self-hosting/render.md): it runs the
published image, and every value of the organization is a placeholder or asked
when the Blueprint is created. render.yaml at the root is org_example's server,
which moves to a deployment repository of its own in a later task; until then
it stays byte for byte as Render created it.
"""

import hashlib
import re
from pathlib import Path
from typing import Any

import pytest
from agatha_server.settings import Settings

ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = ROOT / "render.yaml"
TEMPLATE = ROOT / "deploy" / "render" / "render.yaml"
# sha256 of render.yaml as of decision record 0180.
EXAMPLE_SHA256 = "a9bf833a946603b784a8f19580bec5cf2a3b725791b8f9d1c242558f0f71b1e0"
PLACEHOLDER = re.compile(r"<[a-z-]+>")


def parse(text: str) -> Any:
    """The YAML subset the Blueprints use: block maps and lists, plain or quoted
    scalars, `[]`, and comments. Enough to read them without a YAML dependency."""
    lines: list[tuple[int, str]] = []
    for raw in text.splitlines():
        line = re.sub(r"(^|\s)#.*$", "", raw).rstrip()
        if line.strip():
            lines.append((len(line) - len(line.lstrip()), line.strip()))

    def scalar(value: str) -> Any:
        if value == "[]":
            return []
        if value == "false" or value == "true":
            return value == "true"
        return value.strip('"')

    def block(i: int, indent: int) -> tuple[Any, int]:
        if lines[i][1].startswith("- "):
            items: list[Any] = []
            while i < len(lines) and lines[i][0] == indent and lines[i][1].startswith("- "):
                # A list item is a map whose first key sits two columns further in.
                lines[i] = (indent + 2, lines[i][1][2:])
                item, i = block(i, indent + 2)
                items.append(item)
            return items, i
        out: dict[str, Any] = {}
        while i < len(lines) and lines[i][0] == indent and not lines[i][1].startswith("- "):
            key, _, value = lines[i][1].partition(":")
            value = value.strip()
            i += 1
            if value:
                out[key] = scalar(value)
            elif (
                i < len(lines)
                and lines[i][0] >= indent
                and (lines[i][0] > indent or lines[i][1].startswith("- "))
            ):
                out[key], i = block(i, lines[i][0])
            else:
                out[key] = None
        return out, i

    doc, end = block(0, 0)
    assert end == len(lines), f"unparsed from line {lines[end]}"
    return doc


def names(blueprint: dict[str, Any]) -> set[str]:
    found = {s["name"] for s in blueprint["services"]}
    found |= {s["disk"]["name"] for s in blueprint["services"] if "disk" in s}
    return found | {d["name"] for d in blueprint["databases"]}


def env(service: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {e["key"]: e for e in service["envVars"]}


# render.yaml is agathaOS's own server: the public export leaves it out
# (docs/decisions/0193), and only the template's tests run there.
needs_root_blueprint = pytest.mark.skipif(not EXAMPLE.exists(), reason="no render.yaml")
OURS = parse(EXAMPLE.read_text()) if EXAMPLE.exists() else {}
TEMPLATE_TEXT = TEMPLATE.read_text()
THEIRS = parse(TEMPLATE_TEXT)


@needs_root_blueprint
def test_root_blueprint_is_unchanged() -> None:
    assert hashlib.sha256(EXAMPLE.read_bytes()).hexdigest() == EXAMPLE_SHA256


@needs_root_blueprint
def test_org_example_blueprint_keeps_its_resources() -> None:
    """The names and region Render created org_example's server with."""
    (service,) = OURS["services"]
    (database,) = OURS["databases"]
    assert (service["name"], service["disk"]["name"], database["name"]) == (
        "agatha-server",
        "agatha-data",
        "agatha-db",
    )
    assert service["region"] == database["region"] == "oregon"
    assert service["disk"]["mountPath"] == "/data"
    assert env(service)["AGATHA_DATABASE_URL"]["fromDatabase"]["name"] == "agatha-db"
    assert env(service)["AGATHA_LOG_REMOTE"]["value"] == "git@github.com:example-org/agatha-log.git"


def test_no_organization_blueprint_is_left_in_agathaos() -> None:
    """An organization's Blueprint lives in its own deployment repository."""
    assert not (ROOT / "render").exists()


def test_template_runs_the_published_image_and_builds_nothing() -> None:
    (service,) = THEIRS["services"]
    assert service["runtime"] == "image"
    assert re.fullmatch(r"ghcr\.io/[a-z0-9-]+/agatha-server:[\w.-]+", service["image"]["url"])
    for key in ("dockerfilePath", "dockerContext", "repo", "branch", "buildCommand"):
        assert key not in service
    assert "Dockerfile" not in re.sub(r"#.*", "", TEMPLATE_TEXT)
    # A public image needs no registry credential.
    assert "creds" not in service["image"]


def test_template_resource_names_are_placeholders() -> None:
    for name in names(THEIRS):
        assert name.startswith("<slug>-agatha-"), name
    assert {d["name"] for d in THEIRS["databases"]} == {"<slug>-agatha-db"}


def test_every_organization_value_is_a_placeholder_or_asked() -> None:
    (service,) = THEIRS["services"]
    variables = env(service)
    asked = {
        "AGATHA_ORIGIN",
        "AGATHA_LOG_REMOTE",
        "AGATHA_LOG_REMOTES",
        "AGATHA_REPOS",
        "AGATHA_BACKUP_REMOTE",
        "AGATHA_BACKUP_RECIPIENT",
    }
    for key in asked:
        assert variables[key] == {"key": key, "sync": False}, key
    assert PLACEHOLDER.search(variables["AGATHA_NODE"]["value"])
    # What is left is the same for every organization: no owner, domain or log.
    for key, entry in variables.items():
        value = str(entry.get("value", ""))
        assert "example" not in value.lower() and "github.com" not in value, key


def test_template_has_disk_database_and_health_check() -> None:
    (service,) = THEIRS["services"]
    (database,) = THEIRS["databases"]
    assert service["type"] == "web"
    assert service["healthCheckPath"] == "/health"
    assert service["disk"]["mountPath"] == "/data"
    assert env(service)["AGATHA_DATABASE_URL"]["fromDatabase"]["name"] == database["name"]
    assert database["postgresMajorVersion"] == "17"
    assert database["ipAllowList"] == []


@needs_root_blueprint
def test_template_sets_every_variable_of_the_root_blueprint() -> None:
    """The same server as org_example's: every variable of render.yaml is set,
    and the settings accept the template's values once the asked ones are given."""
    (theirs,) = THEIRS["services"]
    (ours,) = OURS["services"]
    assert set(env(theirs)) == set(env(ours))
    for key in ("plan", "healthCheckPath"):
        assert theirs[key] == ours[key]
    values = {k: e["value"] for k, e in env(theirs).items() if "value" in e}
    values["AGATHA_NODE"] = values["AGATHA_NODE"].replace("<slug>", "acme")
    settings = Settings.from_env(
        {
            **values,
            "AGATHA_ORIGIN": "https://app.acme.example",
            "AGATHA_LOG_REMOTE": "git@github.com:acme/api-log.git",
            "AGATHA_LOG_REMOTES": "git@github.com:acme/org-log.git",
            "AGATHA_REPOS": "github.com/acme/api",
        }
    )
    assert settings.origin == "https://app.acme.example"
    assert len(settings.deploy_key_files) == len(settings.log_remotes) == 1


@needs_root_blueprint
def test_secret_files_are_ignored_by_docker() -> None:
    """Render copies a built service's secret files into the build context's root."""
    ignored = set((ROOT / ".dockerignore").read_text().split())
    (service,) = OURS["services"]
    for entry in env(service).values():
        value = str(entry.get("value", ""))
        if value.startswith("/etc/secrets/"):
            assert value.removeprefix("/etc/secrets/") in ignored


@pytest.mark.parametrize(
    "blueprint", [pytest.param(OURS, marks=needs_root_blueprint), THEIRS], ids=["root", "template"]
)
def test_secret_file_paths_are_the_same(blueprint: dict[str, Any]) -> None:
    (service,) = blueprint["services"]
    values = (str(e.get("value", "")) for e in env(service).values())
    assert sorted(v for v in values if v.startswith("/etc/secrets/")) == [
        "/etc/secrets/deploy_key",
        "/etc/secrets/github_token",
        "/etc/secrets/known_hosts",
        "/etc/secrets/org_log_deploy_key",
        "/etc/secrets/rclone.conf",
    ]
