"""Generate spec/vectors/*.json from the reference implementation.

Run: python spec/reference/gen_vectors.py
Keys are derived from fixed seeds, and ed25519 is deterministic, so the
output is byte-for-byte reproducible.
"""

from __future__ import annotations

import hashlib
import json
import random
import sys
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
from cryptography.hazmat.primitives import serialization

sys.path.insert(0, str(Path(__file__).resolve().parent))
import agatha_ref as ref  # noqa: E402
from soft_webauthn import SoftAuthenticator  # noqa: E402

OUT = Path(__file__).resolve().parent.parent / "vectors"
TEAM = "tm_test"


def seed(name: str) -> bytes:
    return hashlib.sha256(("agatha-test-key:" + name).encode()).digest()


def keypair(name: str):
    sk = Ed25519PrivateKey.from_private_bytes(seed(name))
    pk = sk.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw
    )
    return sk, pk


def x25519_keypair(name: str):
    sk = X25519PrivateKey.from_private_bytes(seed("x25519:" + name))
    return sk, sk.public_key().public_bytes_raw()


def write(name: str, payload) -> None:
    text = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    (OUT / name).write_text(text, encoding="utf-8")


# --------------------------------------------------------------------------

def canonicalization():
    valid = {
        "key_order_ascii": {"b": 1, "a": 2, "aa": 3, "A": 4},
        "key_order_utf16": {"\ue000": 1, "\U0001f600": 2, "z": 3, "é": 4},
        "nested": {"z": [3, {"y": True, "x": False}], "a": {"c": [], "b": {}}},
        "escapes": {"t": "line\nbreak\ttab \"quote\" back\\slash \u0001 \u001f \u007f"},
        "unicode_literal": {"t": "ñandú — 漢字 \U0001f680 \u2028"},
        "int_limits": {"max": 2**53 - 1, "min": -(2**53 - 1), "zero": 0},
        "empty": {},
    }
    invalid = {
        "float": {"v": 1.5},
        "null": {"v": None},
        "nfd_text": {"v": "e\u0301"},
        "nfd_key": {"e\u0301": 1},
        "int_over": {"v": 2**53},
    }
    cases = []
    for name, value in valid.items():
        out = ref.canonical_bytes(value)
        cases.append({"name": name, "input": value, "canonical": out.decode("utf-8"),
                      "canonical_hex": out.hex()})
    # Invalid inputs cannot all be written as JSON literally (NFD survives,
    # floats and null do); keep them as JSON and expect an error.
    errors = []
    for name, value in invalid.items():
        try:
            ref.canonical_bytes(value)
            raise AssertionError(f"{name} should fail")
        except ref.FormatError as exc:
            errors.append({"name": name, "input": value, "error": str(exc)})
    write("canonicalization.json", {"valid": cases, "invalid": errors})
    return cases


def base_event(type_, actor, data, parents, clock, team=TEAM):
    return {
        "format": ref.FORMAT,
        "team": team,
        "type": type_,
        "actor": actor,
        "clock": clock,
        "parents": sorted(parents),
        "data": data,
    }


AGENT = {"kind": "agent", "person": "p_luis", "tool": "claude-code"}
SYSTEM = {"kind": "system", "node": "n_ci", "source": "git"}


def signing():
    sk, pk = keypair("node:n_luis_mac")
    ev = base_event(
        "evidence.recorded", AGENT,
        {"kind": "tests", "result": "passed", "refs": [], "task": "sha256:" + "0" * 64},
        [], {"ms": 1792569600000, "c": 0, "node": "n_luis_mac"},
    )
    signed = ref.sign_ed25519(ev, sk, "k_luis_mac")
    write("ed25519.json", {
        "seed_hex": seed("node:n_luis_mac").hex(),
        "public_key_hex": pk.hex(),
        "key_id": "k_luis_mac",
        "event_without_id": ev,
        "canonical_body": ref.canonical_bytes(ref.body(signed)).decode("utf-8"),
        "id": signed["id"],
        "message": ref.signed_message(signed["id"]).decode("utf-8"),
        "signature_b64url": signed["signature"]["value"],
        "signed_event": signed,
    })
    return signed


def chain():
    """A small DAG used by structural and ordering vectors."""
    sk_mac, _ = keypair("node:n_luis_mac")
    sk_ci, _ = keypair("node:n_ci")
    t0 = 1792569600000
    root = ref.sign_ed25519(base_event(
        "task.proposed", AGENT, {"initiative": "sha256:" + "1" * 64, "title": "Cobro con reintento"},
        [], {"ms": t0, "c": 0, "node": "n_luis_mac"}), sk_mac, "k_luis_mac")
    a = ref.sign_ed25519(base_event(
        "delivery.observed", SYSTEM,
        {"kind": "pr_opened", "repo": "github.com/org/api", "ref": 482,
         "anchors": [{"kind": "pr", "repo": "github.com/org/api", "number": 482}]},
        [root["id"]], ref.next_clock(t0 + 5, [root["clock"]], "n_ci")), sk_ci, "k_ci")
    b = ref.sign_ed25519(base_event(
        "attempt.recorded", AGENT,
        {"session": "sha256:" + "2" * 64, "result": "discarded", "anchors": []},
        [root["id"]], ref.next_clock(t0, [root["clock"]], "n_luis_mac")), sk_mac, "k_luis_mac")
    c = ref.sign_ed25519(base_event(
        "evidence.recorded", SYSTEM,
        {"kind": "ci", "result": "passed", "refs": [{"kind": "ci", "provider": "github", "run": 99}]},
        [a["id"], b["id"]], ref.next_clock(t0 + 5, [a["clock"], b["clock"]], "n_ci")), sk_ci, "k_ci")
    d = ref.sign_ed25519(base_event(
        "signal.raised", AGENT,
        {"severity": 2, "reason": "Test inestable en cobro", "anchors": []},
        [b["id"]], ref.next_clock(t0 + 5, [b["clock"]], "n_luis_mac")), sk_mac, "k_luis_mac")
    return [root, a, b, c, d]


def keys_table():
    out = {}
    for key_id, node in (("k_luis_mac", "n_luis_mac"), ("k_ci", "n_ci")):
        _, pk = keypair("node:" + node)
        out[key_id] = {"key_class": "node", "public_key_hex": pk.hex()}
    _, x_pk = x25519_keypair("k_luis_mac_x25519")
    out["k_luis_mac_x25519"] = {"key_class": "encryption", "public_key_hex": x_pk.hex()}
    return out


def structural(events):
    sk_mac, _ = keypair("node:n_luis_mac")
    root, a, b, c, d = events
    known_root = [root]
    scenarios = []

    def add(name, known, event, expected_status, expected_reason=""):
        scenarios.append({"name": name, "known": [e["id"] for e in known], "event": event,
                          "expected_status": expected_status, "expected_reason": expected_reason})

    add("valid_child", known_root, a, "valid")
    add("missing_parent_pending", [], a, "pending", "waiting for parents")

    # Person event signed with a node key: rejected by scheme.
    person_ev = ref.sign_ed25519(base_event(
        "decision.signed", {"kind": "person", "person": "p_luis"},
        {"proposal": "sha256:" + "3" * 64, "choice": 0}, [root["id"]],
        ref.next_clock(root["clock"]["ms"], [root["clock"]], "n_luis_mac")), sk_mac, "k_luis_mac")
    add("person_event_with_node_key", known_root, person_ev, "invalid",
        "scheme ed25519 not allowed for person")

    # Same, claiming webauthn scheme but using a node key id.
    claimed = dict(person_ev)
    claimed["signature"] = dict(person_ev["signature"], scheme="webauthn-es256")
    add("person_event_claiming_webauthn_with_node_key", known_root, claimed, "invalid",
        "key class node cannot sign person events")

    tampered = json.loads(json.dumps(a))
    tampered["data"]["ref"] = 483
    add("tampered_data", known_root, tampered, "invalid", "id does not match canonical body")

    bad_sig = json.loads(json.dumps(a))
    bad_sig["signature"]["value"] = b["signature"]["value"]
    add("bad_signature", known_root, bad_sig, "invalid", "bad signature")

    early = ref.sign_ed25519(base_event(
        "attempt.recorded", AGENT, {"session": "sha256:" + "2" * 64, "result": "accepted", "anchors": []},
        [root["id"]], {"ms": root["clock"]["ms"] - 1, "c": 0, "node": "n_luis_mac"}), sk_mac, "k_luis_mac")
    add("clock_before_parent", known_root, early, "invalid", "clock earlier than parent")

    wrong_actor = ref.sign_ed25519(base_event(
        "delivery.observed", AGENT,
        {"kind": "pr_merged", "repo": "github.com/org/api", "ref": 482, "anchors": []},
        [root["id"]], ref.next_clock(root["clock"]["ms"], [root["clock"]], "n_luis_mac")), sk_mac, "k_luis_mac")
    add("agent_cannot_observe_delivery", known_root, wrong_actor, "invalid",
        "actor kind agent not allowed for delivery.observed")

    missing_data = ref.sign_ed25519(base_event(
        "signal.raised", AGENT, {"severity": 1, "anchors": []}, [root["id"]],
        ref.next_clock(root["clock"]["ms"], [root["clock"]], "n_luis_mac")), sk_mac, "k_luis_mac")
    add("missing_data_field", known_root, missing_data, "invalid", "data missing reason")

    # Connectors propose tasks; only persons create them (spec question 0004, item 2).
    sk_ci, _ = keypair("node:n_ci")
    system_task = ref.sign_ed25519(base_event(
        "task.created", SYSTEM, {"initiative": "sha256:" + "1" * 64, "title": "Imported story"},
        [root["id"]], ref.next_clock(root["clock"]["ms"], [root["clock"]], "n_ci")), sk_ci, "k_ci")
    add("system_cannot_create_task", known_root, system_task, "invalid",
        "actor kind system not allowed for task.created")

    # Parents sorted and distinct (spec question 0003).
    unsorted = base_event(
        "signal.raised", AGENT, {"severity": 1, "reason": "Two heads", "anchors": []}, [],
        ref.next_clock(root["clock"]["ms"], [a["clock"], b["clock"]], "n_luis_mac"))
    unsorted["parents"] = sorted([a["id"], b["id"]], reverse=True)
    add("parents_not_sorted", [root, a, b], ref.sign_ed25519(unsorted, sk_mac, "k_luis_mac"),
        "invalid", "parents must be sorted and distinct")

    # Keys come from the event's causal history; with parents missing, the event
    # waits before any key check (spec question 0003).
    sk_ghost, _ = keypair("node:n_ghost")
    ghost = ref.sign_ed25519(base_event(
        "signal.raised", AGENT, {"severity": 1, "reason": "Unknown key", "anchors": []},
        [root["id"]], ref.next_clock(root["clock"]["ms"], [root["clock"]], "n_ghost")),
        sk_ghost, "k_ghost")
    add("unknown_key", known_root, ghost, "invalid", "unknown key")
    add("missing_parent_unknown_key_pending", [], ghost, "pending", "waiting for parents")

    sk_laptop, pk_laptop = keypair("node:n_luis_laptop")
    registration = base_event(
        "key.registered", {"kind": "person", "person": "p_luis"},
        {"key": "k_luis_laptop", "key_class": "node", "person": "p_luis",
         "public_key": ref.b64url(pk_laptop)},
        [root["id"]], ref.next_clock(root["clock"]["ms"] + 1, [root["clock"]], "n_luis_web"))
    registration["id"] = ref.compute_id(registration)
    registration["signature"] = SoftAuthenticator("k_luis_passkey").signature_for(
        registration["id"], "k_luis_passkey")

    def laptop_signal(parent: dict, reason: str) -> dict:
        return ref.sign_ed25519(base_event(
            "signal.raised", AGENT, {"severity": 1, "reason": reason, "anchors": []},
            [parent["id"]], ref.next_clock(registration["clock"]["ms"], [parent["clock"]],
                                           "n_luis_laptop")), sk_laptop, "k_luis_laptop")

    add("key_registered_concurrently", [root, registration],
        laptop_signal(root, "Key of a concurrent registration"), "invalid", "unknown key")
    add("key_registered_in_history", [root, registration],
        laptop_signal(registration, "Key registered by a parent"), "valid")

    # An encryption key never signs: its class matches no actor kind.
    by_encryption_key = ref.sign_ed25519(base_event(
        "attempt.recorded", AGENT, {"session": "sha256:" + "2" * 64, "result": "accepted", "anchors": []},
        [root["id"]], ref.next_clock(root["clock"]["ms"], [root["clock"]], "n_luis_mac")),
        sk_mac, "k_luis_mac_x25519")
    add("encryption_key_cannot_sign", known_root, by_encryption_key, "invalid",
        "key class encryption cannot sign agent events")

    # An added origin has the form clientDataJSON gives it (section 6, "Team origins").
    def origin_added(origin: str) -> dict:
        event = base_event(
            "team.origin_added", {"kind": "person", "person": "p_luis"}, {"origin": origin},
            [root["id"]], ref.next_clock(root["clock"]["ms"] + 1, [root["clock"]], "n_luis_web"))
        event["id"] = ref.compute_id(event)
        event["signature"] = SoftAuthenticator("k_luis_passkey").signature_for(
            event["id"], "k_luis_passkey")
        return event

    for name, origin in (("origin_with_path", "https://app.agatha.example/sign"),
                         ("origin_with_uppercase_host", "https://App.agatha.example")):
        add(name, known_root, origin_added(origin), "invalid",
            "data invalid: origin: must be http:// or https://, a lowercase host and an "
            "optional port")

    # An RP ID is a lowercase domain name (section 6, "Team RP IDs").
    def rp_id_added(rp_id: str) -> dict:
        event = base_event(
            "team.rp_id_added", {"kind": "person", "person": "p_luis"}, {"rp_id": rp_id},
            [root["id"]], ref.next_clock(root["clock"]["ms"] + 1, [root["clock"]], "n_luis_web"))
        event["id"] = ref.compute_id(event)
        event["signature"] = SoftAuthenticator("k_luis_passkey").signature_for(
            event["id"], "k_luis_passkey")
        return event

    for name, rp_id in (("rp_id_with_scheme", "https://agatha.example"),
                        ("rp_id_with_port", "agatha.example:443"),
                        ("rp_id_uppercase", "Agatha.example"),
                        ("rp_id_single_label", "localhost")):
        add(name, known_root, rp_id_added(rp_id), "invalid",
            "data invalid: rp_id: must be a lowercase domain name with at least two labels, "
            "no scheme or port")

    # Organizations and projects (section 6): organization ids, project events, a
    # project's repos and the event a replica names.
    def by_person(type_: str, data: dict, team: str = TEAM, parents=None) -> dict:
        parents = [root["id"]] if parents is None else parents
        clocks = [root["clock"]] if parents else []
        event = base_event(type_, {"kind": "person", "person": "p_luis"}, data, parents,
                           ref.next_clock(root["clock"]["ms"] + 1, clocks, "n_luis_web"))
        event["team"] = team
        event["id"] = ref.compute_id(event)
        event["signature"] = SoftAuthenticator("k_luis_passkey").signature_for(
            event["id"], "k_luis_passkey")
        return event

    other_org_event = "sha256:" + "4" * 64
    organization_form = "must be org_ followed by lowercase letters, digits, _ or -"
    add("organization_created_in_a_team_id", [],
        by_person("organization.created", {
            "name": "Acme", "webauthn_origins": ["http://localhost:7340"],
            "initial_key": {"key": "k_luis_passkey", "public_key": "AAAA"}}, parents=[]),
        "invalid", "envelope invalid: team: " + organization_form)
    add("organization_set_malformed_organization", known_root,
        by_person("team.organization_set", {"organization": "Acme",
                                            "project_event": other_org_event}),
        "invalid", "data invalid: organization: " + organization_form)
    add("organization_set_project_event_not_an_id", known_root,
        by_person("team.organization_set", {"organization": "org_acme",
                                            "project_event": "project 1"}),
        "invalid", "data invalid: project_event: must be an event id")
    add("project_repos_not_sorted", known_root,
        by_person("project.created", {"project": "tm_payments", "name": "Payments",
                                      "repos": ["github.com/org/web", "github.com/org/api"],
                                      "log": "payments-log"}),
        "invalid", "data invalid: repos: must be sorted and without repeats")
    add("project_without_repos", known_root,
        by_person("project.created", {"project": "tm_payments", "name": "Payments",
                                      "repos": [], "log": "payments-log"}),
        "invalid", "data invalid: repos: must be a non-empty list of repos")
    add("replica_with_another_field", known_root,
        by_person("person.added", {"person": "p_ana", "name": "Ana", "replicates": {
            "organization": "org_acme", "event": other_org_event, "project": "tm_payments"}}),
        "invalid", "data invalid: replicates: must be an object with exactly organization "
        "and event")
    add("replica_of_a_malformed_event_id", known_root,
        by_person("role.granted", {"person": "p_ana", "role": "dev", "scope": "team",
                                   "replicates": {"organization": "org_acme",
                                                  "event": "sha256:abc"}}),
        "invalid", "data invalid: replicates: event must be an event id")

    # Rules carried by a decision: the fields of a known kind are checked, an unknown
    # kind is not; `data.rule` or rules on alternatives, never both (section 8, "Rules").
    def proposal(rule=None, alternatives=("enforce", "allow")) -> dict:
        data = {"subject": "Core stays independent of the node",
                "alternatives": list(alternatives), "recommended": 0, "scope": "team",
                "anchors": []}
        if rule is not None:
            data["rule"] = rule
        return ref.sign_ed25519(base_event(
            "decision.proposed", AGENT, data, [root["id"]],
            ref.next_clock(root["clock"]["ms"], [root["clock"]], "n_luis_mac")),
            sk_mac, "k_luis_mac")

    not_depend = {"kind": "must_not_depend", "from": "core/**", "to": "node/**"}
    layers = {"kind": "layers", "order": ["web/**", "node/**", "core/**"]}
    add("decision_with_rule", known_root, proposal(not_depend), "valid")
    add("decision_with_unknown_rule_kind", known_root,
        proposal({"kind": "coverage", "minimum": "80%"}), "valid")
    add("decision_with_rules_on_alternatives", known_root, proposal(alternatives=[
        {"id": "strict", "title": "Core never imports the node", "rule": not_depend},
        {"id": "layers", "title": "Layers", "rule": layers},
        {"id": "none", "title": "No rule"}]), "valid")
    add("decision_with_malformed_rule", known_root,
        proposal({"kind": "must_not_depend", "from": "core/**"}), "invalid",
        "data invalid: rule: to is missing")
    add("decision_with_malformed_threshold", known_root,
        proposal({"kind": "threshold", "source": "semgrep", "metric": "error", "op": "=<",
                  "value": 0}), "invalid",
        "data invalid: rule: op must be one of <, <=, ==, !=, >=, >")
    add("alternative_with_malformed_rule", known_root, proposal(alternatives=[
        "allow", {"id": "layers", "title": "Layers", "rule": {"kind": "layers", "order": []}}]),
        "invalid",
        "data invalid: alternatives.1.rule: order must be a non-empty list of non-empty strings")
    add("decision_with_both_rule_forms", known_root, proposal(not_depend, alternatives=[
        "allow", {"id": "layers", "title": "Layers", "rule": layers}]), "invalid",
        "data invalid: alternatives.1.rule: not with data.rule, the rule of every alternative")

    # A return names the decision it goes back to by its event id, and the merge commits
    # it reverts as `commit` anchors (section 6, "Returns"); what it names is checked by
    # authority (section 9, "References").
    def return_to(target) -> dict:
        data = {"subject": "Return to the database decision",
                "alternatives": ["Revert the merge after its point"], "recommended": 0,
                "scope": "team", "returns_to": target,
                "anchors": [{"kind": "commit", "repo": "github.com/org/api", "sha": "e" * 40},
                            {"kind": "pr", "repo": "github.com/org/api", "number": 482}]}
        return ref.sign_ed25519(base_event(
            "decision.proposed", AGENT, data, [root["id"]],
            ref.next_clock(root["clock"]["ms"], [root["clock"]], "n_luis_mac")),
            sk_mac, "k_luis_mac")

    add("decision_returning_to_a_decision", known_root, return_to("sha256:" + "3" * 64),
        "valid")
    add("decision_returning_to_a_malformed_id", known_root, return_to("sha256:3333"),
        "invalid", "data invalid: returns_to: must be an event id")

    # Requires_evidence may name a workflow; threshold reads `new.<level>` of new_counts.
    green_ci = {"kind": "requires_evidence", "evidence_kind": "ci", "result": "success"}
    add("decision_with_workflow_rule", known_root, proposal({**green_ci, "workflow": "CI"}),
        "valid")
    add("decision_with_malformed_workflow", known_root, proposal({**green_ci, "workflow": ""}),
        "invalid", "data invalid: rule: workflow must be a non-empty string")
    add("decision_with_new_errors_threshold", known_root,
        proposal({"kind": "threshold", "source": "semgrep", "metric": "new.error", "op": "==",
                  "value": 0}), "valid")

    # `line` on file and symbol anchors is an integer of at least 1 (section 7).
    def anchored(type_, data) -> dict:
        return ref.sign_ed25519(base_event(
            type_, AGENT, data, [root["id"]],
            ref.next_clock(root["clock"]["ms"], [root["clock"]], "n_luis_mac")),
            sk_mac, "k_luis_mac")

    file_at = {"kind": "file", "repo": "github.com/org/api", "path": "app/handlers.py",
               "commit": "c" * 40}
    symbol_at = {"kind": "symbol", "repo": "github.com/org/api",
                 "symbol": "scip-python python api 1.0 app/handlers/run().", "commit": "c" * 40}
    add("anchors_with_lines", known_root, anchored("signal.raised", {
        "severity": 1, "reason": "Shell call in a handler",
        "anchors": [dict(file_at, line=16), dict(symbol_at, line=3)]}), "valid")
    add("file_anchor_with_line_zero", known_root, anchored("signal.raised", {
        "severity": 1, "reason": "Shell call in a handler", "anchors": [dict(file_at, line=0)]}),
        "invalid", "data invalid: anchors.0: line must be an integer of at least 1")
    add("evidence_ref_with_line_zero", known_root, anchored("evidence.recorded", {
        "kind": "review", "result": "changes requested",
        "refs": [file_at, dict(symbol_at, line=0)]}),
        "invalid", "data invalid: refs.1: line must be an integer of at least 1")

    # A merge MAY carry `merged_at`, the forge's merge time, and `changed_files` with
    # file anchors at its merge commit; a review from a forge carries `reviewer`
    # (section 6, "Merge time", "Merge files" and "Review evidence").
    github = {"kind": "system", "node": "n_ci", "source": "github"}

    def observed(type_, data) -> dict:
        return ref.sign_ed25519(base_event(
            type_, github, data, [root["id"]],
            ref.next_clock(root["clock"]["ms"], [root["clock"]], "n_ci")), sk_ci, "k_ci")

    pr_482 = {"kind": "pr", "repo": "github.com/org/api", "number": 482}
    head = {"kind": "commit", "repo": "github.com/org/api", "sha": "d" * 40}
    merged = {"kind": "pr_merged", "repo": "github.com/org/api", "ref": 482,
              "anchors": [pr_482, head], "merge_commit": "e" * 40}
    add("merge_with_merged_at", known_root,
        observed("delivery.observed", {**merged, "merged_at": "2026-10-26T10:04:00Z"}), "valid")
    add("merge_with_merged_at_of_another_form", known_root,
        observed("delivery.observed", {**merged, "merged_at": "2026-10-26T10:04:00+00:00"}),
        "invalid", "data invalid: merged_at: must be a UTC time YYYY-MM-DDTHH:MM:SSZ")
    add("merge_with_impossible_merged_at", known_root,
        observed("delivery.observed", {**merged, "merged_at": "2026-02-29T10:04:00Z"}),
        "invalid", "data invalid: merged_at: must be a UTC time YYYY-MM-DDTHH:MM:SSZ")
    merge_file = {"kind": "file", "repo": "github.com/org/api", "commit": "e" * 40}
    with_files = {**merged, "anchors": [*merged["anchors"], dict(merge_file, path="app/a.py"),
                                        dict(merge_file, path="app/b.py")]}
    add("merge_with_changed_files", known_root,
        observed("delivery.observed", {**with_files, "changed_files": 3}), "valid")
    add("merge_with_negative_changed_files", known_root,
        observed("delivery.observed", {**with_files, "changed_files": -1}),
        "invalid", "data invalid: changed_files: must be an integer of at least 0")
    add("merge_with_changed_files_not_an_integer", known_root,
        observed("delivery.observed", {**with_files, "changed_files": "2"}),
        "invalid", "data invalid: changed_files: must be an integer of at least 0")
    review = {"kind": "review", "result": "approved", "refs": [pr_482, head],
              "repo": "github.com/org/api", "ref": "482/80"}
    add("review_with_reviewer", known_root,
        observed("evidence.recorded", {**review, "reviewer": "octocat"}), "valid")
    add("review_with_empty_reviewer", known_root,
        observed("evidence.recorded", {**review, "reviewer": ""}),
        "invalid", "data invalid: reviewer: must be a non-empty string")

    # Connectors propose tasks naming their tracker item; `implements` is a sorted list
    # of event ids; `task.updated` changes only `title` and `implements` (section 6,
    # "Tasks").
    connector = {"kind": "system", "node": "n_ci", "source": "shortcut"}
    story = {"kind": "tracker", "system": "shortcut", "type": "story", "id": 123}
    decisions = ["sha256:" + "3" * 64, "sha256:" + "4" * 64]

    def task_event(type_, actor, data) -> dict:
        signer = (sk_ci, "k_ci") if actor["kind"] == "system" else (sk_mac, "k_luis_mac")
        return ref.sign_ed25519(base_event(
            type_, actor, data, [root["id"]],
            ref.next_clock(root["clock"]["ms"], [root["clock"]], actor.get("node", "n_luis_mac"))),
            *signer)

    proposed = {"initiative": "sha256:" + "1" * 64, "title": "Retry failed charges"}
    add("system_task_proposal", known_root, task_event("task.proposed", connector, {
        **proposed, "implements": decisions, "anchors": [story]}), "valid")
    add("task_proposal_implements_not_sorted", known_root, task_event("task.proposed", AGENT, {
        **proposed, "implements": decisions[::-1]}), "invalid",
        "data invalid: implements: must be sorted and without repeats")

    def task_update(changes, actor=connector) -> dict:
        return task_event("task.updated", actor,
                          {"task": root["id"], "changes": changes, "anchors": [story]})

    add("task_updated_by_system", known_root, task_update({"title": "Retry charges"}), "valid")
    add("task_updated_brief_only", known_root, task_update({}), "valid")
    add("task_updated_unknown_change", known_root, task_update({"priority": 1}), "invalid",
        "data invalid: changes: unknown field priority")
    add("task_updated_empty_title", known_root, task_update({"title": ""}), "invalid",
        "data invalid: changes: title must be a non-empty string")
    add("task_updated_implements_not_a_list", known_root,
        task_update({"implements": decisions[0]}), "invalid",
        "data invalid: changes: implements must be a list of event ids")
    add("agent_cannot_update_task", known_root, task_update({}, actor=AGENT), "invalid",
        "actor kind agent not allowed for task.updated")

    # A node proposes a person's queue with the basis it computed it on; tasks are not
    # repeated (section 6, "Queues"). Only persons confirm it or dismiss a proposal.
    planner = {"kind": "system", "node": "n_ci", "source": "agatha"}
    tasks = ["sha256:" + "5" * 64, "sha256:" + "6" * 64]
    heads = sorted([a["id"], root["id"]])

    def queue_proposal(**changes) -> dict:
        data = {"person": "p_ana", "tasks": tasks,
                "basis": {"algorithm": "queue/1", "events": [root["id"]]}, **changes}
        return task_event("queue.proposed", planner, data)

    add("queue_proposal", known_root, queue_proposal(), "valid")
    add("queue_proposal_without_tasks", known_root, queue_proposal(tasks=[]), "valid")
    add("queue_proposal_repeats_a_task", known_root, queue_proposal(tasks=[*tasks, tasks[0]]),
        "invalid", "data invalid: tasks: must be without repeats")
    add("queue_proposal_basis_without_algorithm", known_root,
        queue_proposal(basis={"rule": "priority"}), "invalid",
        "data invalid: basis: algorithm must be a non-empty string")
    add("queue_proposal_basis_without_events", known_root,
        queue_proposal(basis={"algorithm": "queue/1", "events": []}), "invalid",
        "data invalid: basis: events must be a non-empty list of event ids")
    add("queue_proposal_basis_not_sorted", known_root,
        queue_proposal(basis={"algorithm": "queue/1", "events": heads[::-1]}), "invalid",
        "data invalid: basis: events must be sorted and without repeats")
    confirmation = base_event(
        "queue.confirmed", {"kind": "person", "person": "p_luis"},
        {"proposal": "sha256:" + "7" * 64, "tasks": [tasks[1], tasks[1]]}, [root["id"]],
        ref.next_clock(root["clock"]["ms"] + 2, [root["clock"]], "n_luis_web"))
    confirmation["id"] = ref.compute_id(confirmation)
    confirmation["signature"] = SoftAuthenticator("k_luis_passkey").signature_for(
        confirmation["id"], "k_luis_passkey")
    add("queue_confirmation_repeats_a_task", known_root, confirmation, "invalid",
        "data invalid: tasks: must be without repeats")
    add("agent_cannot_dismiss_proposal", known_root, task_event(
        "proposal.dismissed", AGENT, {"proposal": "sha256:" + "7" * 64}), "invalid",
        "actor kind agent not allowed for proposal.dismissed")

    # A confirmation or a dismissal names one proposal, or lists 2 to 256 of them,
    # sorted and without repeats; never both fields, never neither (section 6, "Lists
    # of proposals").
    listed = ["sha256:" + digit * 64 for digit in "89ab"]

    def by_luis(type_: str, data: dict, step: int) -> dict:
        event = base_event(type_, {"kind": "person", "person": "p_luis"}, data, [root["id"]],
                           ref.next_clock(root["clock"]["ms"] + step, [root["clock"]], "n_luis_web"))
        event["id"] = ref.compute_id(event)
        event["signature"] = SoftAuthenticator("k_luis_passkey").signature_for(
            event["id"], "k_luis_passkey")
        return event

    # Well formed: past step 3, they wait for their parents (presence keys are checked by
    # webauthn.json and the projection vectors).
    add("dependency_confirmation_of_a_list", [],
        by_luis("dependency.confirmed", {"proposals": listed}, 3), "pending",
        "waiting for parents")
    add("dismissal_of_a_list", [],
        by_luis("proposal.dismissed", {"proposals": listed[:2]}, 3), "pending",
        "waiting for parents")
    add("proposal_list_not_sorted", known_root,
        by_luis("dependency.confirmed", {"proposals": listed[::-1]}, 3), "invalid",
        "data invalid: proposals: must be sorted and without repeats")
    add("proposal_list_repeats_an_id", known_root,
        by_luis("proposal.dismissed", {"proposals": [listed[0], *listed]}, 3), "invalid",
        "data invalid: proposals: must be sorted and without repeats")
    add("proposal_list_of_one", known_root,
        by_luis("dependency.confirmed", {"proposals": listed[:1]}, 3), "invalid",
        "data invalid: proposals: must hold 2 to 256 event ids")
    many = sorted(ref.compute_id({"n": n}) for n in range(257))
    add("proposal_list_of_257", known_root,
        by_luis("dependency.confirmed", {"proposals": many}, 3), "invalid",
        "data invalid: proposals: must hold 2 to 256 event ids")
    add("proposal_list_not_of_ids", known_root,
        by_luis("proposal.dismissed", {"proposals": [listed[0], "T-12"]}, 3), "invalid",
        "data invalid: proposals: must be a list of event ids")
    add("proposal_and_proposals", known_root,
        by_luis("dependency.confirmed", {"proposal": listed[0], "proposals": listed[1:]}, 3),
        "invalid", "data invalid: proposal: only one of proposal, proposals")
    add("neither_proposal_nor_proposals", known_root,
        by_luis("proposal.dismissed", {}, 3), "invalid", "data missing proposal")

    write("structural.json", {"keys": keys_table(), "events": [*events, registration],
                              "scenarios": scenarios})
    return scenarios


def ordering(events):
    expected = ref.order(events)
    rng = random.Random(20261021)
    inputs = []
    for _ in range(6):
        shuffled = [e["id"] for e in events]
        rng.shuffle(shuffled)
        inputs.append(shuffled)
    write("ordering.json", {"events": events, "input_orders": inputs, "expected_order": expected})
    return expected


def clocks():
    cases = [
        {"wall_ms": 1000, "parents": [], "expected": {"ms": 1000, "c": 0}},
        {"wall_ms": 1000, "parents": [{"ms": 900, "c": 4}], "expected": {"ms": 1000, "c": 0}},
        {"wall_ms": 1000, "parents": [{"ms": 1000, "c": 2}], "expected": {"ms": 1000, "c": 3}},
        {"wall_ms": 800, "parents": [{"ms": 1000, "c": 2}], "expected": {"ms": 1000, "c": 3}},
        {"wall_ms": 800, "parents": [{"ms": 1000, "c": 2}, {"ms": 1000, "c": 7}, {"ms": 950, "c": 9}],
         "expected": {"ms": 1000, "c": 8}},
    ]
    for case in cases:
        got = ref.next_clock(case["wall_ms"], case["parents"], "n")
        assert {"ms": got["ms"], "c": got["c"]} == case["expected"], case
    write("clock.json", {"cases": cases})


def content():
    """Separable content: a blob, a wrapped scope key and its signed wrap record."""
    scope = "sha256:" + "1" * 64
    key_scope = ref.KEY_SCOPE_PREFIX + seed("key_scope").hex()[:32]
    scope_key = seed("scope-key:" + key_scope)
    plaintext = {"kind": "session.summary",
                 "text": "Cobro con reintento: añadí backoff; descartado el reintento inmediato."}
    nonce = seed("nonce:summary")[:ref.NONCE_LENGTH]
    blob, fields = ref.encrypt_content(scope_key, TEAM, key_scope, plaintext, nonce)
    assert ref.decrypt_content(scope_key, TEAM, fields, blob) == plaintext
    tampered = bytearray(blob)
    tampered[-1] ^= 1
    other_scope = ref.KEY_SCOPE_PREFIX + "f" * 32

    recipient = "k_ana_mac_x25519"
    sk_r, pk_r = x25519_keypair(recipient)
    ephemeral, _ = x25519_keypair("ephemeral:" + recipient)
    info = ref.wrap_info(TEAM, scope, key_scope, recipient)
    wrapped = ref.hpke_seal(pk_r, info, scope_key, ephemeral)
    assert ref.hpke_open(sk_r, info, wrapped) == scope_key
    sk_mac, pk_mac = keypair("node:n_luis_mac")
    record = ref.sign_wrap_record({
        "format": ref.FORMAT, "team": TEAM, "key_scope": key_scope, "scope": scope,
        "recipient": recipient, "wrapped": ref.b64url(wrapped)}, sk_mac, "k_luis_mac")
    moved = dict(record, recipient="k_luis_mac_x25519")
    write("content.json", {
        "description": "Separable content (SPEC sections 3 and 10). Blobs: AES-256-GCM, "
                       "blob = nonce || ciphertext || tag, AAD = 'agatha/v0:content:<team>:<key_scope>'. "
                       "Scope keys: HPKE base mode, DHKEM(X25519, HKDF-SHA256), HKDF-SHA256, "
                       "AES-256-GCM, info = 'agatha/v0:scope-key:<team>:<scope>:<key_scope>:<recipient>'. "
                       "Wrap records: ed25519 over 'agatha/v0:wrap:sha256:' + hex(SHA-256(canonical body)).",
        "team": TEAM,
        "scope": scope,
        "key_scope": key_scope,
        "scope_key_hex": scope_key.hex(),
        "blob": {
            "plaintext": plaintext,
            "plaintext_canonical": ref.canonical_bytes(plaintext).decode("utf-8"),
            "nonce_hex": nonce.hex(),
            "aad": ref.content_aad(TEAM, key_scope).decode("utf-8"),
            "blob_hex": blob.hex(),
            "content": fields,
            "path": ref.blob_path(key_scope, fields["hash"]),
        },
        "blob_invalid": [
            {"name": "tampered_blob", "blob_hex": bytes(tampered).hex(), "content": fields,
             "error": "hash"},
            {"name": "tampered_blob_with_its_hash", "blob_hex": bytes(tampered).hex(),
             "content": dict(fields, hash=ref.blob_hash(bytes(tampered))), "error": "tag"},
            {"name": "blob_of_another_key_scope", "blob_hex": blob.hex(),
             "content": dict(fields, key_scope=other_scope), "error": "tag"},
            {"name": "unknown_cipher", "blob_hex": blob.hex(),
             "content": dict(fields, cipher="chacha20-poly1305"), "error": "cipher"},
        ],
        "wrap": {
            "recipient": recipient,
            "recipient_private_hex": seed("x25519:" + recipient).hex(),
            "recipient_public_hex": pk_r.hex(),
            "ephemeral_private_hex": seed("x25519:ephemeral:" + recipient).hex(),
            "info": info.decode("utf-8"),
            "wrapped_b64url": ref.b64url(wrapped),
            "signer": {"key": "k_luis_mac", "public_key_hex": pk_mac.hex()},
            "record": record,
            "message": ref.wrap_message(record).decode("utf-8"),
            "path": ref.wrap_path(key_scope, recipient),
        },
        "wrap_invalid": [
            {"name": "record_moved_to_another_recipient", "record": moved,
             "info": ref.wrap_info(TEAM, scope, key_scope, moved["recipient"]).decode("utf-8")},
        ],
    })


def paths(events):
    write("paths.json", {"cases": [{"id": e["id"], "path": ref.event_path(e["id"])} for e in events]})


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    canonicalization()
    signing()
    evs = chain()
    structural(evs)
    ordering(evs)
    clocks()
    paths(evs)
    content()
    print("vectors written to", OUT)
