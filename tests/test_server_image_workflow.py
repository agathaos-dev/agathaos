"""The workflow that publishes the server image (decision record 0180).

It builds server/Dockerfile's `render` stage and pushes it to the GitHub
Container Registry with the workflow's GITHUB_TOKEN: `main` and `sha-<short>`
on a push to main, `vX.Y.Z` and `latest` on a release tag.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORKFLOW = (ROOT / ".github" / "workflows" / "server-image.yml").read_text(encoding="utf-8")


def block(name: str, text: str = WORKFLOW) -> str:
    """The indented block under the first `name:` key."""
    match = re.search(rf"^( *){name}:\n((?:\1 +.*\n|\s*\n)*)", text, re.MULTILINE)
    assert match, f"no {name} in server-image.yml"
    return match.group(2)


def test_runs_on_main_and_release_tags_only() -> None:
    triggers = block("on")
    assert re.search(r"branches: \[main\]", triggers)
    assert re.search(r'tags: \["v\*\.\*\.\*"\]', triggers)
    assert "pull_request" not in triggers


def test_token_may_write_packages_and_only_read_contents() -> None:
    top = re.search(r"^permissions:\n((?:  .*\n)+)", WORKFLOW, re.MULTILINE)
    assert top and top.group(1).split() == ["contents:", "read"]
    job = block("permissions", block("publish"))
    assert sorted(job.split()) == sorted(["contents:", "read", "packages:", "write"])


def test_logs_in_to_ghcr_with_the_workflow_token() -> None:
    assert "registry: ghcr.io" in WORKFLOW
    assert "password: ${{ secrets.GITHUB_TOKEN }}" in WORKFLOW
    assert "username: ${{ github.actor }}" in WORKFLOW
    # No other secret: the workflow needs nothing a person configures.
    assert re.findall(r"secrets\.(\w+)", WORKFLOW) == ["GITHUB_TOKEN"]


def test_image_is_named_after_the_owner_in_lowercase() -> None:
    assert "IMAGE=ghcr.io/${GITHUB_REPOSITORY_OWNER,,}/agatha-server" in WORKFLOW
    assert "images: ${{ env.IMAGE }}" in WORKFLOW


def test_tags() -> None:
    match = re.search(r"^ +tags: \|\n((?: {12}.*\n)+)", WORKFLOW, re.MULTILINE)
    assert match
    tags = [line.strip() for line in match.group(1).splitlines()]
    assert tags == [
        "type=ref,event=branch,enable=${{ github.ref == 'refs/heads/main' }}",
        "type=sha,enable=${{ github.ref == 'refs/heads/main' }}",
        "type=semver,pattern={{raw}}",
        "type=raw,value=latest,enable=${{ startsWith(github.ref, 'refs/tags/v') }}",
    ]
    # `latest` comes only from the release tag entry above, never from a branch.
    assert "flavor: latest=false" in WORKFLOW


def test_builds_the_render_stage_of_the_server_dockerfile() -> None:
    build = WORKFLOW.split("docker/build-push-action@")[1]
    assert "file: server/Dockerfile" in build
    assert "target: render" in build
    assert "push: true" in build
    assert "platforms: linux/amd64" in build
    assert "tags: ${{ steps.meta.outputs.tags }}" in build
    assert "labels: ${{ steps.meta.outputs.labels }}" in build
    dockerfile = (ROOT / "server" / "Dockerfile").read_text(encoding="utf-8")
    assert re.search(r"^FROM runtime AS render$", dockerfile, re.MULTILINE)


def test_every_action_is_pinned_by_commit_sha() -> None:
    uses = re.findall(r"uses: (\S+)", WORKFLOW)
    assert len(uses) == 5
    for reference in uses:
        assert re.fullmatch(r"[\w./-]+@[0-9a-f]{40}", reference), reference


def test_checkout_does_not_keep_credentials() -> None:
    assert "persist-credentials: false" in WORKFLOW
