"""Redaction corpus: no fake secret survives (phase 3 acceptance, fourth item).

Fake secrets are assembled from pieces at run time so that no token-shaped
string sits in the repository (forge secret scanning would flag it).
"""

from pathlib import Path

import pytest
from agatha_node.api import create_app
from agatha_node.gateway import Gateway
from agatha_node.redact import MARK, env_secrets, redact, redact_value
from fastapi.testclient import TestClient
from nodekit import found_team

A = "abcdefghij"
N = "0123456789"
FAKE = {
    "aws_key_id": "AK" + "IA" + "Q3EXAMPLE7FAKE12",
    "github_classic": "gh" + "p_" + (A + N) * 3 + "abcdef",
    "github_fine": "github" + "_pat_" + "11ABCDEFG0" + A * 5,
    "gitlab": "gl" + "pat-" + A + N + "xy",
    "slack": "xo" + "xb-" + N + "-" + N + "-" + A,
    "stripe": "sk" + "_live_" + A + N + "ABCDEF",
    "google": "AI" + "za" + "Sy" + (A + N) * 3 + "abc",
    "anthropic": "sk" + "-ant-" + "api03-" + A + N + A,
    "openai": "sk" + "-proj-" + A + N + A + N,
    "npm": "np" + "m_" + (A + N) * 3 + "abcdef",
    "jwt": "ey"
    + "JhbGciOiJIUzI1NiJ9"
    + ".ey"
    + "JzdWIiOiIxMjM0NTY3ODkwIn0"
    + "."
    + "SflKxwRJSMeKKF2QT4fwpM",
    "pem": "-----BEGIN "
    + "RSA PRIVATE KEY-----\nMIIEow"
    + A * 4
    + "\n-----END "
    + "RSA PRIVATE KEY-----",
    "openssh": "-----BEGIN "
    + "OPENSSH PRIVATE KEY-----\nb3BlbnNz"
    + N * 4
    + "\n-----END "
    + "OPENSSH PRIVATE KEY-----",
    "url_password": "hunter2-" + N,
    "conn_password": "S3cr3t!" + N,
    "assignment": "p4ss-" + A,
    "bearer": "Zm9vYmFy" + A + N,
    "env_value": "env-only-" + A + N,
}
CORPUS = [
    f"export AWS_ACCESS_KEY_ID={FAKE['aws_key_id']}",
    f"git push https://{FAKE['github_classic']}@github.com/acme/api.git",
    f"GH_TOKEN={FAKE['github_fine']} gh pr create",
    f"curl -H 'PRIVATE-TOKEN: {FAKE['gitlab']}' https://gitlab.example.com/api/v4/projects",
    f"slack-notify --token {FAKE['slack']}",
    f"stripe charges list --api-key {FAKE['stripe']}",
    f"maps?key={FAKE['google']}",
    f"ANTHROPIC_API_KEY={FAKE['anthropic']} python agent.py",
    f"client = OpenAI(api_key='{FAKE['openai']}')",
    f"//registry.npmjs.org/:_authToken={FAKE['npm']}",
    f"Cookie: session={FAKE['jwt']}",
    f"cat > id_rsa <<EOF\n{FAKE['pem']}\nEOF",
    FAKE["openssh"],
    f"psql postgres://app:{FAKE['url_password']}@db.internal:5432/prod",
    f"Server=db;Database=prod;User Id=app;Password={FAKE['conn_password']};",
    f'{{"db_password": "{FAKE["assignment"]}"}}',
    f"curl -H 'Authorization: Bearer {FAKE['bearer']}' https://api.example.com",
    f"deploy --value {FAKE['env_value']}",
]
ENV = {"DEPLOY_SECRET": FAKE["env_value"], "SHORT_TOKEN": "1", "HOME": "/home/dev"}


@pytest.mark.parametrize("line", CORPUS)
def test_no_fake_secret_survives(line: str) -> None:
    out = redact(line, env_secrets(ENV))
    assert MARK in out
    for secret in FAKE.values():
        assert secret not in out
        for part in secret.splitlines():
            if len(part) >= 12:
                assert part not in out


def test_nested_drafts_are_redacted_everywhere() -> None:
    draft = {
        "data": {
            "anchors": [{"kind": "repo", "repo": "github.com/acme/api"}],
            "command": CORPUS[0],
            "notes": [CORPUS[13], {"deeper": CORPUS[-1]}],
        }
    }
    out = redact_value(draft, env_secrets(ENV))
    text = repr(out)
    assert not any(secret in text for secret in FAKE.values())
    assert out["data"]["anchors"] == draft["data"]["anchors"]


@pytest.mark.parametrize(
    "line",
    [
        "uv run pytest node/tests -q",
        "git commit -m 'Add token bucket limiter'",
        "sha256:" + "a1" * 32,
        "886cd358d9bdf3848bdcf505a803911b52f7f92f",
        "/Users/dev/src/acme-api/src/limiter.py",
        "psql postgres://app@db.internal:5432/prod",
        "the key_scope field and session_id",
    ],
)
def test_ordinary_text_is_kept(line: str) -> None:
    assert redact(line, env_secrets(ENV)) == line


def test_env_secrets_reads_sensitive_names_only() -> None:
    env = {
        "API_KEY": "abcdef123",
        "MY_PASSWORD": "longpassword",
        "PATH": "/usr/bin:/bin",
        "X_TOKEN": "1",
    }
    assert env_secrets(env) == ["longpassword", "abcdef123"]


def test_no_fake_secret_reaches_the_store_or_the_log(tmp_path: Path) -> None:
    fleet = found_team(tmp_path, nodes={"n_luis_mac": "p_luis"})
    home = fleet.homes["n_luis_mac"]
    gateway = Gateway(home, http=TestClient(create_app(home)), environ=ENV)
    started = gateway.emit(
        "session.started",
        {"kind": "agent", "tool": "codex"},
        {"task": fleet.task, "trace_level": 3},
    )
    assert started is not None and started["status"] == "valid"
    for line in CORPUS:
        result = gateway.emit(
            "step.recorded",
            {"kind": "agent", "tool": "codex"},
            {"session": started["id"], "anchors": [], "command": line},
        )
        assert result is not None and result["status"] == "valid"
    with fleet.node("n_luis_mac") as node:
        node.sync()
        stored = b"".join(row.body for row in node.store.rows())
        files = b"".join((node.log.path / f).read_bytes() for f in node.log.event_files())
    for secret in FAKE.values():
        for part in [secret, *secret.splitlines()]:
            if len(part) >= 12:
                assert part.encode() not in stored and part.encode() not in files
