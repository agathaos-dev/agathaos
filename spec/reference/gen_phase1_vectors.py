"""Generate the phase 1 vectors: spec/vectors/webauthn.json, webauthn_batch.json and
spec/vectors/projection/*.json.

Run: python spec/reference/gen_phase1_vectors.py

Events are signed by log_builder (reference ids and ed25519, software WebAuthn
authenticator with RFC 6979 nonces); output is byte-reproducible. The expected
results are written by hand below from the scenario's meaning, not computed by
agatha_core, so the vectors test core.

Projection vector format (one file per scenario):
  events       signed events, in emission order (any arrival order must give the same state)
  checkpoints  [{"until": <event id>, "expect": {...}}]: state using events up to that id
               in canonical order
  expect       expected final state
  evaluations  optional: [{"gate", "target", "scanned"?, "evidence"?, "expect"}], the
               evaluation of the gate's evidence rules on the target against the final state
               (spec appendix A, "Rules"): expect is {rule_versions, evidence, result,
               violations}, compared whole; scanned are scanner violations added as given;
               evidence, when given, is the evidence a re-run may read
  reproductions optional: [{"proposal", "tasks", "reproduced"}]: projecting the causal
               history of a `queue.proposed`'s `basis.events` gives `tasks` as the queue
               order of its person (spec appendix A, "Queues"), and `reproduced` says
               whether those are the proposal's own tasks
`expect` is a partial state: every key present must match; objects match
recursively, other values (lists included) must be equal, and null means the
key must be absent. Lists of conflicts and invalid_by_authority entries are
sorted by their canonical JSON.

State fields used here (docs/specs/01-core.md, "State"):
  team.{event,created_by}, persons.<person>.added_by, roles.<person>.<scope>,
  tasks.<id>.{state,prs,evidence,title,implements,tracker,brief}, initiatives.<id>.{state,title,brief},
  task_proposals.<id>.{state,task,proposed_by,implements,tracker,content},
  decisions.<id>.{state,choice,superseded_by,pending_by,replaces,content,implemented_by,implementation,
    returns_to,reverted_by},
  queues.<person>.{tasks,confirmed_by}, queue_orders.<person>,
  queue_proposals.<id>.{person,tasks,basis,state,confirmed_by,dismissed_by,replaced_by},
  dependencies.<id>.{state,origin,confirmed_by,dismissed_by}, tasks.<id>.blocked_by,
  task_proposals.<id>.dismissed_by,
  signals.<id>.state, keys.<id>.{person,key_class,node,registered_by,revoked_by},
  sessions.<id>.{state,ended_by,content}, evidence.<id>.{kind,result,task}, gates.<id>.{strict,evaluators},
  gate_results.<gate>.<target>.{result,evaluation}, suppressed_scopes,
  rules.<version>.{rule,scope,origin,in_force,retired_by},
  gates.<id>.{rules,enforces,replaces,replaced_by}, prs.<key>.{evidence,tasks,commits},
  evidence.<id>.{anchors,repo,workflow,source,counts,new,new_counts}, signals.<id>.evaluations,
  conflicts[{kind,subject,events,resolved_by?}] (gate_disputed adds target and signals),
  invalid_by_authority[{event,reason}],
  organization.{id,event,created_by,name,webauthn_origins}, team.{organization,project_event,repos},
  projects.<project>.{event,name,repos,log,state,archived_by}, replicas.<id>.{type,organization,event}.

The webauthn-es256 encodings follow spec section 3; reason codes are the
authority reasons of spec section 9 and the projection conventions of appendix A.
"""

from __future__ import annotations

import contextlib
import hashlib
import itertools
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import agatha_ref as ref  # noqa: E402
from log_builder import LogBuilder, node_public_b64url  # noqa: E402
from soft_webauthn import FLAG_BE, FLAG_BS, FLAG_UP, FLAG_UV, SoftAuthenticator, b64url  # noqa: E402
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey  # noqa: E402

OUT = Path(__file__).resolve().parent.parent / "vectors"
API = "github.com/org/api"
WEB = "github.com/org/web"


def write(path: Path, payload) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    path.write_text(text, encoding="utf-8")


def sha(text: str) -> str:
    return hashlib.sha1(text.encode()).hexdigest()


def sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def sorted_entries(entries: list[dict]) -> list[dict]:
    return sorted(entries, key=lambda e: json.dumps(e, sort_keys=True, separators=(",", ":")))


def conflict(kind: str, subject: str, events: list[str], resolved_by: str | None = None) -> dict:
    out = {"kind": kind, "subject": subject, "events": sorted(events)}
    if resolved_by is not None:
        out["resolved_by"] = resolved_by
    return out


def last_in_order(log: LogBuilder, ids: list[str]) -> str:
    positions = {i: n for n, i in enumerate(ref.order(log.events))}
    return max(ids, key=positions.__getitem__)


# --------------------------------------------------------------------------
# WebAuthn
# --------------------------------------------------------------------------


RELATED = "https://other.agatha.example"  # an origin of the team on another host


def webauthn() -> None:
    log = LogBuilder()
    key = log.new_authenticator("p_luis")
    auth = log.authenticators[key]
    base = {"format": ref.FORMAT, "team": log.team, "type": "decision.signed",
            "actor": {"kind": "person", "person": "p_luis"},
            "clock": {"ms": 1792569600000, "c": 0, "node": "n_luis_web"},
            "parents": [], "data": {"proposal": "sha256:" + "3" * 64, "choice": 0}}
    event_id = ref.compute_id(base)
    other_id = ref.compute_id(dict(base, data={"proposal": "sha256:" + "3" * 64, "choice": 1}))
    cases = []

    def add(name, expected_code, signature_id=event_id, **options):
        event = dict(base, id=event_id, signature=auth.signature_for(signature_id, key, **options))
        cases.append({"name": name, "event": event,
                      "expected_status": "valid" if not expected_code else "invalid",
                      "expected_code": expected_code})

    add("valid", "")
    add("valid_passkey_backed_up", "", flags=FLAG_UP | FLAG_UV | FLAG_BE | FLAG_BS)
    add("missing_uv", "webauthn_user_verified", flags=FLAG_UP)
    add("missing_up", "webauthn_user_present", flags=FLAG_UV)
    add("challenge_of_another_event", "webauthn_challenge", signature_id=other_id)
    add("origin_not_in_team", "webauthn_origin", origin="https://evil.example")
    add("create_instead_of_get", "webauthn_type", type_="webauthn.create")
    add("rp_id_parent_domain", "webauthn_rp_id", origin="https://app.agatha.example",
        rp_id="agatha.example")
    add("cross_origin", "webauthn_cross_origin", cross_origin=True)
    add("backup_state_without_eligibility", "webauthn_backup_state",
        flags=FLAG_UP | FLAG_UV | FLAG_BS)
    # Section 3: an origin of the team signs with a passkey of a team RP ID (a Related
    # Origin Request; clientData names the calling origin, rpIdHash the RP ID).
    add("related_origin_with_team_rp_id", "", origin=RELATED, rp_id="app.agatha.example")
    add("related_origin_rp_id_not_of_team", "webauthn_rp_id", origin=RELATED,
        rp_id="undeclared.agatha.example")
    write(OUT / "webauthn.json", {
        "description": "webauthn-es256 person events from a software authenticator "
                       "(spec/reference/soft_webauthn.py). Check each event with no known "
                       "events, the keys below, the team origins and the team RP IDs.",
        "origins": [log.origin, "https://app.agatha.example", RELATED],
        "rp_ids": ["app.agatha.example"],
        "keys": {key: {"key_class": "presence", "public_key": auth.public_key_b64url(),
                       "public_key_hex": auth.public_key_raw().hex()}},
        "challenge_b64url": b64url(hashlib.sha256(ref.signed_message(event_id)).digest()),
        "cases": cases,
    })


def webauthn_batch() -> None:
    log = LogBuilder()
    key = log.new_authenticator("p_luis")
    auth = log.authenticators[key]
    node_key = "k_luis_mac"
    proposals = itertools.count(1)

    def event(type_: str, data: dict, actor: dict | None = None,
              parents: list[str] | None = None) -> dict:
        out = {"format": ref.FORMAT, "team": log.team, "type": type_,
               "actor": actor or log.person("p_luis"),
               "clock": {"ms": 1792569600000, "c": 0, "node": "n_luis_web"},
               "parents": sorted(parents or []), "data": data}
        out["id"] = ref.compute_id(out)
        return out

    def decision() -> dict:
        return event("decision.signed",
                     {"proposal": "sha256:" + f"{next(proposals):064x}", "choice": 0})

    def signed(events: list[dict], **options) -> dict:
        return auth.batch_signature_for(sorted(e["id"] for e in events), key, **options)

    cases = []

    def add(name: str, ev: dict, signature: dict, expected_code: str,
            known: list[dict] | None = None) -> None:
        case = {"name": name, "event": dict(ev, signature=signature),
                "expected_status": "valid" if not expected_code else "invalid",
                "expected_code": expected_code}
        if known is not None:
            case["known"] = [dict(e, signature=signature) for e in known]
        cases.append(case)

    three = sorted((decision() for _ in range(3)), key=lambda e: e["id"])
    batch = [e["id"] for e in three]
    first, second, last = three
    batch_sig = signed(three)
    add("valid_first_of_three", first, batch_sig, "")
    add("valid_last_of_three", last, batch_sig, "")
    many = sorted((decision() for _ in range(32)), key=lambda e: e["id"])
    add("valid_batch_of_32", many[16], signed(many), "")

    add("id_not_in_batch", first, signed([second, last]), "envelope_invalid")
    add("batch_not_sorted", first, auth.batch_signature_for(batch[::-1], key), "envelope_invalid")
    add("batch_with_repeats", first,
        auth.batch_signature_for([first["id"], first["id"], last["id"]], key), "envelope_invalid")
    add("batch_of_one", first, signed([first]), "envelope_invalid")
    add("batch_of_33", many[16], signed(many + [decision()]), "envelope_invalid")
    single = auth.signature_for(first["id"], key)
    add("batch_on_single_scheme", first, dict(single, batch=batch), "envelope_invalid")
    without_batch = {k: v for k, v in batch_sig.items() if k != "batch"}
    add("no_batch_on_batch_scheme", first, without_batch, "envelope_invalid")

    add("assertion_of_another_batch", first,
        dict(signed([first, second, decision()]), batch=batch), "webauthn_challenge")
    add("single_assertion_relabelled_as_batch", first,
        dict(single, scheme=ref.BATCH_SCHEME, batch=batch), "webauthn_challenge")
    add("batch_assertion_relabelled_as_single", first,
        dict(without_batch, scheme="webauthn-es256"), "webauthn_challenge")

    add("missing_uv", first, signed(three, flags=FLAG_UP), "webauthn_user_verified")
    add("node_key", first, dict(batch_sig, key=node_key), "key_class_mismatch")
    proposal = event("decision.proposed", {
        "subject": "Database for the node", "alternatives": ["postgres", "sqlite"],
        "recommended": 1, "scope": "team", "anchors": []}, log.agent("p_luis"))
    add("agent_actor", proposal, signed([proposal, decision()]), "scheme_not_allowed")
    newcomer = SoftAuthenticator("k_ana_passkey", log.origin)
    excluded = [
        ("team.created", {"name": "Test team", "webauthn_origins": [log.origin],
                          "initial_key": {"key": key, "public_key": auth.public_key_b64url()}}),
        ("person.added", {"person": "p_ana", "name": "Ana"}),
        ("key.registered", {"key": "k_ana_passkey", "key_class": "presence", "person": "p_ana",
                            "public_key": newcomer.public_key_b64url()}),
        ("key.revoked", {"key": "k_ana_passkey"}),
        ("role.granted", {"person": "p_ana", "role": "decider", "scope": "team"}),
        ("role.revoked", {"person": "p_ana", "role": "decider", "scope": "team"}),
        ("team.origin_added", {"origin": "https://app.agatha.example"}),
        ("team.organization_set", {"organization": "org_acme",
                                   "project_event": "sha256:" + "4" * 64}),
        ("organization.created", {"name": "Acme", "webauthn_origins": [log.origin],
                                  "initial_key": {"key": key,
                                                  "public_key": auth.public_key_b64url()}}),
    ]
    # person.added and role.granted join an invitation batch only (decision e8b629c5):
    # beside a decision, a person.added is valid alone (the projection checks the whole
    # batch) and a role.granted that does not reach its person.added is not.
    invitation_codes = {"person.added": "", "role.granted": "batch_shape"}
    for type_, data in excluded:
        access = event(type_, data)
        if type_ == "organization.created":
            access = dict(access, team="org_acme")
            access["id"] = ref.compute_id(access)
        name = ("invitation_" if type_ in invitation_codes else "excluded_") + type_.replace(".", "_")
        add(name + ("_beside_decision" if type_ in invitation_codes else ""), access,
            signed([access, decision()]), invitation_codes.get(type_, "scheme_not_allowed"))

    # Invitation batches (spec section 3, decision e8b629c5): one person.added and that
    # person's role.granted events, chained, signed by an admin with one assertion. Each
    # event is checked with the events of its batch it reaches through parents known.
    def added(person: str, parents: list[str] | None = None) -> dict:
        return event("person.added", {"person": person, "name": person.removeprefix("p_").title()},
                     parents=parents)

    def granted(person: str, role: str, parents: list[str]) -> dict:
        return event("role.granted", {"person": person, "role": role, "scope": "team"},
                     parents=parents)

    ana = added("p_ana")
    ana_dev = granted("p_ana", "dev", [ana["id"]])
    ana_decider = granted("p_ana", "decider", [ana_dev["id"]])
    invitation = signed([ana, ana_dev, ana_decider])
    add("invitation_person_added", ana, invitation, "")
    add("invitation_role_granted", ana_dev, invitation, "", known=[ana])
    add("invitation_second_role_granted", ana_decider, invitation, "", known=[ana, ana_dev])
    bea_dev = granted("p_bea", "dev", [ana["id"]])
    add("invitation_role_granted_of_another_person", bea_dev, signed([ana, bea_dev]),
        "batch_shape", known=[ana])
    bea = added("p_bea")
    both_dev = granted("p_ana", "dev", [ana["id"], bea["id"]])
    add("invitation_beside_two_person_added", both_dev, signed([ana, bea, both_dev]),
        "batch_shape", known=[ana, bea])
    bea_after = added("p_bea", [ana["id"]])
    add("invitation_person_added_after_a_batch_event", bea_after, signed([ana, bea_after]),
        "batch_shape", known=[ana])
    vote = decision()
    beside_vote = granted("p_ana", "dev", [ana["id"], vote["id"]])
    add("invitation_beside_a_decision", beside_vote, signed([ana, vote, beside_vote]),
        "batch_shape", known=[ana, vote])
    other = auth.batch_signature_for(sorted([ana["id"], ana_dev["id"]]), key)
    add("invitation_signed_with_another_assertion", ana_dev,
        auth.batch_signature_for(sorted([ana["id"], ana_dev["id"]]), key), "batch_shape")
    cases[-1]["known"] = [dict(ana, signature=other)]
    revoked = event("role.revoked", {"person": "p_ana", "role": "dev", "scope": "team"},
                    parents=[ana["id"]])
    add("invitation_role_revoked", revoked, signed([ana, revoked]), "scheme_not_allowed")

    # Replicas (catalog batch "replicas", decision 840c1d0e): an admin replicates a
    # person, a passkey and a role into two project logs with one assertion, and a
    # revocation the same way; each event is checked alone in its own log.
    def replica(project: str, type_: str, data: dict, n: int) -> dict:
        copy = event(type_, dict(data, replicates={
            "organization": "org_acme", "event": "sha256:" + f"{n:064x}"}))
        copy = dict(copy, team=project)
        copy["id"] = ref.compute_id(copy)
        return copy

    access_types = [t for t in excluded if t[0] in (
        "person.added", "key.registered", "role.granted", "key.revoked", "role.revoked")]
    replicas = [replica(project, type_, data, n)
                for n, (type_, data) in enumerate(access_types, start=1)
                for project in ("tm_payments", "tm_ledger")]
    granted = [r for r in replicas if r["type"] != "key.revoked" and r["type"] != "role.revoked"]
    two_projects = signed(granted)
    for copy in granted:
        add(f"replica_{copy['type'].replace('.', '_')}_{copy['team']}", copy, two_projects, "")
    revoked = [r for r in replicas if r["type"] in ("key.revoked", "role.revoked")]
    for copy in revoked:
        add(f"replica_{copy['type'].replace('.', '_')}_{copy['team']}", copy, signed(revoked), "")

    write(OUT / "webauthn_batch.json", {
        "description": "webauthn-es256-batch person events from a software authenticator "
                       "(spec/reference/soft_webauthn.py): one assertion over a batch of event "
                       "ids, carried by every event of the batch. Check each event alone, with "
                       "the case's `known` events (none when absent), the keys below and the "
                       "team origins. `batch` is the "
                       "batch of the first cases, with its signed message and challenge.",
        "origins": [log.origin],
        "keys": {
            key: {"key_class": "presence", "public_key": auth.public_key_b64url(),
                  "public_key_hex": auth.public_key_raw().hex()},
            node_key: {"key_class": "node", "public_key": node_public_b64url(node_key),
                       "public_key_hex": ref.b64url_decode(node_public_b64url(node_key)).hex()},
        },
        "batch": batch,
        "batch_message": ref.batch_message(batch).decode("utf-8"),
        "challenge_b64url": b64url(hashlib.sha256(ref.batch_message(batch)).digest()),
        "cases": cases,
    })


# --------------------------------------------------------------------------
# Projection scenarios
# --------------------------------------------------------------------------


def base_team() -> LogBuilder:
    """p_luis creates the team (admin) and holds decider and dev; agent and CI node keys."""
    log = LogBuilder()
    log.create_team("p_luis")
    log.grant("p_luis", "p_luis", "decider")
    log.grant("p_luis", "p_luis", "dev")
    log.register_node_key("p_luis", "k_luis_mac")
    log.register_node_key("p_luis", "k_ci", node="n_ci")
    return log


def initiative(log: LogBuilder, repos: list[str]) -> str:
    return log.emit("initiative.created", log.person("p_luis"),
                    {"title": "Payment retries", "repos": repos, "priority": 1})["id"]


def task(log: LogBuilder, initiative_id: str, title: str) -> str:
    return log.emit("task.created", log.person("p_luis"),
                    {"initiative": initiative_id, "title": title})["id"]


def scenario(name: str, description: str, log: LogBuilder, checkpoints: list[dict],
             expect: dict, evaluations: list[dict] | None = None,
             reproductions: list[dict] | None = None) -> None:
    for item in checkpoints:
        assert item["until"] in log.by_id
    payload = {
        "name": name,
        "description": description,
        "events": log.events,
        "checkpoints": checkpoints,
        "expect": expect,
    }
    if evaluations is not None:
        payload["evaluations"] = evaluations
    if reproductions is not None:
        payload["reproductions"] = reproductions
    write(OUT / "projection" / f"{name}.json", payload)


def basis(log: LogBuilder, events: list[str] | None = None) -> dict:
    """A queue proposal's basis: the log as the node saw it, its heads by default."""
    return {"algorithm": "queue/1", "events": sorted(log.heads() if events is None else events)}


def multi_repo_task_closure() -> None:
    log = base_team()
    init = initiative(log, [API, WEB])
    t = task(log, init, "Retry failed charges")
    session = log.emit("session.started", log.agent("p_luis"), {"task": t, "trace_level": 2})["id"]
    log.emit("delivery.observed", log.system("n_ci"), {
        "kind": "commit", "repo": API, "ref": sha("c1"), "session": session,
        "anchors": [{"kind": "commit", "repo": API, "sha": sha("c1")}]})
    opened_api = log.emit("delivery.observed", log.system("n_ci"), {
        "kind": "pr_opened", "repo": API, "ref": 482,
        "anchors": [{"kind": "pr", "repo": API, "number": 482},
                    {"kind": "commit", "repo": API, "sha": sha("c1")}]})["id"]
    opened_web = log.emit("delivery.observed", log.system("n_ci"), {
        "kind": "pr_opened", "repo": WEB, "ref": 77, "task": t,
        "anchors": [{"kind": "pr", "repo": WEB, "number": 77}]})["id"]
    merged_api = log.emit("delivery.observed", log.system("n_ci"), {
        "kind": "pr_merged", "repo": API, "ref": 482, "merge_commit": sha("m1"),
        "anchors": [{"kind": "pr", "repo": API, "number": 482}]})["id"]
    merged_web = log.emit("delivery.observed", log.system("n_ci"), {
        "kind": "pr_merged", "repo": WEB, "ref": 77, "merge_commit": sha("m2"),
        "anchors": [{"kind": "pr", "repo": WEB, "number": 77}]})["id"]
    deployed_api = log.emit("delivery.observed", log.system("n_ci", "deploy"), {
        "kind": "deployment", "repo": API, "ref": "prod-1",
        "anchors": [{"kind": "commit", "repo": API, "sha": sha("m1")}]})["id"]
    log.emit("delivery.observed", log.system("n_ci", "deploy"), {
        "kind": "deployment", "repo": WEB, "ref": "prod-7",
        "anchors": [{"kind": "commit", "repo": WEB, "sha": sha("m2")}]})
    scenario(
        "multi_repo_task_closure",
        "A task with one PR in each of two repos: linked by commit trailer (session) in api and "
        "by data.task in web. in_progress -> in_review -> done when both merge -> deployed "
        "when both merge commits are deployed. No close gate is configured.",
        log,
        [
            {"until": session, "expect": {"tasks": {t: {"state": "in_progress"}},
                                          "initiatives": {init: {"state": "in_progress"}}}},
            {"until": opened_api, "expect": {"tasks": {t: {"state": "in_review"}}}},
            {"until": opened_web, "expect": {"tasks": {t: {"state": "in_review"}}}},
            {"until": merged_api, "expect": {"tasks": {t: {"state": "in_review"}}}},
            {"until": merged_web, "expect": {"tasks": {t: {"state": "done"}},
                                             "initiatives": {init: {"state": "done"}}}},
            {"until": deployed_api, "expect": {"tasks": {t: {"state": "done"}}}},
        ],
        {"tasks": {t: {"state": "deployed"}}, "initiatives": {init: {"state": "done"}},
         "conflicts": [], "invalid_by_authority": []},
    )


def superseded_decision() -> None:
    log = base_team()
    log.onboard("p_luis", "p_ana", ["decider"])
    log.onboard("p_luis", "p_dev", ["dev"])
    decision = log.emit("decision.proposed", log.agent("p_luis"), {
        "subject": "Database for the node", "alternatives": ["postgres", "sqlite"],
        "recommended": 1, "scope": "team", "anchors": []})["id"]
    signed = log.emit("decision.signed", log.person("p_luis"),
                      {"proposal": decision, "choice": 1})["id"]
    replacement = log.emit("decision.proposed", log.agent("p_luis"), {
        "subject": "Database for the node, shared by several people",
        "alternatives": ["postgres", "sqlite"], "recommended": 0, "scope": "team",
        "anchors": []})["id"]
    by_dev = log.emit("decision.superseded", log.person("p_dev"),
                      {"original": decision, "by": replacement})["id"]
    superseding = log.emit("decision.superseded", log.person("p_ana"),
                           {"original": decision, "by": replacement})["id"]
    log.emit("decision.signed", log.person("p_ana"), {"proposal": replacement, "choice": 0})
    scenario(
        "superseded_decision",
        "A signed decision is superseded by a new decision (data.by) by another decider; the "
        "original signature stays in the log. The original stays in force until the new "
        "decision is signed, then it is superseded and the new one is in force. A "
        "supersession by a person without decider is invalid by authority.",
        log,
        [{"until": signed, "expect": {"decisions": {decision: {
            "state": "signed", "choice": 1, "superseded_by": None, "pending_by": None}}}},
         {"until": superseding, "expect": {"decisions": {
             decision: {"state": "signed", "choice": 1, "pending_by": replacement,
                        "superseded_by": None},
             replacement: {"state": "proposed", "replaces": [decision]}}}}],
        {"decisions": {decision: {"state": "superseded", "choice": 1,
                                  "superseded_by": replacement, "pending_by": None,
                                  "replaces": []},
                       replacement: {"state": "signed", "choice": 0, "replaces": [decision],
                                     "superseded_by": None}},
         "conflicts": [],
         "invalid_by_authority": [{"event": by_dev, "reason": "role_missing"}]},
    )


def supersession_chain() -> None:
    log = base_team()
    log.onboard("p_luis", "p_ana", ["decider"])

    def propose(actor: dict, subject: str) -> str:
        return log.emit("decision.proposed", actor, {
            "subject": subject, "alternatives": ["files", "sqlite"], "recommended": 0,
            "scope": "team", "anchors": []})["id"]

    def sign(who: str, proposal: str, choice: int) -> str:
        return log.emit("decision.signed", log.person(who),
                        {"proposal": proposal, "choice": choice})["id"]

    def supersede(who: str, original: str, by: str) -> str:
        return log.emit("decision.superseded", log.person(who),
                        {"original": original, "by": by})["id"]

    first = propose(log.agent("p_luis"), "Where drafts live")
    sign("p_luis", first, 0)
    second = propose(log.person("p_ana"), "Where drafts live, with several nodes")
    to_second = supersede("p_ana", first, second)
    signed_second = sign("p_luis", second, 1)
    third = propose(log.agent("p_luis"), "Where drafts live, in the hosted mode")
    to_third = supersede("p_luis", second, third)
    sign("p_ana", third, 0)
    again = supersede("p_luis", first, third)
    itself = supersede("p_luis", third, third)
    rejected = propose(log.agent("p_luis"), "Drafts in the browser")
    log.emit("decision.rejected", log.person("p_luis"), {"proposal": rejected})
    by_rejected = supersede("p_luis", third, rejected)
    by_superseded = supersede("p_luis", third, second)
    abandoned = propose(log.agent("p_luis"), "Drafts on a shared drive")
    to_abandoned = supersede("p_luis", third, abandoned)
    log.emit("decision.rejected", log.person("p_ana"), {"proposal": abandoned})
    scenario(
        "supersession_chain",
        "A chain of three decisions: the first is superseded by the second, the second by the "
        "third (each data.by a new decision.proposed, proposed by an agent or a person). Each "
        "stays in force until its replacement is signed. A decision already superseded cannot "
        "be superseded again (decision_closed); data.by cannot be the original, a rejected "
        "decision or a superseded one (invalid_by). A replacement that is rejected never takes "
        "over: the third stays in force, linked to it no longer.",
        log,
        [{"until": to_second, "expect": {"decisions": {
             first: {"state": "signed", "choice": 0, "pending_by": second},
             second: {"state": "proposed", "replaces": [first]}}}},
         {"until": signed_second, "expect": {"decisions": {
             first: {"state": "superseded", "choice": 0, "superseded_by": second,
                     "pending_by": None},
             second: {"state": "signed", "choice": 1, "replaces": [first]}}}},
         {"until": to_third, "expect": {"decisions": {
             first: {"state": "superseded", "superseded_by": second},
             second: {"state": "signed", "choice": 1, "pending_by": third,
                      "superseded_by": None},
             third: {"state": "proposed", "replaces": [second]}}}},
         {"until": to_abandoned, "expect": {"decisions": {
             third: {"state": "signed", "choice": 0, "pending_by": abandoned},
             abandoned: {"state": "proposed", "replaces": [third]}}}}],
        {"decisions": {
            first: {"state": "superseded", "choice": 0, "superseded_by": second,
                    "pending_by": None, "replaces": []},
            second: {"state": "superseded", "choice": 1, "superseded_by": third,
                     "pending_by": None, "replaces": [first]},
            third: {"state": "signed", "choice": 0, "superseded_by": None, "pending_by": None,
                    "replaces": [second]},
            rejected: {"state": "rejected", "replaces": []},
            abandoned: {"state": "rejected", "replaces": []}},
         "conflicts": [],
         "invalid_by_authority": sorted_entries([
             {"event": again, "reason": "decision_closed"},
             {"event": itself, "reason": "invalid_by"},
             {"event": by_rejected, "reason": "invalid_by"},
             {"event": by_superseded, "reason": "invalid_by"}])},
    )


def rejection_conflict_superseded() -> None:
    log = base_team()
    log.onboard("p_luis", "p_ana", ["decider"])

    def propose(subject: str) -> str:
        return log.emit("decision.proposed", log.agent("p_luis"), {
            "subject": subject, "alternatives": ["yes", "no"], "recommended": 0,
            "scope": "team", "anchors": []})["id"]

    decision, both_rejected, rejected = (propose("Adopt SCIP"), propose("Adopt SARIF"),
                                         propose("Adopt LSIF"))
    heads = log.heads()
    signed = log.emit("decision.signed", log.person("p_luis"),
                      {"proposal": decision, "choice": 0}, parents=heads)["id"]
    refused = log.emit("decision.rejected", log.person("p_ana"), {"proposal": decision},
                       parents=heads)["id"]
    rejections = [log.emit("decision.rejected", log.person(who), {"proposal": both_rejected},
                           parents=heads)["id"] for who in ("p_luis", "p_ana")]
    log.emit("decision.rejected", log.person("p_luis"), {"proposal": rejected})
    replacement = propose("Adopt SCIP for Python only")
    resolution = log.emit("decision.superseded", log.person("p_ana"),
                          {"original": decision, "by": replacement})["id"]
    log.emit("decision.signed", log.person("p_luis"), {"proposal": replacement, "choice": 0})
    of_rejections = log.emit("decision.superseded", log.person("p_luis"),
                             {"original": both_rejected, "by": replacement})["id"]
    of_rejected = log.emit("decision.superseded", log.person("p_luis"),
                           {"original": rejected, "by": replacement})["id"]
    conflict_events = [signed, refused]
    scenario(
        "rejection_conflict_superseded",
        "A signature concurrent with a rejection is a conflict; a later supersession that has "
        "both in its causal history resolves it, and the original is superseded once the new "
        "decision is signed. Two concurrent rejections, or a rejection alone, cannot be "
        "superseded (decision_not_signed): that conflict stays open.",
        log,
        [{"until": last_in_order(log, [signed, refused] + rejections), "expect": {
            "decisions": {decision: {"state": "conflicted", "choice": None},
                          both_rejected: {"state": "conflicted"}},
            "conflicts": sorted_entries([
                conflict("decision_concurrent", decision, conflict_events),
                conflict("decision_concurrent", both_rejected, rejections)])}},
         {"until": resolution, "expect": {
             "decisions": {decision: {"state": "signed", "choice": 0,
                                      "pending_by": replacement}},
             "conflicts": sorted_entries([
                 conflict("decision_concurrent", decision, conflict_events,
                          resolved_by=resolution),
                 conflict("decision_concurrent", both_rejected, rejections)])}}],
        {"decisions": {decision: {"state": "superseded", "choice": 0,
                                  "superseded_by": replacement},
                       replacement: {"state": "signed", "replaces": [decision]},
                       both_rejected: {"state": "conflicted"},
                       rejected: {"state": "rejected"}},
         "conflicts": sorted_entries([
             conflict("decision_concurrent", decision, conflict_events, resolved_by=resolution),
             conflict("decision_concurrent", both_rejected, rejections)]),
         "invalid_by_authority": sorted_entries([
             {"event": of_rejections, "reason": "decision_not_signed"},
             {"event": of_rejected, "reason": "decision_not_signed"}])},
    )


def concurrent_queues() -> None:
    log = base_team()
    log.onboard("p_luis", "p_ana", ["dev"])
    init = initiative(log, [API])
    t1 = task(log, init, "Retry failed charges")
    t2 = task(log, init, "Alert on repeated failures")
    proposal = log.emit("queue.proposed", log.system("n_ci", "agatha"),
                        {"person": "p_ana", "tasks": [t1, t2], "basis": basis(log)})
    by_owner = log.emit("queue.confirmed", log.person("p_ana"),
                        {"proposal": proposal["id"], "tasks": [t2, t1]},
                        parents=[proposal["id"]])["id"]
    by_decider = log.emit("queue.confirmed", log.person("p_luis"),
                          {"proposal": proposal["id"], "tasks": [t1, t2]},
                          parents=[proposal["id"]])["id"]
    first_last = last_in_order(log, [by_owner, by_decider])
    tasks_of = {by_owner: [t2, t1], by_decider: [t1, t2]}
    resolution = log.emit("queue.confirmed", log.person("p_ana"),
                          {"proposal": proposal["id"], "tasks": [t1, t2]})["id"]
    scenario(
        "concurrent_queues",
        "The queue owner and a decider confirm the same person's queue concurrently: a "
        "conflict, and the queue is the confirmation last in canonical order. A later "
        "confirmation that saw both resolves the conflict.",
        log,
        [{"until": by_decider if first_last == by_decider else by_owner, "expect": {
            "queues": {"p_ana": {"confirmed_by": first_last, "tasks": tasks_of[first_last]}},
            "conflicts": [conflict("queue_concurrent", "p_ana", [by_owner, by_decider])]}}],
        {"queues": {"p_ana": {"confirmed_by": resolution, "tasks": [t1, t2]}},
         "conflicts": [conflict("queue_concurrent", "p_ana", [by_owner, by_decider],
                                resolved_by=resolution)],
         "invalid_by_authority": []},
    )


def queue_basis() -> None:
    log = base_team()
    log.onboard("p_luis", "p_ana", ["dev"], node_key="k_ana_mac")
    log.onboard("p_luis", "p_eli", [])
    planner = log.system("n_ci", "agatha")
    billing = initiative(log, [API])  # priority 1, raised to 2 below
    search = log.emit("initiative.created", log.person("p_luis"),
                      {"title": "Search", "repos": [WEB], "priority": 1})["id"]
    docs = log.emit("initiative.created", log.person("p_luis"),
                    {"title": "Docs", "repos": [WEB], "priority": "p0"})["id"]
    old = log.emit("initiative.created", log.person("p_luis"),
                   {"title": "Old billing", "repos": [API], "priority": 1})["id"]
    log.emit("initiative.updated", log.person("p_luis"),
             {"initiative": billing, "changes": {"priority": 2}})
    log.grant("p_luis", "p_eli", "dev", search)
    b1 = task(log, billing, "Retry failed charges")
    b2 = task(log, billing, "Alert on repeated failures")
    s1 = task(log, search, "Index charges")
    d1 = task(log, docs, "Document retries")
    s2 = task(log, search, "Search by customer")
    b3 = task(log, billing, "Refund flow")
    o1 = task(log, old, "Old retries")
    s3 = task(log, search, "Search filters")
    d2 = task(log, docs, "Document refunds")
    log.emit("initiative.cancelled", log.person("p_luis"), {"initiative": old})
    # b2 waits for b3 and s2 for b2: b3 unblocks two tasks. s1 -> b1 is only proposed.
    for source, target in [(b2, b3), (s2, b2), (s1, b1)]:
        dependency = log.emit("dependency.proposed", log.agent("p_luis"), {
            "from": source, "to": target, "origin": "declared", "anchors": []})["id"]
        if source != s1:
            log.emit("dependency.confirmed", log.person("p_luis"), {"proposal": dependency})
    log.emit("session.started", log.agent("p_ana"), {"task": d1, "trace_level": 2})
    luis = log.emit("queue.proposed", planner,
                    {"person": "p_luis", "tasks": [s3], "basis": basis(log)})["id"]
    confirmed = log.emit("queue.confirmed", log.person("p_luis"),
                         {"proposal": luis, "tasks": [s3]})["id"]
    frontier = log.heads()
    assert frontier == [confirmed]
    # In p_ana's queue: her task in progress first (d1, though its initiative has a
    # label for a priority); then by priority, 1 (s1) before 2 (b3, b1) before a label
    # (d2); b3 before b1, as it unblocks two tasks; s3 is in p_luis's queue, o1's
    # initiative is cancelled, b2 and s2 are blocked.
    ana = [d1, s1, b3, b1, d2]
    first = log.emit("queue.proposed", planner,
                     {"person": "p_ana", "tasks": ana, "basis": basis(log)})
    # A task created concurrently with the proposal, earlier in canonical order: in the
    # state at the proposal, not in the history of its basis.
    b4 = log.emit("task.created", log.person("p_luis"),
                  {"initiative": billing, "title": "Refund report"}, parents=frontier,
                  wall=first["clock"]["ms"] - 500)["id"]
    # A node that ignored what b3 unblocks: not reproduced by its basis.
    wrong = log.emit("queue.proposed", planner, {
        "person": "p_ana", "tasks": [d1, s1, b1, b3, b4, d2], "basis": basis(log)})["id"]
    first = first["id"]
    later = [d1, s1, b3, b1, b4, d2]
    scenario(
        "queue_basis",
        "The queue algorithm queue/1 per person: their task in progress first, then by "
        "initiative priority (integers ascending, then labels), then by the tasks each "
        "unblocks through confirmed dependencies, then by creation; without tasks of "
        "another person's confirmed queue, of a cancelled initiative or blocked. A "
        "proposal's basis gives its order again, though a concurrent task precedes it "
        "in canonical order; a proposal that ordered otherwise is not reproduced.",
        log,
        [{"until": confirmed, "expect": {"queue_orders": {
            "p_ana": ana, "p_luis": [s1, s3, b3, b1, d2], "p_eli": [s1]}}},
         {"until": first, "expect": {
             "queue_orders": {"p_ana": later},
             "queue_proposals": {first: {"person": "p_ana", "tasks": ana, "state": "proposed",
                                         "basis": {"algorithm": "queue/1", "events": frontier},
                                         "replaced_by": None}}}}],
        {"queue_orders": {"p_ana": later, "p_luis": [s1, s3, b3, b1, b4, d2], "p_eli": [s1]},
         "queues": {"p_luis": {"proposal": luis, "tasks": [s3], "confirmed_by": confirmed}},
         "queue_proposals": {
             luis: {"state": "confirmed", "confirmed_by": confirmed},
             first: {"state": "proposed", "replaced_by": wrong},
             wrong: {"state": "proposed", "replaced_by": None,
                     "basis": {"algorithm": "queue/1", "events": sorted([first, b4])}}},
         "tasks": {b2: {"state": "blocked", "blocked_by": [b3]},
                   s2: {"state": "blocked", "blocked_by": [b2]},
                   d1: {"state": "in_progress"}, o1: {"state": "open"}},
         "initiatives": {old: {"state": "cancelled"}},
         "conflicts": [], "invalid_by_authority": []},
        reproductions=[{"proposal": first, "tasks": ana, "reproduced": True},
                       {"proposal": wrong, "tasks": later, "reproduced": False}],
    )


def queue_confirmations() -> None:
    log = base_team()
    log.onboard("p_luis", "p_ana", ["dev"])
    log.onboard("p_luis", "p_eli", ["dev"])
    planner = log.system("n_ci", "agatha")
    init = initiative(log, [API])
    t1 = task(log, init, "Retry failed charges")
    t2 = task(log, init, "Alert on repeated failures")
    before = log.heads()
    signal = log.emit("signal.raised", log.agent("p_luis"),
                      {"severity": 1, "reason": "Charges fail twice", "anchors": []})["id"]
    t3 = task(log, init, "Refund flow")
    # A basis names events of the proposal's causal history.
    unseen = log.emit("queue.proposed", planner,
                      {"person": "p_ana", "tasks": [t1], "basis": basis(log, [signal])},
                      parents=before)["id"]
    first = log.emit("queue.proposed", planner,
                     {"person": "p_ana", "tasks": [t1, t2], "basis": basis(log)})["id"]
    by_other = log.emit("queue.confirmed", log.person("p_eli"),
                        {"proposal": first, "tasks": [t2, t1]})["id"]
    other_task = log.emit("queue.confirmed", log.person("p_ana"),
                          {"proposal": first, "tasks": [t2, t3]})["id"]
    fewer = log.emit("queue.confirmed", log.person("p_ana"),
                     {"proposal": first, "tasks": [t1]})["id"]
    reordered = log.emit("queue.confirmed", log.person("p_ana"),
                         {"proposal": first, "tasks": [t2, t1]})["id"]
    second = log.emit("queue.proposed", planner,
                      {"person": "p_ana", "tasks": [t1, t2, t3], "basis": basis(log)})["id"]
    dismissed = log.emit("proposal.dismissed", log.person("p_ana"), {"proposal": second})["id"]
    again = log.emit("proposal.dismissed", log.person("p_ana"), {"proposal": second})["id"]
    by_decider = log.emit("queue.confirmed", log.person("p_luis"),
                          {"proposal": second, "tasks": [t3, t1, t2]})["id"]
    confirmed_one = log.emit("proposal.dismissed", log.person("p_ana"), {"proposal": first})["id"]
    empty = log.emit("queue.proposed", planner,
                     {"person": "p_eli", "tasks": [], "basis": basis(log)})["id"]
    scenario(
        "queue_confirmations",
        "A queue is confirmed by its person or a team decider, with exactly the "
        "proposal's tasks in any order; a basis names events of the proposal's causal "
        "history. A later proposal replaces the earlier ones it saw; a dismissal does "
        "not stop a later confirmation, and a confirmed proposal is not dismissed.",
        log,
        [{"until": reordered, "expect": {
            "queues": {"p_ana": {"proposal": first, "tasks": [t2, t1],
                                 "confirmed_by": reordered}},
            "queue_proposals": {first: {"state": "confirmed", "confirmed_by": reordered,
                                        "replaced_by": None}}}},
         {"until": dismissed, "expect": {"queue_proposals": {second: {
             "state": "dismissed", "dismissed_by": dismissed, "confirmed_by": None}}}}],
        {"queues": {"p_ana": {"proposal": second, "tasks": [t3, t1, t2],
                              "confirmed_by": by_decider}},
         "queue_proposals": {
             first: {"state": "confirmed", "confirmed_by": reordered, "replaced_by": second,
                     "dismissed_by": None},
             second: {"state": "confirmed", "confirmed_by": by_decider,
                      "dismissed_by": dismissed},
             empty: {"person": "p_eli", "tasks": [], "state": "proposed"},
             unseen: None},
         "conflicts": [],
         "invalid_by_authority": sorted_entries([
             {"event": unseen, "reason": "reference_unknown"},
             {"event": by_other, "reason": "role_missing"},
             {"event": other_task, "reason": "invalid_queue"},
             {"event": fewer, "reason": "invalid_queue"},
             {"event": again, "reason": "invalid_transition"},
             {"event": confirmed_one, "reason": "invalid_transition"}])},
    )


def proposal_dismissals() -> None:
    log = base_team()
    log.onboard("p_luis", "p_ana", ["dev"], node_key="k_ana_mac")
    log.onboard("p_luis", "p_eli", ["observer"])
    init = initiative(log, [API])
    t1 = task(log, init, "Retry failed charges")
    t2 = task(log, init, "Alert on repeated failures")
    proposal = log.emit("task.proposed", log.agent("p_ana"),
                        {"initiative": init, "title": "Refund flow"})["id"]
    by_observer = log.emit("proposal.dismissed", log.person("p_eli"),
                           {"proposal": proposal})["id"]
    dismissed = log.emit("proposal.dismissed", log.person("p_ana"), {"proposal": proposal})["id"]
    again = log.emit("proposal.dismissed", log.person("p_luis"), {"proposal": proposal})["id"]
    accepted = log.emit("task.created", log.person("p_luis"), {
        "initiative": init, "title": "Refund flow", "proposal": proposal})["id"]
    declared = log.emit("dependency.proposed", log.agent("p_ana"), {
        "from": t2, "to": t1, "origin": "declared", "anchors": []})["id"]
    by_dev = log.emit("proposal.dismissed", log.person("p_ana"), {"proposal": declared})["id"]
    dropped = log.emit("proposal.dismissed", log.person("p_luis"), {"proposal": declared})["id"]
    confirmed = log.emit("dependency.confirmed", log.person("p_luis"),
                         {"proposal": declared})["id"]
    after = log.emit("proposal.dismissed", log.person("p_luis"), {"proposal": declared})["id"]
    not_a_proposal = log.emit("proposal.dismissed", log.person("p_luis"), {"proposal": t1})["id"]
    shared = {"kind": "file", "repo": API, "path": "app/charges.py", "commit": sha("c1")}
    overlap = log.emit("dependency.proposed", log.system("n_ci", "agatha"), {
        "from": t1, "to": t2, "origin": "code", "anchors": [shared]})["id"]
    log.emit("proposal.dismissed", log.person("p_luis"), {"proposal": overlap})
    scenario(
        "proposal_dismissals",
        "A dismissal takes an open task or dependency proposal out of the inbox, by a dev "
        "of the task proposal's initiative or a decider of the dependency's; a later "
        "acceptance or confirmation still holds, and a closed proposal is not dismissed.",
        log,
        [{"until": dropped, "expect": {
            "task_proposals": {proposal: {"state": "accepted", "task": accepted,
                                          "dismissed_by": dismissed}},
            "dependencies": {declared: {"state": "dismissed", "dismissed_by": dropped}},
            "tasks": {t2: {"state": "open", "blocked_by": None}}}}],
        {"task_proposals": {proposal: {"state": "accepted", "dismissed_by": dismissed}},
         "dependencies": {
             declared: {"state": "confirmed", "confirmed_by": confirmed,
                        "dismissed_by": dropped},
             overlap: {"state": "dismissed", "origin": "code"}},
         "tasks": {t2: {"state": "blocked", "blocked_by": [t1]}, accepted: {"state": "open"}},
         "conflicts": [],
         "invalid_by_authority": sorted_entries([
             {"event": by_observer, "reason": "role_missing"},
             {"event": again, "reason": "invalid_transition"},
             {"event": by_dev, "reason": "role_missing"},
             {"event": after, "reason": "invalid_transition"},
             {"event": not_a_proposal, "reason": "reference_unknown"}])},
    )


def proposal_lists() -> None:
    log = base_team()
    init = initiative(log, [API])
    other = log.emit("initiative.created", log.person("p_luis"),
                     {"title": "Refunds", "repos": [API], "priority": 2})["id"]
    log.onboard("p_luis", "p_ana", ["dev"], node_key="k_ana_mac")
    log.onboard("p_luis", "p_cruz", ["decider"], scope=init)
    a1 = task(log, init, "Retry failed charges")
    a2 = task(log, init, "Alert on repeated failures")
    a3 = task(log, init, "Report retries")
    b1 = task(log, other, "Refund flow")
    b2 = task(log, other, "Refund report")

    def depends(source: str, target: str) -> str:
        return log.emit("dependency.proposed", log.agent("p_ana"), {
            "from": source, "to": target, "origin": "declared", "anchors": []})["id"]

    def listed(type_: str, who: str, *proposals: str, **kw) -> str:
        return log.emit(type_, log.person(who), {"proposals": sorted(proposals)}, **kw)["id"]

    d1, d2, d3 = depends(a2, a1), depends(a3, a1), depends(a3, a2)
    d4, d5, d6 = depends(b2, b1), depends(b1, a1), depends(b2, a1)
    d7, d8 = depends(a2, b1), depends(a3, b2)
    refund = log.emit("task.proposed", log.agent("p_ana"),
                      {"initiative": other, "title": "Refund emails"})["id"]
    # p_cruz decides in the first initiative only: a list with a dependency of the other
    # confirms none of its dependencies.
    by_cruz = listed("dependency.confirmed", "p_cruz", d1, d4)
    first = listed("dependency.confirmed", "p_cruz", d1, d2)
    again = listed("dependency.confirmed", "p_luis", d2, d3)
    not_dependency = listed("dependency.confirmed", "p_luis", d3, a1)
    dismissed = listed("proposal.dismissed", "p_luis", d3, d4, refund)
    with log.emit_batch() as batch:
        back = listed("dependency.confirmed", "p_luis", d3, d4)
        rest = listed("dependency.confirmed", "p_luis", d5, d6)
    assert [e["id"] for e in batch] == [back, rest]
    heads = log.heads()
    left = listed("dependency.confirmed", "p_luis", d7, d8, parents=heads)
    right = listed("dependency.confirmed", "p_cruz", d7, d8, parents=heads)
    scenario(
        "proposal_lists",
        "A confirmation or a dismissal that lists proposals acts on each of them as an "
        "event naming it alone would, and on all or none: a list naming a dependency where "
        "the signer is not a decider, a dependency already confirmed or a task is invalid "
        "and confirms none. A dismissal lists task and dependency proposals together, a "
        "later list confirms dismissed dependencies, two lists are signed with one "
        "assertion, and of two concurrent lists of the same dependencies the later fails.",
        log,
        [{"until": not_dependency, "expect": {
            "dependencies": {d1: {"state": "confirmed", "confirmed_by": first},
                             d2: {"state": "confirmed", "confirmed_by": first},
                             d3: {"state": "proposed", "confirmed_by": None},
                             d4: {"state": "proposed", "confirmed_by": None}},
            "tasks": {a3: {"state": "blocked", "blocked_by": [a1]}}}},
         {"until": dismissed, "expect": {
             "dependencies": {d3: {"state": "dismissed", "dismissed_by": dismissed},
                              d4: {"state": "dismissed", "dismissed_by": dismissed}},
             "task_proposals": {refund: {"state": "dismissed", "dismissed_by": dismissed}}}}],
        {"dependencies": {
            d1: {"state": "confirmed", "confirmed_by": first},
            d2: {"state": "confirmed", "confirmed_by": first},
            d3: {"state": "confirmed", "confirmed_by": back, "dismissed_by": dismissed},
            d4: {"state": "confirmed", "confirmed_by": back, "dismissed_by": dismissed},
            d5: {"state": "confirmed", "confirmed_by": rest},
            d6: {"state": "confirmed", "confirmed_by": rest},
            d7: {"state": "confirmed", "confirmed_by": left},
            d8: {"state": "confirmed", "confirmed_by": left}},
         "task_proposals": {refund: {"state": "dismissed", "dismissed_by": dismissed}},
         "tasks": {a1: {"state": "open", "blocked_by": None},
                   a2: {"state": "blocked", "blocked_by": sorted([a1, b1])},
                   a3: {"state": "blocked", "blocked_by": sorted([a1, a2, b2])},
                   b1: {"state": "blocked", "blocked_by": [a1]},
                   b2: {"state": "blocked", "blocked_by": sorted([a1, b1])}},
         "conflicts": [],
         "invalid_by_authority": sorted_entries([
             {"event": by_cruz, "reason": "role_missing"},
             {"event": again, "reason": "invalid_transition"},
             {"event": not_dependency, "reason": "reference_unknown"},
             {"event": right, "reason": "invalid_transition"}])},
    )


def concurrent_role_revocation() -> None:
    log = base_team()
    log.onboard("p_luis", "p_ana", ["decider"])
    proposals = [log.emit("decision.proposed", log.agent("p_luis"), {
        "subject": subject, "alternatives": ["yes", "no"], "recommended": 0, "scope": "team",
        "anchors": []})["id"] for subject in ("Adopt SCIP", "Adopt SARIF")]
    heads = log.heads()
    revoked = log.revoke("p_luis", "p_ana", "decider", parents=heads)["id"]
    concurrent = log.emit("decision.signed", log.person("p_ana"),
                          {"proposal": proposals[0], "choice": 0}, parents=heads)["id"]
    after = log.emit("decision.signed", log.person("p_ana"),
                     {"proposal": proposals[1], "choice": 0})["id"]
    scenario(
        "concurrent_role_revocation",
        "An admin revokes a decider's role while that decider signs a decision concurrently: "
        "the signature is valid (the role is held in its causal history) and a conflict is "
        "reported. A signature that saw the revocation is invalid by authority.",
        log,
        [],
        {"decisions": {proposals[0]: {"state": "signed", "choice": 0},
                       proposals[1]: {"state": "proposed"}},
         "conflicts": [conflict("role_revoked_concurrently", "p_ana", [revoked, concurrent])],
         "invalid_by_authority": [{"event": after, "reason": "role_missing"}]},
    )


def key_revoked_before_use() -> None:
    log = base_team()
    log.onboard("p_luis", "p_ana", ["dev"])
    log.register_node_key("p_ana", "k_ana_laptop")
    before = log.emit("signal.raised", log.agent("p_ana"),
                      {"severity": 1, "reason": "Flaky test in billing", "anchors": []})["id"]
    heads = log.heads()
    revocation = log.emit("key.revoked", log.person("p_ana"), {"key": "k_ana_laptop"},
                          parents=heads)["id"]
    old = log.emit("signal.raised", log.agent("p_ana"),
                   {"severity": 1, "reason": "Slow build", "anchors": []}, parents=heads)["id"]
    used_after = log.emit("signal.raised", log.agent("p_ana"),
                          {"severity": 3, "reason": "Deploy key leaked", "anchors": []})["id"]
    scenario(
        "key_revoked_before_use",
        "A node key is revoked. Events signed with it before the revocation, or concurrently "
        "(without the revocation in their causal history), stay valid; an event with the "
        "revocation in its causal history is invalid by authority.",
        log,
        [],
        {"keys": {"k_ana_laptop": {"revoked_by": revocation}},
         "signals": {before: {"state": "raised"}, old: {"state": "raised"}, used_after: None},
         "conflicts": [],
         "invalid_by_authority": [{"event": used_after, "reason": "key_revoked"}]},
    )


def suppression_keeps_state() -> None:
    log = base_team()
    ciphertext = b"agatha-test-ciphertext:decision-rationale"
    content = {"hash": "sha256:" + hashlib.sha256(ciphertext).hexdigest(),
               "cipher": "aes-256-gcm", "key_scope": "ks_decision_rationale"}
    decision = log.emit("decision.proposed", log.agent("p_luis"), {
        "subject": "Keep traces for 90 days", "alternatives": ["30d", "90d"], "recommended": 1,
        "scope": "team", "anchors": []}, content=content)["id"]
    signed = log.emit("decision.signed", log.person("p_luis"),
                      {"proposal": decision, "choice": 1})["id"]
    log.emit("content.suppressed", log.person("p_luis"), {"key_scope": "ks_decision_rationale"})
    scenario(
        "suppression_keeps_state",
        "Suppressing the content scope of a signed decision changes no event and no computed "
        "state: the decision stays signed with the same choice; only the content is marked "
        "suppressed.",
        log,
        [{"until": signed, "expect": {
            "decisions": {decision: {"state": "signed", "choice": 1, "content": {
                "hash": content["hash"], "key_scope": "ks_decision_rationale",
                "suppressed": False}}},
            "suppressed_scopes": []}}],
        {"decisions": {decision: {"state": "signed", "choice": 1, "content": {
            "hash": content["hash"], "key_scope": "ks_decision_rationale", "suppressed": True}}},
         "suppressed_scopes": ["ks_decision_rationale"],
         "conflicts": [], "invalid_by_authority": []},
    )


# --------------------------------------------------------------------------
# Authority (spec section 9) and projection conventions (spec appendix A),
# spec questions 0004 and 0005
# --------------------------------------------------------------------------


def team_authority() -> None:
    log = base_team()
    team = log.events[0]["id"]
    heads = log.heads()
    second = log.create_team("p_ana", name="Another team")["id"]
    orphan = log.emit("person.added", log.person("p_ana"), {"person": "p_bob", "name": "Bob"},
                      parents=[second])["id"]
    log.team = "tm_other"
    foreign = log.emit("signal.raised", log.agent("p_luis"),
                       {"severity": 1, "reason": "Posted to the wrong log", "anchors": []},
                       parents=heads)["id"]
    log.team = "tm_test"
    raised = log.emit("signal.raised", log.agent("p_luis"),
                      {"severity": 1, "reason": "Flaky test in billing", "anchors": []},
                      parents=heads)["id"]
    scenario(
        "team_authority",
        "Only the first team.created with empty parents counts; its creator holds admin. A "
        "second one is invalid, an event without the team in its causal history is invalid, "
        "and so is an event carrying another team value.",
        log,
        [],
        {"team": {"event": team, "created_by": "p_luis"},
         "roles": {"p_luis": {"team": ["admin", "decider", "dev"]}, "p_ana": None},
         "persons": {"p_luis": {"added_by": team}, "p_ana": None, "p_bob": None},
         "signals": {raised: {"state": "raised"}, foreign: None},
         "conflicts": [],
         "invalid_by_authority": sorted_entries([
             {"event": second, "reason": "team_exists"},
             {"event": orphan, "reason": "no_team"},
             {"event": foreign, "reason": "wrong_team"}])},
    )


def key_ownership() -> None:
    log = base_team()
    log.onboard("p_luis", "p_ana", [], node_key="k_ana_mac")
    signal = {"severity": 1, "anchors": []}
    borrowed = log.emit("signal.raised", log.agent("p_luis"),
                        {**signal, "reason": "Signed with another person's key"},
                        key="k_ana_mac")["id"]
    other_node = log.emit("signal.raised", log.system("n_build"),
                          {**signal, "reason": "Signed with another node's key"}, key="k_ci")["id"]
    agent_key = log.emit("signal.raised", log.system("n_ci"),
                         {**signal, "reason": "Signed with an agent key"}, key="k_luis_mac")["id"]
    own_agent = log.emit("signal.raised", log.agent("p_ana"),
                         {**signal, "reason": "Signed with her own key"})["id"]
    own_node = log.emit("signal.raised", log.system("n_ci"),
                        {**signal, "reason": "Signed with its node key"})["id"]
    scenario(
        "key_ownership",
        "Agent and person events need a key of the actor's person; system events need a key "
        "registered with data.node equal to actor.node.",
        log,
        [],
        {"keys": {"k_ci": {"node": "n_ci", "person": "p_luis"}, "k_ana_mac": {"person": "p_ana"}},
         "signals": {own_agent: {"state": "raised"}, own_node: {"state": "raised"},
                     borrowed: None, other_node: None, agent_key: None},
         "conflicts": [],
         "invalid_by_authority": sorted_entries([
             {"event": borrowed, "reason": "key_not_owned"},
             {"event": other_node, "reason": "key_not_owned"},
             {"event": agent_key, "reason": "key_not_owned"}])},
    )


def node_key_registration() -> None:
    log = base_team()
    log.onboard("p_luis", "p_ana", [])
    by_admin = log.register_node_key("p_ana", "k_ana_mac", signer="p_luis")["id"]
    unregistered = log.emit("signal.raised", log.agent("p_ana"),
                            {"severity": 1, "reason": "Key never registered", "anchors": []},
                            key="k_ana_mac")["id"]
    by_owner = log.register_node_key("p_ana", "k_ana_laptop")["id"]
    second_passkey = log.register_presence_key("p_ana", "p_ana", "k_ana_security_key")["id"]
    for_other = log.register_presence_key("p_ana", "p_luis", "k_luis_security_key")["id"]
    again = log.register_node_key("p_luis", "k_luis_mac")["id"]
    scenario(
        "node_key_registration",
        "A node key is registered only by its own person, not by an admin; a presence key by "
        "its person or an admin. A key id registered twice: the later registration is "
        "invalid. A key whose registration is invalid signs nothing.",
        log,
        [],
        {"keys": {"k_ana_passkey": {"person": "p_ana", "key_class": "presence"},
                  "k_ana_laptop": {"person": "p_ana", "key_class": "node",
                                   "registered_by": by_owner},
                  "k_ana_security_key": {"registered_by": second_passkey},
                  "k_ana_mac": None, "k_luis_security_key": None},
         "conflicts": [],
         "invalid_by_authority": sorted_entries([
             {"event": by_admin, "reason": "role_missing"},
             {"event": unregistered, "reason": "key_unregistered"},
             {"event": for_other, "reason": "role_missing"},
             {"event": again, "reason": "key_exists"}])},
    )


def team_origins() -> None:
    app = "https://app.agatha.example"
    log = base_team()
    log.onboard("p_luis", "p_ana", ["dev", "decider"])
    team = log.events[0]["id"]
    heads = log.heads()
    by_dev = log.add_origin("p_ana", app)["id"]
    log.register_presence_key("p_ana", "p_ana", "k_ana_app", origin=app)
    at_origin_of_dev = log.emit("signal.raised", log.person("p_ana"),
                                {"severity": 1, "reason": "Signed at an origin a dev added",
                                 "anchors": []}, key="k_ana_app")["id"]
    added = log.add_origin("p_luis", app, parents=heads)["id"]
    app_key = log.register_presence_key("p_luis", "p_luis", "k_luis_app", origin=app,
                                        parents=[added])["id"]
    at_app = log.emit("signal.raised", log.person("p_luis"),
                      {"severity": 1, "reason": "Signed at the added origin", "anchors": []},
                      key="k_luis_app", parents=[app_key])["id"]
    at_localhost = log.emit("signal.raised", log.person("p_luis"),
                            {"severity": 1, "reason": "Signed at the local origin",
                             "anchors": []}, parents=[at_app])["id"]
    twice = log.add_origin("p_luis", app, parents=[at_localhost])["id"]
    local_again = log.add_origin("p_luis", log.origin, parents=[twice])["id"]
    scenario(
        "team_origins",
        "team.origin_added (admin) adds a WebAuthn origin from its point in the causal "
        "history: a person signs there with a passkey of that origin's host, registered with "
        "a passkey that already works; the passkey of the first origin keeps signing there. "
        "An addition by a non-admin adds nothing, so an event signed at that origin is invalid; "
        "an origin already in the history is not added again. (An event signed at an origin "
        "no addition in its history names fails the structural check.)",
        log,
        [{"until": added, "expect": {"team": {"event": team,
                                              "webauthn_origins": [log.origin, app]}}},
         {"until": by_dev, "expect": {"team": {"webauthn_origins": [log.origin]}}}],
        {"team": {"event": team, "webauthn_origins": [log.origin, app]},
         "keys": {"k_luis_app": {"person": "p_luis", "key_class": "presence",
                                 "registered_by": app_key},
                  "k_ana_app": {"person": "p_ana"}},
         "signals": {at_app: {"state": "raised"}, at_localhost: {"state": "raised"},
                     at_origin_of_dev: None},
         "conflicts": [],
         "invalid_by_authority": sorted_entries([
             {"event": by_dev, "reason": "role_missing"},
             {"event": at_origin_of_dev, "reason": "origin_unregistered"},
             {"event": twice, "reason": "origin_exists"},
             {"event": local_again, "reason": "origin_exists"}])},
    )


def team_rp_ids() -> None:
    app = "https://app.agatha.example"
    rp_id = "app.agatha.example"
    related = {"origin": RELATED, "rp_id": rp_id}
    log = base_team()
    log.add_origin("p_luis", RELATED)
    log.onboard("p_luis", "p_ana", ["dev", "decider"])
    team = log.events[0]["id"]
    heads = log.heads()
    by_dev = log.emit("team.rp_id_added", log.person("p_ana"), {"rp_id": rp_id})["id"]
    log.register_presence_key("p_ana", "p_ana", "k_ana_app", origin=app, parents=[by_dev])
    on_rp_id_of_dev = log.emit("signal.raised", log.person("p_ana"),
                               {"severity": 1, "reason": "Signed under an RP ID a dev added",
                                "anchors": []}, key="k_ana_app",
                               signature_options=related)["id"]
    added = log.emit("team.rp_id_added", log.person("p_luis"), {"rp_id": rp_id},
                     parents=heads)["id"]
    app_key = log.register_presence_key("p_luis", "p_luis", "k_luis_app", origin=app,
                                        parents=[added])["id"]
    at_related = log.emit("signal.raised", log.person("p_luis"),
                          {"severity": 1, "reason": "Signed at a related origin",
                           "anchors": []}, key="k_luis_app", parents=[app_key],
                          signature_options=related)["id"]
    at_localhost = log.emit("signal.raised", log.person("p_luis"),
                            {"severity": 1, "reason": "Signed at the local origin with the "
                             "passkey of its host", "anchors": []}, parents=[at_related])["id"]
    twice = log.emit("team.rp_id_added", log.person("p_luis"), {"rp_id": rp_id},
                     parents=[at_localhost])["id"]
    scenario(
        "team_rp_ids",
        "team.rp_id_added (admin) adds an RP ID from its point in the causal history: an "
        "origin of the team signs with a passkey of that RP ID (a Related Origin Request: "
        "client names the origin, rpIdHash the RP ID), and the passkey of the first "
        "origin's host keeps signing there. An addition by a non-admin adds nothing, so an "
        "event relying on it is invalid; an RP ID already in the history is not added "
        "again. (An event whose rpIdHash no addition in its history names fails the "
        "structural check.)",
        log,
        [{"until": added, "expect": {"team": {"event": team, "webauthn_rp_ids": [rp_id]}}},
         {"until": by_dev, "expect": {"team": {"webauthn_rp_ids": None}}}],
        {"team": {"event": team, "webauthn_rp_ids": [rp_id]},
         "signals": {at_related: {"state": "raised"}, at_localhost: {"state": "raised"},
                     on_rp_id_of_dev: None},
         "conflicts": [],
         "invalid_by_authority": sorted_entries([
             {"event": by_dev, "reason": "role_missing"},
             {"event": on_rp_id_of_dev, "reason": "rp_id_unregistered"},
             {"event": twice, "reason": "rp_id_exists"}])},
    )


class _Recorded:
    """Events recorded from a browser (spec/reference/fixtures), as `scenario` reads a log."""

    def __init__(self, events: list[dict]) -> None:
        self.events = events
        self.by_id = {e["id"]: e for e in events}


def related_origin_recorded() -> None:
    recorded = json.loads((Path(__file__).resolve().parent / "fixtures" / "ror-chromium.json")
                          .read_text())
    log = _Recorded(recorded["events"])
    signed = recorded["signed_at_related_origin"]
    scenario(
        "related_origin_recorded",
        f"Recorded with {recorded['browser']} (spec/reference/record_ror.py): a passkey "
        f"created at {recorded['rp_origin']} signs, at {recorded['related_origin']}, an "
        f"event of a team that has RP ID {recorded['rp_id']}; {recorded['rp_id']} serves "
        "/.well-known/webauthn listing that origin (WebAuthn L3 section 5.11).",
        log,
        [],
        {"team": {"webauthn_origins": [recorded["rp_origin"], recorded["related_origin"]],
                  "webauthn_rp_ids": [recorded["rp_id"]]},
         "persons": {"p_cruz": {"added_by": signed}},
         "invalid_by_authority": []},
    )


def strict_gate_evaluators() -> None:
    log = base_team()
    log.register_node_key("p_luis", "k_dev_box", node="n_dev_box")
    gate = {"point": "merge", "rules": [], "strict": True}
    no_list = log.emit("gate.configured", log.person("p_luis"), gate)["id"]
    trusted_list = log.emit("gate.configured", log.person("p_luis"),
                            {**gate, "evaluators": ["k_ci"]})["id"]
    evaluation = {"target": {"kind": "pr", "repo": API, "number": 482}, "commit": sha("c1"),
                  "scanner_version": "0.1.0", "index_hash": "sha256:" + "4" * 64,
                  "rule_versions": [], "result": "passed", "violations": []}
    untrusted_gate = log.emit("gate.evaluated", log.system("n_ci", "agatha-scan"),
                              {**evaluation, "gate": no_list})["id"]
    trusted = log.emit("gate.evaluated", log.system("n_ci", "agatha-scan"),
                       {**evaluation, "gate": trusted_list})["id"]
    untrusted_node = log.emit("gate.evaluated", log.system("n_dev_box", "agatha-scan"),
                              {**evaluation, "gate": trusted_list, "result": "failed"})["id"]
    unregistered = log.emit("gate.configured", log.person("p_luis"),
                            {**gate, "evaluators": ["k_ci", "k_nobody"]})["id"]
    no_node = log.emit("gate.configured", log.person("p_luis"),
                       {**gate, "evaluators": ["k_luis_mac"]})["id"]
    passkey = log.emit("gate.configured", log.person("p_luis"),
                       {**gate, "evaluators": ["k_luis_passkey"]})["id"]
    scenario(
        "strict_gate_evaluators",
        "A strict gate accepts only evaluations signed by a key in gate.configured.evaluators; "
        "a strict gate without that list accepts none. Every evaluator is a node key "
        "registered with a node in the gate's causal history: an unregistered key, a node key "
        "without node or a presence key makes the gate invalid by authority.",
        log,
        [],
        {"gates": {trusted_list: {"evaluators": ["k_ci"], "strict": True},
                   no_list: {"strict": True, "evaluators": None},
                   unregistered: None, no_node: None, passkey: None},
         "gate_results": {trusted_list: {f"pr:{API}#482": {"result": "passed",
                                                           "evaluation": trusted}},
                          no_list: None},
         "conflicts": [],
         "invalid_by_authority": sorted_entries([
             {"event": untrusted_gate, "reason": "untrusted_evaluator"},
             {"event": untrusted_node, "reason": "untrusted_evaluator"},
             {"event": unregistered, "reason": "reference_unknown"},
             {"event": no_node, "reason": "reference_unknown"},
             {"event": passkey, "reason": "reference_unknown"}])},
    )


NOT_DEPEND = {"kind": "must_not_depend", "from": "core/**", "to": "node/**"}
LAYERS = {"kind": "layers", "order": ["web/**", "node/**", "core/**"]}
GREEN_CI = {"kind": "requires_evidence", "evidence_kind": "ci", "result": "success"}


def propose_rule(log: LogBuilder, subject: str, rule: dict | None, scope: str = "team") -> str:
    data = {"subject": subject, "alternatives": ["enforce", "allow"], "recommended": 0,
            "scope": scope, "anchors": []}
    if rule is not None:
        data["rule"] = rule
    return log.emit("decision.proposed", log.agent("p_luis"), data)["id"]


def sign_choice(log: LogBuilder, proposal: str, choice: int | str = 0,
                parents: list[str] | None = None) -> str:
    return log.emit("decision.signed", log.person("p_luis"),
                    {"proposal": proposal, "choice": choice}, parents=parents)["id"]


def define_rule(log: LogBuilder, rule: dict, **kw) -> str:
    return log.emit("rule.defined", log.person("p_luis"), {"rule": rule, "scope": "team"},
                    **kw)["id"]


def configure_gate(log: LogBuilder, rules: list[str], point: str = "merge",
                   parents: list[str] | None = None, **extra) -> str:
    return log.emit("gate.configured", log.person("p_luis"),
                    {"point": point, "rules": rules, "strict": False, **extra},
                    parents=parents)["id"]


def decision_rule_versions() -> None:
    log = base_team()
    init = initiative(log, [API])
    original = propose_rule(log, "Core does not depend on the node", NOT_DEPEND, scope=init)
    signed = sign_choice(log, original)
    stricter = {**NOT_DEPEND, "to": "**/node/**"}
    replacement = propose_rule(log, "Nothing under core depends on any node", stricter,
                               scope=init)
    superseding = log.emit("decision.superseded", log.person("p_luis"),
                           {"original": original, "by": replacement})["id"]
    sign_choice(log, replacement)
    ruleless = propose_rule(log, "Name of the CLI", None)
    sign_choice(log, ruleless)
    defined = define_rule(log, GREEN_CI)
    signatures = propose_rule(log, "CI is green before merge", GREEN_CI)
    rejection = propose_rule(log, "Layers of the repository", LAYERS)
    branch = log.heads()
    for choice in (0, 1):
        sign_choice(log, signatures, choice, parents=branch)
    sign_choice(log, rejection, parents=branch)
    log.emit("decision.rejected", log.person("p_luis"), {"proposal": rejection}, parents=branch)
    proposed = {"rule": NOT_DEPEND, "scope": init, "origin": "decision.proposed",
                "in_force": False}
    scenario(
        "decision_rule_versions",
        "A decision's rule has the id of its decision.proposed as version. It is in force once "
        "the decision is signed, stays in force while a supersession waits for its "
        "replacement, and stops when the replacement is signed; the replacement's rule is "
        "another version, in force from then on. A rule.defined is a version in force from its "
        "definition; a decision without rule has none. A decision conflicted between "
        "signatures only keeps its rule in force; a conflict with a rejection does not.",
        log,
        [{"until": original, "expect": {"rules": {original: proposed}}},
         {"until": signed, "expect": {"rules": {original: dict(proposed, in_force=True)}}},
         {"until": superseding, "expect": {
             "rules": {original: {"in_force": True},
                       replacement: {"rule": stricter, "in_force": False}},
             "decisions": {original: {"state": "signed", "pending_by": replacement}}}}],
        {"rules": {original: dict(proposed, in_force=False),
                   replacement: {"rule": stricter, "scope": init, "origin": "decision.proposed",
                                 "in_force": True},
                   defined: {"rule": GREEN_CI, "scope": "team", "origin": "rule.defined",
                             "in_force": True},
                   ruleless: None,
                   signatures: {"rule": GREEN_CI, "in_force": True},
                   rejection: {"rule": LAYERS, "in_force": False}},
         "decisions": {original: {"state": "superseded", "superseded_by": replacement},
                       signatures: {"state": "conflicted"},
                       rejection: {"state": "conflicted"}},
         "invalid_by_authority": []},
    )


def gate_rule_versions() -> None:
    log = base_team()
    defined = define_rule(log, LAYERS)
    carried = propose_rule(log, "Core does not depend on the node", NOT_DEPEND)
    sign_choice(log, carried)
    unsigned = propose_rule(log, "CI is green before merge", GREEN_CI)
    ruleless = propose_rule(log, "Name of the CLI", None)
    gate = configure_gate(log, [unsigned, defined, carried])
    branch = log.heads()
    concurrent = define_rule(log, {**LAYERS, "order": ["node/**", "core/**"]})
    no_rule = configure_gate(log, [ruleless])
    unknown = configure_gate(log, ["sha256:" + "9" * 64])
    not_seen = configure_gate(log, [concurrent], parents=branch)
    target = {"kind": "pr", "repo": API, "number": 482}
    scanned = [{"rule": carried, "kind": "must_not_depend", "anchors": [
        {"kind": "file", "repo": API, "path": "core/src/a.py", "commit": sha("c1"), "line": 3}]}]
    in_force = sorted([carried, defined])
    scenario(
        "gate_rule_versions",
        "gate.configured.rules lists rule versions: ids of rule.defined events, or of "
        "decision.proposed events that carry a rule, in the gate's causal history "
        "(reference_unknown otherwise: a decision without rule, an unknown id, a concurrent "
        "rule). The gate enforces the versions in force: here not the unsigned decision's. "
        "Violations of scanned rules are added as given.",
        log,
        [],
        {"gates": {gate: {"rules": [unsigned, defined, carried], "strict": False}},
         "rules": {unsigned: {"in_force": False}, carried: {"in_force": True},
                   defined: {"in_force": True}},
         "conflicts": [],
         "invalid_by_authority": sorted_entries([
             {"event": no_rule, "reason": "reference_unknown"},
             {"event": unknown, "reason": "reference_unknown"},
             {"event": not_seen, "reason": "reference_unknown"}])},
        [{"gate": gate, "target": target,
          "expect": {"rule_versions": in_force, "evidence": [], "result": "passed",
                     "violations": []}},
         {"gate": gate, "target": target, "scanned": scanned,
          "expect": {"rule_versions": in_force, "evidence": [], "result": "failed",
                     "violations": scanned}}],
    )


STRICT = {"id": "strict", "title": "Core never imports the node", "rule": NOT_DEPEND}
LAYERED = {"id": "layers", "title": "Layers", "rule": LAYERS}
NO_RULE = {"id": "none", "title": "No rule"}


def propose_alternatives(log: LogBuilder, subject: str, alternatives: list,
                         parents: list[str] | None = None) -> str:
    return log.emit("decision.proposed", log.agent("p_luis"), {
        "subject": subject, "alternatives": alternatives, "recommended": 0, "scope": "team",
        "anchors": []}, parents=parents)["id"]


def rules_on_alternatives() -> None:
    log = base_team()
    chosen = propose_alternatives(log, "How strict is core", [STRICT, LAYERED, NO_RULE])
    gate = configure_gate(log, [chosen])
    signed = sign_choice(log, chosen, "layers")
    declined = propose_alternatives(log, "How strict is the web", [STRICT, NO_RULE])
    sign_choice(log, declined, "none")
    agree = propose_alternatives(log, "How strict is the node",
                                 [STRICT, dict(STRICT, id="again", title="Again"), NO_RULE])
    disagree = propose_alternatives(log, "How strict is the scanner", [STRICT, LAYERED])
    branch = log.heads()
    for decision, choices in ((agree, ("strict", "again")), (disagree, ("strict", "layers"))):
        for choice in choices:
            sign_choice(log, decision, choice, parents=branch)
    entry = {"scope": "team", "origin": "decision.proposed"}
    target = {"kind": "pr", "repo": API, "number": 482}
    scenario(
        "rules_on_alternatives",
        "Each alternative given as an object may carry a rule; the version is still the id of "
        "the decision.proposed. The rule is the signed alternative's, absent until a choice is "
        "signed or when the chosen alternative carries none. Concurrent signatures keep it in "
        "force when their alternatives carry the same rule, and leave none when they differ.",
        log,
        [{"until": gate, "expect": {
            "rules": {chosen: dict(entry, rule=None, in_force=False)},
            "gates": {gate: {"rules": [chosen], "enforces": []}}}},
         {"until": signed, "expect": {
             "rules": {chosen: dict(entry, rule=LAYERS, in_force=True)},
             "gates": {gate: {"enforces": [chosen]}}}}],
        {"rules": {chosen: dict(entry, rule=LAYERS, in_force=True),
                   declined: dict(entry, rule=None, in_force=False),
                   agree: dict(entry, rule=NOT_DEPEND, in_force=True),
                   disagree: dict(entry, rule=None, in_force=False)},
         "decisions": {chosen: {"state": "signed", "choice": "layers"},
                       agree: {"state": "conflicted"}, disagree: {"state": "conflicted"}},
         "invalid_by_authority": []},
        [{"gate": gate, "target": target,
          "expect": {"rule_versions": [chosen], "evidence": [], "result": "passed",
                     "violations": []}}],
    )


def retired_rule() -> None:
    log = base_team()
    log.onboard("p_luis", "p_ana", ["decider"])
    defined = define_rule(log, GREEN_CI)
    kept = define_rule(log, LAYERS)
    gate = configure_gate(log, [defined, kept])
    by_decider = log.emit("rule.retired", log.person("p_ana"), {"rule": defined})["id"]
    retired = log.emit("rule.retired", log.person("p_luis"), {"rule": defined})["id"]
    again = log.emit("rule.retired", log.person("p_luis"), {"rule": defined})["id"]
    carried = propose_rule(log, "Core does not depend on the node", NOT_DEPEND)
    sign_choice(log, carried)
    a_decision = log.emit("rule.retired", log.person("p_luis"), {"rule": carried})["id"]
    target = {"kind": "pr", "repo": API, "number": 482}
    scenario(
        "retired_rule",
        "rule.retired, by an admin of the rule's scope, takes a rule.defined out of force for "
        "good; the definition stays, with retired_by. A gate that lists it no longer enforces "
        "it. Retiring it again is invalid (already_retired); a decision's rule is not retired "
        "but superseded (reference_unknown); a decider who is not admin cannot (role_missing).",
        log,
        [{"until": gate, "expect": {"gates": {gate: {"enforces": sorted([defined, kept])}}}}],
        {"rules": {defined: {"rule": GREEN_CI, "scope": "team", "origin": "rule.defined",
                             "in_force": False, "retired_by": retired},
                   kept: {"in_force": True, "retired_by": None},
                   carried: {"in_force": True}},
         "gates": {gate: {"rules": [defined, kept], "enforces": [kept]}},
         "invalid_by_authority": sorted_entries([
             {"event": by_decider, "reason": "role_missing"},
             {"event": again, "reason": "already_retired"},
             {"event": a_decision, "reason": "reference_unknown"}])},
        [{"gate": gate, "target": target,
          "expect": {"rule_versions": [kept], "evidence": [], "result": "passed",
                     "violations": []}}],
    )


def gate_follows_supersession() -> None:
    log = base_team()
    first = propose_rule(log, "Core does not depend on the node", NOT_DEPEND)
    sign_choice(log, first)
    gate = configure_gate(log, [first])
    second = propose_alternatives(log, "How strict is core", [STRICT, LAYERED, NO_RULE])
    waiting = log.emit("decision.superseded", log.person("p_luis"),
                       {"original": first, "by": second})["id"]
    taken_over = sign_choice(log, second, "layers")
    third = propose_alternatives(log, "Core is free", [NO_RULE, STRICT])
    log.emit("decision.superseded", log.person("p_luis"), {"original": second, "by": third})
    sign_choice(log, third, "none")
    target = {"kind": "pr", "repo": API, "number": 482}
    scenario(
        "gate_follows_supersession",
        "A gate that lists a decision's rule version follows the decision's supersession chain "
        "(superseded_by, recursively) and enforces the rule of the decision in force at its "
        "end, under that decision's version; a replacement that carries no rule enforces "
        "nothing in that slot. gates.<id>.rules keeps the versions as listed.",
        log,
        [{"until": waiting, "expect": {"gates": {gate: {"enforces": [first]}}}},
         {"until": taken_over, "expect": {
             "gates": {gate: {"rules": [first], "enforces": [second]}},
             "rules": {first: {"in_force": False},
                       second: {"rule": LAYERS, "in_force": True}}}}],
        {"gates": {gate: {"rules": [first], "enforces": []}},
         "decisions": {second: {"state": "superseded", "superseded_by": third}},
         "rules": {third: {"rule": None, "in_force": False}},
         "invalid_by_authority": []},
        [{"gate": gate, "target": target,
          "expect": {"rule_versions": [], "evidence": [], "result": "passed",
                     "violations": []}}],
    )


def replaced_gate() -> None:
    log = base_team()
    init = initiative(log, [API])
    t = task(log, init, "Retry failed charges")
    session = log.emit("session.started", log.agent("p_luis"), {"task": t, "trace_level": 2})["id"]
    commit_delivery(log, "c1", session=session)
    pr_delivery(log, "pr_opened", 482, ["c1"])
    pr_delivery(log, "pr_merged", 482, ["c1", "m1"], merge_commit=sha("m1"))
    stale = configure_gate(log, [], point="close", evaluators=["k_ci"])
    inputs = {"target": t, "commit": sha("m1"), "scanner_version": "none", "index_hash": "none",
              "rule_versions": [], "violations": []}
    log.emit("gate.evaluated", log.system("n_ci", "agatha-scan"),
             {**inputs, "gate": stale, "result": "failed"})
    blocked = log.emit("gate.evaluated", log.system("n_ci", "agatha-scan"),
                       {**inputs, "gate": stale, "commit": sha("m2"), "result": "failed"})["id"]
    fresh = configure_gate(log, [], point="close", evaluators=["k_ci"], replaces=stale)
    unknown = configure_gate(log, [], point="close", replaces="sha256:" + "9" * 64)
    passed = log.emit("gate.evaluated", log.system("n_ci", "agatha-scan"),
                      {**inputs, "gate": fresh, "result": "passed"})["id"]
    scenario(
        "replaced_gate",
        "gate.configured.replaces names a gate in the event's causal history (reference_unknown "
        "otherwise). The replaced gate counts at no point: its failing close evaluation no "
        "longer blocks the task, which is done once the replacement passes.",
        log,
        [{"until": blocked, "expect": {"tasks": {t: {"state": "in_review"}}}},
         {"until": fresh, "expect": {
             "tasks": {t: {"state": "in_review"}},
             "gates": {stale: {"replaced_by": [fresh]}, fresh: {"replaces": stale}}}}],
        {"tasks": {t: {"state": "done"}},
         "gates": {stale: {"replaced_by": [fresh], "replaces": None},
                   fresh: {"replaces": stale, "replaced_by": None}},
         "gate_results": {stale: {t: {"result": "failed", "evaluation": blocked}},
                          fresh: {t: {"result": "passed", "evaluation": passed}}},
         "conflicts": [],
         "invalid_by_authority": [{"event": unknown, "reason": "reference_unknown"}]},
    )


def requires_evidence_rule() -> None:
    log = base_team()
    init = initiative(log, [API])
    green, red, idle = (task(log, init, title) for title in ("Retry", "Alert", "Docs"))
    sessions = {t: log.emit("session.started", log.agent("p_luis"),
                            {"task": t, "trace_level": 2})["id"] for t in (green, red)}
    commit_delivery(log, "c1", session=sessions[green])
    commit_delivery(log, "c2", session=sessions[green])
    commit_delivery(log, "c3", session=sessions[red])
    pr_delivery(log, "pr_opened", 482, ["c1", "c2"])
    pr_delivery(log, "pr_opened", 483, ["c3"])
    rule = propose_rule(log, "CI is green before a task closes", GREEN_CI, scope=init)
    sign_choice(log, rule)
    gate = configure_gate(log, [rule], point="close", evaluators=["k_ci"])
    ci_evidence(log, 7001, "c1", "failure")
    green_ci = ci_evidence(log, 7002, "c2")
    ci_evidence(log, 7003, "c3")
    on_c3_again = ci_evidence(log, 7004, "c3", "failure")
    log.emit("evidence.recorded", log.agent("p_luis"),
             {"kind": "tests", "result": "passed", "refs": [], "session": sessions[red]})
    pr_delivery(log, "pr_merged", 482, ["c1", "c2", "m1"], merge_commit=sha("m1"))
    evaluated = log.emit("gate.evaluated", log.system("n_ci", "agatha-scan"), {
        "gate": gate, "target": green, "commit": sha("m1"), "scanner_version": "0.1.0",
        "index_hash": "sha256:" + "4" * 64, "rule_versions": [rule], "evidence": [green_ci],
        "result": "passed", "violations": []})["id"]
    passed = {"rule_versions": [rule], "evidence": [green_ci], "result": "passed",
              "violations": []}
    refs = [{"kind": "ci", "provider": "github-actions", "run": 7004},
            {"kind": "commit", "repo": API, "sha": sha("c3")}]
    scenario(
        "requires_evidence_rule",
        "A requires_evidence rule carried by a signed decision, on a close gate: it holds when "
        "the target's latest evidence of that kind has that result. The task with CI failure "
        "then success passes; the task whose latest CI failed after a success fails with "
        "reason result; a task without CI evidence fails with reason missing. A PR target "
        "reads the evidence on its commits. The passing evaluation closes its task. An "
        "evaluation lists in evidence the evidence its rules read: the latest of the kind.",
        log,
        [],
        {"tasks": {green: {"state": "done"}, red: {"state": "in_review"}},
         "gate_results": {gate: {green: {"result": "passed", "evaluation": evaluated}}},
         "conflicts": [], "invalid_by_authority": []},
        [{"gate": gate, "target": green, "expect": passed},
         {"gate": gate, "target": {"kind": "pr", "repo": API, "number": 482}, "expect": passed},
         {"gate": gate, "target": red, "expect": {
             "rule_versions": [rule], "evidence": [on_c3_again], "result": "failed",
             "violations": [
                 {"rule": rule, "kind": "requires_evidence", "reason": "result",
                  "evidence": on_c3_again, "found": "failure", "anchors": refs}]}},
         {"gate": gate, "target": idle, "expect": {
             "rule_versions": [rule], "evidence": [], "result": "failed", "violations": [
                 {"rule": rule, "kind": "requires_evidence", "reason": "missing",
                  "anchors": []}]}}],
    )


def analysis_evidence(log: LogBuilder, commit: str, source: str, error: int, new: int) -> str:
    return log.emit("evidence.recorded", log.system("n_ci", "sarif"), {
        "kind": "analysis", "result": "completed", "source": source,
        "counts": {"error": error, "warning": 4, "note": 1, "none": 0}, "new": new,
        "repo": API, "ref": f"{source}-{commit}",
        "refs": [{"kind": "ci", "provider": "github-actions", "run": 9100},
                 {"kind": "commit", "repo": API, "sha": sha(commit)}]})["id"]


def threshold_rule() -> None:
    log = base_team()
    no_errors = {"kind": "threshold", "source": "semgrep", "metric": "error", "op": "<=",
                 "value": 0}
    no_new = {"kind": "threshold", "source": "semgrep", "metric": "new", "op": "==", "value": 0}
    codeql = {"kind": "threshold", "source": "codeql", "metric": "error", "op": "<", "value": 1}
    semgrep_rules = [define_rule(log, no_errors), define_rule(log, no_new)]
    codeql_rule = define_rule(log, codeql)
    semgrep_gate = configure_gate(log, semgrep_rules)
    both_gate = configure_gate(log, [*semgrep_rules, codeql_rule])
    pr_delivery(log, "pr_opened", 482, ["c1", "c2"])
    pr_delivery(log, "pr_opened", 483, ["c3"])
    first = analysis_evidence(log, "c1", "semgrep", error=2, new=2)
    clean = analysis_evidence(log, "c2", "semgrep", error=0, new=0)
    on_codeql = analysis_evidence(log, "c2", "codeql", error=5, new=0)
    on_c3 = analysis_evidence(log, "c3", "semgrep", error=1, new=1)
    pr482 = {"kind": "pr", "repo": API, "number": 482}
    pr483 = {"kind": "pr", "repo": API, "number": 483}

    def anchors(commit: str) -> list[dict]:
        return [{"kind": "ci", "provider": "github-actions", "run": 9100},
                {"kind": "commit", "repo": API, "sha": sha(commit)}]

    def over(rule: str, evidence: str, found: int, commit: str) -> dict:
        return {"rule": rule, "kind": "threshold", "reason": "threshold", "evidence": evidence,
                "found": found, "anchors": anchors(commit)}

    scenario(
        "threshold_rule",
        "Analysis evidence (kind analysis) carries source, counts by SARIF level and new. A "
        "threshold rule compares a metric of the target's latest analysis evidence of its "
        "source: the PR's later semgrep run passes both semgrep rules, its codeql run fails "
        "the codeql rule; another PR fails both semgrep rules. A re-run of an evaluation that "
        "read the PR's first semgrep run reads that evidence only, and fails.",
        log,
        [{"until": first, "expect": {"evidence": {first: {
            "kind": "analysis", "result": "completed", "source": "semgrep",
            "counts": {"error": 2, "warning": 4, "note": 1, "none": 0}, "new": 2,
            "anchors": anchors("c1")}}}}],
        {"prs": {f"pr:{API}#482": {"state": "open", "tasks": []}},
         "conflicts": [], "invalid_by_authority": []},
        [{"gate": semgrep_gate, "target": pr482, "expect": {
            "rule_versions": sorted(semgrep_rules), "evidence": [clean], "result": "passed",
            "violations": []}},
         {"gate": both_gate, "target": pr482, "expect": {
             "rule_versions": sorted([*semgrep_rules, codeql_rule]),
             "evidence": sorted([clean, on_codeql]), "result": "failed",
             "violations": [over(codeql_rule, on_codeql, 5, "c2")]}},
         {"gate": semgrep_gate, "target": pr482, "evidence": [first], "expect": {
             "rule_versions": sorted(semgrep_rules), "evidence": [first], "result": "failed",
             "violations": sorted_entries([over(semgrep_rules[0], first, 2, "c1"),
                                           over(semgrep_rules[1], first, 2, "c1")])}},
         {"gate": semgrep_gate, "target": pr483, "expect": {
             "rule_versions": sorted(semgrep_rules), "evidence": [on_c3], "result": "failed",
             "violations": sorted_entries([over(semgrep_rules[0], on_c3, 1, "c3"),
                                           over(semgrep_rules[1], on_c3, 1, "c3")])}}],
    )


def dispute_resolved_by_trusted_evaluation() -> None:
    log = base_team()
    log.register_node_key("p_luis", "k_dev_box", node="n_dev_box")
    gate = configure_gate(log, [], evaluators=["k_ci"])
    target = {"kind": "pr", "repo": API, "number": 482}
    key = f"pr:{API}#482"
    inputs = {"gate": gate, "target": target, "commit": sha("c1"), "scanner_version": "0.1.0",
              "index_hash": "sha256:" + "4" * 64, "rule_versions": [], "violations": []}
    forged = log.emit("gate.evaluated", log.system("n_dev_box", "agatha-scan"),
                      {**inputs, "result": "passed"})["id"]
    reverified = log.emit("gate.evaluated", log.system("n_ci", "agatha-scan"),
                          {**inputs, "result": "failed"})["id"]
    signal = log.emit("signal.raised", log.system("n_ci", "agatha-scan"), {
        "severity": 2, "reason": "gate evaluation disputed", "scope": "team",
        "anchors": [target, {"kind": "commit", "repo": API, "sha": sha("c1")}],
        "evaluations": sorted([forged, reverified])})["id"]
    untrusted = log.emit("gate.evaluated", log.system("n_dev_box", "agatha-scan"),
                         {**inputs, "commit": sha("c2"), "result": "passed"})["id"]
    closing = log.emit("gate.evaluated", log.system("n_ci", "agatha-scan"),
                       {**inputs, "commit": sha("c3"), "result": "failed"})["id"]
    agreeing = log.emit("gate.evaluated", log.system("n_dev_box", "agatha-scan"),
                        {**inputs, "result": "failed"})["id"]
    disagreeing = log.emit("gate.evaluated", log.system("n_dev_box", "agatha-scan"),
                           {**inputs, "index_hash": "sha256:" + "5" * 64,
                            "result": "passed"})["id"]
    dispute = conflict("gate_disputed", gate, [forged, reverified])
    dispute["target"] = key
    scenario(
        "dispute_resolved_by_trusted_evaluation",
        "On a gate with evaluators and without strict, an evaluation forged by a developer "
        "node and a re-evaluation of the same inputs by the CI with another result are "
        "disputed: the re-evaluation does not resolve the dispute it finds, and only the CI's "
        "evaluations set the gate's results. The signal the CI raises names the disputed "
        "evaluations. A later untrusted evaluation of the gate and target leaves the result "
        "disputed; the first later one by a trusted evaluator that has both in its causal "
        "history resolves the dispute and its result counts. Another evaluation of the "
        "disputed inputs that agrees with the resolver keeps it resolved; one that disagrees, "
        "whatever its index_hash, reopens it.",
        log,
        [{"until": reverified, "expect": {
            "gate_results": {gate: {key: {"result": "disputed", "evaluation": reverified}}},
            "conflicts": [dict(dispute, signals=[])]}},
         {"until": signal, "expect": {
             "signals": {signal: {"state": "raised",
                                  "evaluations": sorted([forged, reverified])}},
             "conflicts": [dict(dispute, signals=[signal])]}},
         {"until": untrusted, "expect": {
             "gate_results": {gate: {key: {"result": "disputed", "evaluation": reverified}}},
             "conflicts": [dict(dispute, signals=[signal])]}},
         {"until": closing, "expect": {
             "gate_results": {gate: {key: {"result": "failed", "evaluation": closing}}},
             "conflicts": [dict(dispute, signals=[signal], resolved_by=closing)]}},
         {"until": agreeing, "expect": {
             "gate_results": {gate: {key: {"result": "failed", "evaluation": closing}}},
             "conflicts": [dict(dispute, events=sorted([forged, reverified, agreeing]),
                                signals=[signal], resolved_by=closing)]}}],
        {"gate_results": {gate: {key: {"result": "disputed", "evaluation": closing}}},
         "conflicts": [dict(dispute, events=sorted([forged, reverified, agreeing, disagreeing]),
                            signals=[signal])],
         "invalid_by_authority": []},
    )


def dispute_inputs() -> None:
    log = base_team()
    log.register_node_key("p_luis", "k_dev_box", node="n_dev_box")
    init = initiative(log, [API])
    t = task(log, init, "Retry failed charges")
    rule = propose_rule(log, "CI is green before a task closes", GREEN_CI, scope=init)
    sign_choice(log, rule)
    close = configure_gate(log, [rule], point="close", evaluators=["k_ci"])
    merge = configure_gate(log, [], evaluators=["k_ci"])
    ci, dev = log.system("n_ci", "agatha-scan"), log.system("n_dev_box", "agatha-scan")
    pr482 = {"kind": "pr", "repo": API, "number": 482}
    on_pr = {"gate": merge, "target": pr482, "commit": sha("h1"), "base": sha("b1"),
             "scanner_version": "0.1.0", "index_hash": "sha256:" + "4" * 64,
             "rule_versions": [], "violations": []}
    honest = log.emit("gate.evaluated", ci, {**on_pr, "result": "passed"})["id"]
    forged = log.emit("gate.evaluated", dev, {**on_pr, "index_hash": "sha256:" + "5" * 64,
                                              "result": "failed"})["id"]
    rebased = log.emit("gate.evaluated", ci, {**on_pr, "base": sha("b2"),
                                              "index_hash": "sha256:" + "6" * 64,
                                              "result": "failed"})["id"]
    log.emit("gate.evaluated", dev, {**on_pr, "target": dict(pr482, number=483),
                                     "result": "passed"})
    missing = {"rule": rule, "kind": "requires_evidence", "reason": "missing", "anchors": []}
    on_task = {"gate": close, "target": t, "commit": sha("m1"), "scanner_version": "none",
               "index_hash": "none", "rule_versions": [rule]}
    before = log.emit("gate.evaluated", ci, {**on_task, "evidence": [], "result": "failed",
                                             "violations": [missing]})["id"]
    green = log.emit("evidence.recorded", log.system("n_ci", "github-actions"), {
        "kind": "ci", "result": "success", "task": t, "repo": API, "ref": "7001/1",
        "refs": [{"kind": "ci", "provider": "github-actions", "run": 7001}]})["id"]
    after = log.emit("gate.evaluated", ci, {**on_task, "evidence": [green], "result": "passed",
                                            "violations": []})["id"]
    liar = log.emit("gate.evaluated", dev, {**on_task, "evidence": [green], "result": "failed",
                                            "violations": [missing]})["id"]
    signal = log.emit("signal.raised", ci, {
        "severity": 2, "reason": "gate evaluation disputed", "scope": init,
        "anchors": [{"kind": "task", "task": t}],
        "evaluations": sorted([after, liar])})["id"]
    ghost = log.emit("gate.evaluated", ci, {**on_task, "evidence": ["sha256:" + "8" * 64],
                                            "result": "passed", "violations": []})["id"]
    on_merge = conflict("gate_disputed", merge, [honest, forged], resolved_by=rebased)
    on_merge.update(target=f"pr:{API}#482", signals=[])
    on_close = conflict("gate_disputed", close, [after, liar])
    on_close.update(target=t, signals=[signal])
    scenario(
        "dispute_inputs",
        "Evaluations dispute each other when they share gate, target, commit, base, "
        "rule_versions and evidence, whatever scanner_version and index_hash, and disagree on "
        "result or violations. A forged evaluation with another index_hash is disputed; the "
        "CI's evaluation with another base is not, and as a later trusted evaluation of the "
        "gate and target it resolves that dispute. Evaluations of a close gate before and after its CI "
        "evidence list different evidence and are not disputed; a lie with the same evidence "
        "is. On a gate with evaluators, an untrusted evaluation sets no result. The dispute "
        "signal of a task target anchors the task, in the scope of the gate's rules. "
        "Evidence an evaluation lists must be in its causal history.",
        log,
        [{"until": before, "expect": {
            "gate_results": {close: {t: {"result": "failed", "evaluation": before}}}}},
         {"until": after, "expect": {
             "gate_results": {close: {t: {"result": "passed", "evaluation": after}}},
             "tasks": {t: {"evidence": [green]}}}}],
        {"gate_results": {merge: {f"pr:{API}#482": {"result": "failed",
                                                    "evaluation": rebased},
                                  f"pr:{API}#483": None},
                          close: {t: {"result": "disputed", "evaluation": after}}},
         "conflicts": sorted_entries([on_merge, on_close]),
         "signals": {signal: {"state": "raised", "scope": init,
                              "evaluations": sorted([after, liar])}},
         "invalid_by_authority": [{"event": ghost, "reason": "reference_unknown"}]},
    )


def commit_delivery(log: LogBuilder, name: str, **links) -> str:
    return log.emit("delivery.observed", log.system("n_ci"), {
        "kind": "commit", "repo": API, "ref": sha(name),
        "anchors": [{"kind": "commit", "repo": API, "sha": sha(name)}], **links})["id"]


def pr_delivery(log: LogBuilder, kind: str, number: int, commits: list[str], **extra) -> str:
    anchors = [{"kind": "pr", "repo": API, "number": number}]
    anchors += [{"kind": "commit", "repo": API, "sha": sha(c)} for c in commits]
    return log.emit("delivery.observed", log.system("n_ci", "github"),
                    {"kind": kind, "repo": API, "ref": number, "anchors": anchors, **extra})["id"]


def ci_refs(run: int, commit: str) -> list[dict]:
    return [{"kind": "ci", "provider": "github-actions", "run": run},
            {"kind": "commit", "repo": API, "sha": sha(commit)}]


def ci_evidence(log: LogBuilder, run: int, commit: str, result: str = "success",
                workflow: str | None = None) -> str:
    data = {"kind": "ci", "result": result, "repo": API, "ref": f"{run}/1",
            "refs": ci_refs(run, commit)}
    if workflow is not None:
        data["workflow"] = workflow
    return log.emit("evidence.recorded", log.system("n_ci", "github-actions"), data)["id"]


def commits_of(*names: str) -> list[dict]:
    return sorted(({"repo": API, "sha": sha(n)} for n in names), key=lambda c: c["sha"])


def evidence_per_pr_and_workflow() -> None:
    log = base_team()
    init = initiative(log, [API])
    t, idle = (task(log, init, title) for title in ("Retry failed charges", "Docs"))
    session = log.emit("session.started", log.agent("p_luis"), {"task": t, "trace_level": 2})["id"]
    for name in ("c1", "c2", "c3", "c5"):
        commit_delivery(log, name, session=session)
    pr_delivery(log, "pr_opened", 482, ["c1", "c2"])
    pr_delivery(log, "pr_opened", 483, ["c3"])
    pr_delivery(log, "pr_opened", 484, ["c5"])
    closed = pr_delivery(log, "pr_closed", 484, [])
    every = define_rule(log, GREEN_CI)
    only_ci = define_rule(log, {**GREEN_CI, "workflow": "CI"})
    every_gate = configure_gate(log, [every], point="close")
    ci_gate = configure_gate(log, [only_ci], point="close")
    red_482 = ci_evidence(log, 7001, "c1", "failure", workflow="CI")
    unnamed = ci_evidence(log, 7002, "c1")
    ci_482 = ci_evidence(log, 7003, "c2", workflow="CI")
    cla_482 = ci_evidence(log, 7004, "c2", workflow="CLA")
    ci_483 = ci_evidence(log, 7005, "c3", workflow="CI")
    cla_483 = ci_evidence(log, 7006, "c3", workflow="CLA")
    gate_483 = ci_evidence(log, 7007, "c3", "failure", workflow="Agatha gate")
    ci_evidence(log, 7008, "c5", "failure", workflow="CI")
    claim = log.emit("evidence.recorded", log.agent("p_luis"), {
        "kind": "ci", "result": "passed: every check on PR 482 and 483", "refs": [],
        "session": session})["id"]
    pr482 = {"kind": "pr", "repo": API, "number": 482}
    pr483 = {"kind": "pr", "repo": API, "number": 483}
    scenario(
        "evidence_per_pr_and_workflow",
        "CI evidence records its workflow. By default a requires_evidence rule holds when, "
        "for each repo and workflow, the latest evidence of its kind has its result; "
        "evidence without a workflow is a group of its own. A rule that names a workflow "
        "reads that workflow only. On a task, the rule holds on each of its PRs that count, "
        "read on the evidence on the PR's commits: the PR closed without merge does not "
        "count, and the agent's claim recorded on the task alone is not read. The task fails "
        "on PR 483, whose Agatha gate run failed, although its last CI evidence overall is "
        "green; it passes the rule narrowed to CI. A re-run that lists one evidence reads it "
        "on PR 482 and finds none on PR 483. A task without a PR that counts fails with "
        "missing.",
        log,
        [{"until": closed, "expect": {"prs": {
            f"pr:{API}#482": {"state": "open", "commits": commits_of("c1", "c2")},
            f"pr:{API}#484": {"state": "closed", "commits": commits_of("c5")}}}}],
        {"prs": {f"pr:{API}#482": {"evidence": [red_482, unnamed, ci_482, cla_482],
                                   "commits": commits_of("c1", "c2")},
                 f"pr:{API}#483": {"evidence": [ci_483, cla_483, gate_483],
                                   "commits": commits_of("c3")}},
         "evidence": {ci_482: {"kind": "ci", "result": "success", "repo": API,
                               "workflow": "CI", "anchors": ci_refs(7003, "c2")},
                      unnamed: {"repo": API, "workflow": None},
                      claim: {"task": t, "repo": None, "workflow": None}},
         "tasks": {t: {"state": "in_review"}},
         "conflicts": [], "invalid_by_authority": []},
        [{"gate": every_gate, "target": t, "expect": {
            "rule_versions": [every],
            "evidence": sorted([unnamed, ci_482, cla_482, ci_483, cla_483, gate_483]),
            "result": "failed", "violations": [
                {"rule": every, "kind": "requires_evidence", "reason": "result",
                 "evidence": gate_483, "found": "failure", "anchors": ci_refs(7007, "c3")}]}},
         {"gate": ci_gate, "target": t, "expect": {
             "rule_versions": [only_ci], "evidence": sorted([ci_482, ci_483]),
             "result": "passed", "violations": []}},
         {"gate": every_gate, "target": pr482, "expect": {
             "rule_versions": [every], "evidence": sorted([unnamed, ci_482, cla_482]),
             "result": "passed", "violations": []}},
         {"gate": every_gate, "target": t, "evidence": [ci_482], "expect": {
             "rule_versions": [every], "evidence": [ci_482], "result": "failed",
             "violations": [{"rule": every, "kind": "requires_evidence", "reason": "missing",
                             "anchors": [pr483]}]}},
         {"gate": every_gate, "target": idle, "expect": {
             "rule_versions": [every], "evidence": [], "result": "failed", "violations": [
                 {"rule": every, "kind": "requires_evidence", "reason": "missing",
                  "anchors": []}]}}],
    )


def evidence_merge_commit_and_cancelled_runs() -> None:
    log = base_team()
    init = initiative(log, [API])
    retry, refund = (task(log, init, title) for title in ("Retry failed charges", "Refunds"))
    sessions = {t: log.emit("session.started", log.agent("p_luis"),
                            {"task": t, "trace_level": 2})["id"] for t in (retry, refund)}
    for name in ("c1", "c2"):
        commit_delivery(log, name, session=sessions[retry])
    for name in ("c3", "c4"):
        commit_delivery(log, name, session=sessions[refund])
    pr_delivery(log, "pr_opened", 482, ["c1", "c2"])
    pr_delivery(log, "pr_merged", 482, ["c1", "c2", "m1"], merge_commit=sha("m1"))
    pr_delivery(log, "pr_opened", 485, ["c3", "c4"])
    merged = pr_delivery(log, "pr_merged", 485, ["c3", "c4", "m4"], merge_commit=sha("m4"))
    every = define_rule(log, GREEN_CI)
    only_cla = define_rule(log, {**GREEN_CI, "workflow": "CLA"})
    every_gate = configure_gate(log, [every], point="close")
    cla_gate = configure_gate(log, [only_cla], point="close")
    green = ci_evidence(log, 7101, "c2", workflow="CI")
    cancelled = ci_evidence(log, 7102, "c2", "cancelled", workflow="CI")
    cla_cancelled = ci_evidence(log, 7103, "c1", "cancelled", workflow="CLA")
    on_head = ci_evidence(log, 7104, "c4", workflow="CI")
    on_main = ci_evidence(log, 7105, "m4", "failure", workflow="CI")
    earlier = ci_evidence(log, 7106, "c3", "failure", workflow="e2e diagnostics")
    pr482 = {"kind": "pr", "repo": API, "number": 482}
    scenario(
        "evidence_merge_commit_and_cancelled_runs",
        "Which evidence of a PR a requires_evidence rule reads (spec questions 0031 and "
        "0032). The PR's commits are its commit anchors and its merge commit: on PR 485, "
        "CI on the merge commit (CI on main after the merge) failed after a green run on "
        "the head, and a workflow that ran only on an earlier commit failed; both fail the "
        "task. Evidence whose result is cancelled is not read: on PR 482, the CI run "
        "cancelled after a green one leaves the green one the latest, and the CLA "
        "workflow, whose only run was cancelled, is no group, so the task passes; the rule "
        "narrowed to CLA finds no evidence and fails with missing.",
        log,
        [{"until": merged, "expect": {"prs": {
            f"pr:{API}#485": {"state": "merged", "commits": commits_of("c3", "c4", "m4")}}}}],
        {"prs": {f"pr:{API}#482": {"evidence": [green, cancelled, cla_cancelled]},
                 f"pr:{API}#485": {"evidence": [on_head, on_main, earlier]}},
         "evidence": {cancelled: {"kind": "ci", "result": "cancelled", "workflow": "CI"}},
         "tasks": {retry: {"state": "in_review"}, refund: {"state": "in_review"}},
         "conflicts": [], "invalid_by_authority": []},
        [{"gate": every_gate, "target": retry, "expect": {
            "rule_versions": [every], "evidence": [green], "result": "passed",
            "violations": []}},
         {"gate": cla_gate, "target": retry, "expect": {
             "rule_versions": [only_cla], "evidence": [], "result": "failed",
             "violations": [{"rule": only_cla, "kind": "requires_evidence",
                             "reason": "missing", "anchors": [pr482]}]}},
         {"gate": every_gate, "target": refund, "expect": {
             "rule_versions": [every], "evidence": sorted([on_main, earlier]),
             "result": "failed", "violations": sorted([
                 {"rule": every, "kind": "requires_evidence", "reason": "result",
                  "evidence": on_main, "found": "failure", "anchors": ci_refs(7105, "m4")},
                 {"rule": every, "kind": "requires_evidence", "reason": "result",
                  "evidence": earlier, "found": "failure", "anchors": ci_refs(7106, "c3")}],
                 key=ref.canonical_bytes)}}],
    )


def threshold_new_counts() -> None:
    log = base_team()
    init = initiative(log, [API])
    t = task(log, init, "Retry failed charges")
    session = log.emit("session.started", log.agent("p_luis"), {"task": t, "trace_level": 2})["id"]
    for name in ("c1", "c2"):
        commit_delivery(log, name, session=session)
    pr_delivery(log, "pr_opened", 482, ["c1"])
    pr_delivery(log, "pr_opened", 483, ["c2"])
    no_new_errors = define_rule(log, {"kind": "threshold", "source": "semgrep",
                                      "metric": "new.error", "op": "==", "value": 0})
    gate = configure_gate(log, [no_new_errors], point="close")

    def refs(commit: str) -> list[dict]:
        return [{"kind": "commit", "repo": API, "sha": sha(commit)},
                {"kind": "file", "repo": API, "path": "app/handlers.py", "commit": sha(commit),
                 "line": 16}]

    def analysis(commit: str, new: int, **extra) -> str:
        return log.emit("evidence.recorded", log.system("n_ci", "sarif"), {
            "kind": "analysis", "result": "completed", "source": "semgrep",
            "counts": {"error": 2, "warning": 1, "note": 0, "none": 0}, "new": new,
            "repo": API, "ref": f"{sha(commit)}/sha256:{sha256_hex(commit + str(new))}",
            "refs": refs(commit), **extra})["id"]

    clean = analysis("c1", 1, new_counts={"error": 0, "warning": 1, "note": 0, "none": 0})
    older = analysis("c2", 0)
    latest = analysis("c2", 1, new_counts={"error": 1, "warning": 0, "note": 0, "none": 0})
    scenario(
        "threshold_new_counts",
        "Analysis evidence may carry new_counts, its new results by SARIF level, and anchors "
        "with a line. A threshold rule on new.<level> compares that level of new_counts in "
        "the latest analysis of its source, on each PR of the task: PR 482 has no new error, "
        "the latest analysis of PR 483 has one. A re-run that reads an analysis without "
        "new_counts reports it missing.",
        log,
        [],
        {"evidence": {clean: {"new": 1, "new_counts": {"error": 0, "warning": 1, "note": 0,
                                                       "none": 0}, "anchors": refs("c1")},
                      older: {"new_counts": None}},
         "prs": {f"pr:{API}#483": {"evidence": [older, latest]}},
         "conflicts": [], "invalid_by_authority": []},
        [{"gate": gate, "target": t, "expect": {
            "rule_versions": [no_new_errors], "evidence": sorted([clean, latest]),
            "result": "failed", "violations": [
                {"rule": no_new_errors, "kind": "threshold", "reason": "threshold",
                 "evidence": latest, "found": 1, "anchors": refs("c2")}]}},
         {"gate": gate, "target": t, "evidence": [clean, older], "expect": {
             "rule_versions": [no_new_errors], "evidence": sorted([clean, older]),
             "result": "failed", "violations": [
                 {"rule": no_new_errors, "kind": "threshold", "reason": "missing",
                  "evidence": older, "anchors": refs("c2")}]}}],
    )


def pr_closed_without_merge() -> None:
    log = base_team()
    init = initiative(log, [API])
    t = task(log, init, "Retry failed charges")
    session = log.emit("session.started", log.agent("p_luis"), {"task": t, "trace_level": 2})["id"]
    commit_delivery(log, "c1", session=session)
    opened = pr_delivery(log, "pr_opened", 482, ["c1"])
    closed = pr_delivery(log, "pr_closed", 482, [])
    commit_delivery(log, "c2", session=session)
    reopened_work = pr_delivery(log, "pr_opened", 483, ["c2"])
    pr_delivery(log, "pr_merged", 483, ["c2", "m2"], merge_commit=sha("m2"))
    scenario(
        "pr_closed_without_merge",
        "A PR closed without merge does not count among its task's PRs: the task goes back "
        "to in_progress, and is done when its other PR merges.",
        log,
        [
            {"until": opened, "expect": {"tasks": {t: {"state": "in_review"}}}},
            {"until": closed, "expect": {"tasks": {t: {"state": "in_progress", "prs": []}}}},
            {"until": reopened_work, "expect": {"tasks": {t: {"state": "in_review"}}}},
        ],
        {"tasks": {t: {"state": "done", "prs": [
            {"repo": API, "number": 483, "state": "merged", "merge_commit": sha("m2")}]}},
         "initiatives": {init: {"state": "done"}},
         "conflicts": [], "invalid_by_authority": []},
    )


def squash_commit_two_tasks() -> None:
    log = base_team()
    init = initiative(log, [API])
    first = task(log, init, "Retry failed charges")
    second = task(log, init, "Alert on repeated failures")
    sessions = [log.emit("session.started", log.agent("p_luis"),
                         {"task": t, "trace_level": 2})["id"] for t in (first, second)]
    squash = commit_delivery(log, "squash", session=sessions[0], sessions=sessions)
    opened = pr_delivery(log, "pr_opened", 90, ["squash"])
    pr_delivery(log, "pr_merged", 90, ["squash"], merge_commit=sha("squash"))
    scenario(
        "squash_commit_two_tasks",
        "A squash commit carries the Agatha-Session trailers of two sessions on two tasks: "
        "the commit delivery lists both in sessions, and its PR references both tasks.",
        log,
        [
            {"until": squash, "expect": {"tasks": {first: {"state": "in_progress"},
                                                   second: {"state": "in_progress"}}}},
            {"until": opened, "expect": {"tasks": {first: {"state": "in_review"},
                                                   second: {"state": "in_review"}}}},
        ],
        {"tasks": {first: {"state": "done"}, second: {"state": "done"}},
         "initiatives": {init: {"state": "done"}},
         "conflicts": [], "invalid_by_authority": []},
    )


def ci_evidence_under_pr_tasks() -> None:
    log = base_team()
    init = initiative(log, [API])
    linked, direct = task(log, init, "Retry failed charges"), task(log, init, "Rate limiter")
    session = log.emit("session.started", log.agent("p_luis"),
                       {"task": linked, "trace_level": 2})["id"]
    commit_delivery(log, "c1", session=session)
    pr_delivery(log, "pr_opened", 501, ["c1"])
    pr_delivery(log, "pr_opened", 502, ["c2"], task=direct)
    pr_delivery(log, "pr_opened", 503, ["c3"], task=linked)
    pr_delivery(log, "pr_closed", 503, [])
    on_c1 = ci_evidence(log, 7001, "c1")
    on_c2 = ci_evidence(log, 7002, "c2", "failure")
    on_closed = ci_evidence(log, 7003, "c3")
    tests = log.emit("evidence.recorded", log.agent("p_luis"), {
        "kind": "tests", "result": "passed", "refs": [], "session": session})["id"]
    pr_delivery(log, "pr_merged", 502, ["c2", "m2"], merge_commit=sha("m2"))
    on_merge = ci_evidence(log, 7004, "m2")
    scenario(
        "ci_evidence_under_pr_tasks",
        "Evidence anchored to a commit is listed under the tasks of the PRs containing that "
        "commit (their commit anchors and merge commit), besides the task of its task or "
        "session field. A PR closed without merge links no evidence. CI evidence carries "
        "repo and ref.",
        log,
        [],
        {"tasks": {linked: {"evidence": [on_c1, tests]},
                   direct: {"evidence": [on_c2, on_merge]}},
         "evidence": {on_c1: {"kind": "ci", "result": "success", "task": None},
                      on_closed: {"kind": "ci", "result": "success"},
                      tests: {"task": linked}},
         "conflicts": [], "invalid_by_authority": []},
    )


def session_summary_suppression() -> None:
    log = base_team()
    seed = hashlib.sha256(b"agatha-test-key:x25519:k_luis_mac_x25519").digest()
    public = X25519PrivateKey.from_private_bytes(seed).public_key().public_bytes_raw()
    log.emit("key.registered", log.person("p_luis"), {
        "key": "k_luis_mac_x25519", "key_class": "encryption", "person": "p_luis",
        "public_key": b64url(public), "node": "n_luis_mac"})
    init = initiative(log, [API])
    t = task(log, init, "Record session summaries")
    session = log.emit("session.started", log.agent("p_luis"), {"task": t, "trace_level": 2})["id"]
    ciphertext = b"agatha-test-ciphertext:session-summary"
    key_scope = "ks_" + hashlib.sha256(b"agatha-test:key-scope").hexdigest()[:32]
    content = {"hash": "sha256:" + hashlib.sha256(ciphertext).hexdigest(),
               "cipher": "aes-256-gcm", "key_scope": key_scope}
    ended = log.emit("session.ended", log.agent("p_luis"), {"session": session},
                     content=content)["id"]
    log.emit("content.suppressed", log.person("p_luis"), {"key_scope": key_scope})
    summary = {"hash": content["hash"], "key_scope": key_scope}
    scenario(
        "session_summary_suppression",
        "A node's encryption key (class encryption, registered with the person's passkey) and "
        "a session whose session.ended carries a summary in separable content. The session "
        "shows the content; suppressing its key scope marks it suppressed and changes nothing "
        "else: the session stays ended, the task in progress, the key registered.",
        log,
        [{"until": ended, "expect": {
            "keys": {"k_luis_mac_x25519": {"key_class": "encryption", "person": "p_luis",
                                           "node": "n_luis_mac"}},
            "sessions": {session: {"state": "ended", "ended_by": ended,
                                   "content": dict(summary, suppressed=False)}},
            "tasks": {t: {"state": "in_progress"}},
            "suppressed_scopes": [], "invalid_by_authority": []}}],
        {"keys": {"k_luis_mac_x25519": {"key_class": "encryption", "revoked_by": None}},
         "sessions": {session: {"state": "ended", "ended_by": ended,
                                "content": dict(summary, suppressed=True)}},
         "tasks": {t: {"state": "in_progress"}},
         "suppressed_scopes": [key_scope], "conflicts": [], "invalid_by_authority": []},
    )


def batch_signature() -> None:
    def work(batched: bool) -> tuple[LogBuilder, str, str, list[dict]]:
        log = base_team()
        with log.emit_batch() if batched else contextlib.nullcontext() as batch:
            init = initiative(log, [API])
            t = task(log, init, "Retry failed charges")
        return log, init, t, batch or []

    log, init, t, batch = work(batched=True)
    singles, *_ = work(batched=False)
    assert [e["id"] for e in log.events] == [e["id"] for e in singles.events]
    assert [e["parents"] for e in batch] == [log.by_id[init]["parents"], [init]]

    def propose(subject: str) -> str:
        return log.emit("decision.proposed", log.agent("p_luis"), {
            "subject": subject, "alternatives": ["postgres", "sqlite"], "recommended": 1,
            "scope": "team", "anchors": []})["id"]

    database = propose("Database for the node")
    cache = propose("Cache for the node")
    with log.emit_batch(withhold=1) as decisions:
        signed = log.emit("decision.signed", log.person("p_luis"),
                          {"proposal": database, "choice": 1})["id"]
        log.emit("decision.signed", log.person("p_luis"), {"proposal": cache, "choice": 0})
    unpublished = decisions[1]["id"]
    assert log.by_id[signed]["signature"]["batch"] == sorted([signed, unpublished])
    assert unpublished not in log.by_id
    scenario(
        "batch_signature",
        "Person events signed in batches (webauthn-es256-batch): one assertion over the sorted "
        "ids of a batch, carried by every event of it. A chained batch (initiative.created, "
        "then task.created with the initiative as parent) gives the ids and the state that "
        "single signatures give. A batch of two decision.signed of which only the first is "
        "published: it is valid alone and signs its decision; the other decision stays "
        "proposed, since a batch is not atomic.",
        log,
        [{"until": t, "expect": {
            "initiatives": {init: {"state": "open"}}, "tasks": {t: {"state": "open"}},
            "invalid_by_authority": []}},
         {"until": cache, "expect": {"decisions": {database: {"state": "proposed"},
                                                   cache: {"state": "proposed"}}}}],
        {"initiatives": {init: {"state": "open"}}, "tasks": {t: {"state": "open"}},
         "decisions": {database: {"state": "signed", "choice": 1},
                       cache: {"state": "proposed", "choice": None}},
         "conflicts": [], "invalid_by_authority": []},
    )


def invitation_batch() -> None:
    log = base_team()
    with log.emit_batch() as ana:
        log.add_person("p_luis", "p_ana")
        log.grant("p_luis", "p_ana", "dev")
        log.grant("p_luis", "p_ana", "decider")
    ana_added, ana_dev, ana_decider = (e["id"] for e in ana)
    assert ana[1]["parents"] == [ana_added] and ana[2]["parents"] == [ana_dev]
    with log.emit_batch(withhold=1) as bea:
        log.add_person("p_luis", "p_bea")
        log.grant("p_luis", "p_bea", "dev")
    bea_added = bea[0]["id"]
    start = log.heads()
    with log.emit_batch() as pair:
        for person in ("p_cai", "p_dan"):
            log.emit("person.added", log.person("p_luis"),
                     {"person": person, "name": person.removeprefix("p_").title()},
                     parents=start)
        log.grant("p_luis", "p_cai", "dev", parents=[pair[0]["id"]])
    shape = [e["id"] for e in pair]
    scenario(
        "invitation_batch",
        "Invitation batches (spec section 3, decision e8b629c5): an admin adds p_ana and "
        "grants her dev and decider with one assertion, a chain person.added <- role.granted "
        "<- role.granted. Up to her person.added alone the batch is not whole in the log "
        "(`batch_incomplete`); with the whole batch she is a person with both roles. p_bea's "
        "batch is published without its role.granted: her person.added never counts "
        "(`batch_incomplete`). A batch with two concurrent person.added (p_cai, p_dan) and a "
        "role.granted of p_cai adds no one (`batch_shape`).",
        log,
        [{"until": ana_added, "expect": {
            "persons": {"p_ana": None},
            "invalid_by_authority": [{"event": ana_added, "reason": "batch_incomplete"}]}},
         {"until": ana_decider, "expect": {
             "persons": {"p_ana": {"added_by": ana_added}},
             "roles": {"p_ana": {"team": ["decider", "dev"]}},
             "invalid_by_authority": []}}],
        {"persons": {"p_ana": {"added_by": ana_added}, "p_bea": None, "p_cai": None,
                     "p_dan": None},
         "roles": {"p_ana": {"team": ["decider", "dev"]}, "p_bea": None, "p_cai": None},
         "invalid_by_authority": sorted(
             [{"event": bea_added, "reason": "batch_incomplete"}]
             + [{"event": e, "reason": "batch_shape"} for e in shape],
             key=lambda x: x["event"])},
    )


# --------------------------------------------------------------------------
# Task briefs, task updates and task -> decision links (spec section 6 "Tasks",
# section 9 "Tasks", appendix A "Tasks")
# --------------------------------------------------------------------------


def separable(name: str, key_scope: str) -> dict:
    """The `content` of an event whose ciphertext is a fixed test string."""
    ciphertext = ("agatha-test-ciphertext:" + name).encode()
    return {"hash": "sha256:" + hashlib.sha256(ciphertext).hexdigest(),
            "cipher": "aes-256-gcm", "key_scope": key_scope}


def shown(content: dict, event: str | None = None, suppressed: bool = False) -> dict:
    """Separable content as the State shows it; with `event`, a brief."""
    out = {"hash": content["hash"], "key_scope": content["key_scope"], "suppressed": suppressed}
    return out if event is None else {"event": event, **out}


def propose_decision(log: LogBuilder, subject: str, scope: str = "team", **kw) -> str:
    return log.emit("decision.proposed", log.agent("p_luis"), {
        "subject": subject, "alternatives": ["postgres", "sqlite"], "recommended": 1,
        "scope": scope, "anchors": []}, **kw)["id"]


def task_implements() -> None:
    log = base_team()
    billing = initiative(log, [API])
    search = log.emit("initiative.created", log.person("p_luis"),
                      {"title": "Search", "repos": [WEB], "priority": 2})["id"]
    store = propose_decision(log, "Database for the node")
    index = propose_decision(log, "Search index", scope=search)
    signed = log.emit("decision.signed", log.person("p_luis"),
                      {"proposal": store, "choice": 1})["id"]
    proposal = log.emit("task.proposed", log.agent("p_luis"), {
        "initiative": billing, "title": "Store charges in SQLite", "implements": [store]})["id"]
    t = log.emit("task.created", log.person("p_luis"), {
        "initiative": billing, "title": "Store charges in SQLite", "proposal": proposal})["id"]
    other = log.emit("task.created", log.person("p_luis"), {
        "initiative": billing, "title": "Index charges",
        "implements": sorted([store, index])})["id"]
    unknown = log.emit("task.created", log.person("p_luis"), {
        "initiative": billing, "title": "Not a decision", "implements": [billing]})["id"]
    replaced = log.emit("task.updated", log.person("p_luis"),
                        {"task": other, "changes": {"implements": [index]}})["id"]
    session = log.emit("session.started", log.agent("p_luis"), {"task": t, "trace_level": 2})["id"]
    log.emit("delivery.observed", log.system("n_ci"), {
        "kind": "pr_opened", "repo": API, "ref": 12, "task": t,
        "anchors": [{"kind": "pr", "repo": API, "number": 12}]})
    merged = log.emit("delivery.observed", log.system("n_ci"), {
        "kind": "pr_merged", "repo": API, "ref": 12, "merge_commit": sha("m12"),
        "anchors": [{"kind": "pr", "repo": API, "number": 12}]})["id"]
    late = log.emit("task.created", log.person("p_luis"), {
        "initiative": billing, "title": "Migrate old charges", "implements": [store]})["id"]
    log.emit("task.cancelled", log.person("p_luis"), {"task": late})
    cleared = log.emit("task.updated", log.person("p_luis"),
                       {"task": other, "changes": {"implements": []}})["id"]
    scenario(
        "task_implements",
        "Tasks name the decisions they apply in implements (sorted decision ids), whatever "
        "the decisions' scope. A task accepting a proposal inherits its implements; a "
        "task.updated replaces the list, and an empty list clears it. A task naming an entity "
        "that is not a decision is invalid by authority (reference_unknown). A decision lists "
        "the tasks naming it in implemented_by, in creation order, cancelled ones included; "
        "its implementation over the tasks not cancelled goes pending -> in_progress (a session "
        "started) -> done (the task's PR merged, no close gate), back to in_progress when a "
        "new task names it, done again when that task is cancelled, and is absent without "
        "such tasks.",
        log,
        [
            {"until": signed, "expect": {"decisions": {store: {
                "state": "signed", "implemented_by": [], "implementation": None}}}},
            {"until": t, "expect": {
                "task_proposals": {proposal: {"state": "accepted", "task": t,
                                              "implements": [store]}},
                "tasks": {t: {"implements": [store], "state": "open"}},
                "decisions": {store: {"implemented_by": [t], "implementation": "pending"}}}},
            {"until": other, "expect": {"decisions": {
                store: {"implemented_by": [t, other], "implementation": "pending"},
                index: {"state": "proposed", "implemented_by": [other],
                        "implementation": "pending"}}}},
            {"until": replaced, "expect": {
                "tasks": {other: {"implements": [index]}},
                "decisions": {store: {"implemented_by": [t]},
                              index: {"implemented_by": [other]}}}},
            {"until": session, "expect": {"decisions": {store: {
                "implementation": "in_progress"}}}},
            {"until": merged, "expect": {
                "tasks": {t: {"state": "done"}},
                "decisions": {store: {"implemented_by": [t], "implementation": "done"}}}},
            {"until": late, "expect": {"decisions": {store: {
                "implemented_by": [t, late], "implementation": "in_progress"}}}},
            {"until": cleared, "expect": {"decisions": {index: {
                "implemented_by": [], "implementation": None}}}},
        ],
        {"tasks": {t: {"state": "done", "implements": [store]},
                   other: {"state": "open", "implements": []},
                   late: {"state": "cancelled", "implements": [store]}},
         "decisions": {store: {"state": "signed", "implemented_by": [t, late],
                               "implementation": "done"},
                       index: {"implemented_by": [], "implementation": None}},
         "conflicts": [],
         "invalid_by_authority": [{"event": unknown, "reason": "reference_unknown"}]},
    )


def decision_returns() -> None:
    log = base_team()
    billing = initiative(log, [API])
    luis = log.person("p_luis")
    before_store = log.heads()
    store = propose_decision(log, "Database for the node")
    log.emit("decision.signed", luis, {"proposal": store, "choice": 1})
    index = propose_decision(log, "Search index")
    log.emit("decision.signed", luis, {"proposal": index, "choice": 0})
    cache = propose_decision(log, "Cache")  # never signed

    def merged_task(title: str, implements: list[str], number: int) -> str:
        t = log.emit("task.created", luis, {
            "initiative": billing, "title": title, "implements": implements})["id"]
        log.emit("delivery.observed", log.system("n_ci"), {
            "kind": "pr_merged", "repo": API, "ref": number, "task": t,
            "merge_commit": sha(f"m{number}"),
            "anchors": [{"kind": "pr", "repo": API, "number": number}]})
        return t

    stored = merged_task("Store charges in SQLite", [store], 1)
    indexed = merged_task("Index charges", [index], 2)
    cached = merged_task("Cache charges", [cache], 3)

    def returning(target: str, numbers: list[int], **kw) -> str:
        anchors = []
        for number in numbers:
            anchors += [{"kind": "commit", "repo": API, "sha": sha(f"m{number}")},
                        {"kind": "pr", "repo": API, "number": number}]
        return log.emit("decision.proposed", luis, {
            "subject": "Return to the database decision",
            "alternatives": ["Revert the merges after its point, newest first"],
            "recommended": 0, "scope": "team", "returns_to": target, "anchors": anchors},
            **kw)["id"]

    outside = returning(store, [3, 2], parents=before_store)
    unsigned = returning(cache, [3, 2])
    not_a_decision = returning(stored, [3, 2])
    back = returning(store, [3, 2])
    signed = log.emit("decision.signed", luis, {"proposal": back, "choice": 0})["id"]
    reverting = log.emit("task.created", luis, {
        "initiative": billing, "title": "Return to the database decision",
        "implements": [back]})["id"]
    session = log.emit("session.started", log.agent("p_luis"),
                       {"task": reverting, "trace_level": 2})["id"]
    reverted = log.emit("delivery.observed", log.system("n_ci"), {
        "kind": "pr_merged", "repo": API, "ref": 4, "task": reverting,
        "merge_commit": sha("m4"),
        "anchors": [{"kind": "pr", "repo": API, "number": 4}]})["id"]
    scenario(
        "decision_returns",
        "A return (spec section 6, \"Returns\") is a decision.proposed whose returns_to names "
        "a decision signed in its causal history, and whose commit anchors name the merge "
        "commits to revert. A return to a decision outside its causal history, to one not "
        "signed, or to a task is invalid by authority (reference_unknown). reverted_by lists "
        "the return on each decision whose tasks' merge commits it names (Search index, "
        "through PR 2; Cache, through PR 3, though never signed) once the return's "
        "implementation is done: not while its task is open or in progress. The decision it "
        "returns to (PR 1, not named) is not reverted, and every decision shows "
        "reverted_by, [] when none.",
        log,
        [
            {"until": signed, "expect": {"decisions": {
                back: {"state": "signed", "returns_to": store, "reverted_by": [],
                       "implementation": None},
                store: {"returns_to": None, "reverted_by": []},
                index: {"reverted_by": []},
                cache: {"reverted_by": []}}}},
            {"until": session, "expect": {"decisions": {
                back: {"implementation": "in_progress"},
                index: {"reverted_by": []}}}},
            {"until": reverted, "expect": {"decisions": {
                back: {"implementation": "done"},
                index: {"reverted_by": [back]}}}},
        ],
        {"tasks": {stored: {"state": "done"}, indexed: {"state": "done"},
                   cached: {"state": "done"}, reverting: {"state": "done"}},
         "decisions": {
             store: {"state": "signed", "returns_to": None, "reverted_by": []},
             index: {"state": "signed", "returns_to": None, "reverted_by": [back]},
             cache: {"state": "proposed", "returns_to": None, "reverted_by": [back]},
             back: {"state": "signed", "returns_to": store, "reverted_by": [],
                    "implemented_by": [reverting], "implementation": "done"},
             outside: None, unsigned: None, not_a_decision: None},
         "conflicts": [],
         "invalid_by_authority": sorted_entries(
             [{"event": e, "reason": "reference_unknown"}
              for e in (outside, unsigned, not_a_decision)])},
    )


def tracker_task_updates() -> None:
    log = base_team()
    log.register_node_key("p_luis", "k_shortcut", node="n_shortcut")
    shortcut = log.system("n_shortcut", "shortcut")
    story = {"kind": "tracker", "system": "shortcut", "type": "story", "id": 123}
    other_story = {"kind": "tracker", "system": "shortcut", "type": "story", "id": 999}
    key_scope = "ks_" + sha256_hex("agatha-test:tracker-briefs")[:32]
    first, second = separable("story-123:v1", key_scope), separable("story-123:v2", key_scope)
    init = initiative(log, [API])
    decision = propose_decision(log, "Retry policy")
    proposal = log.emit("task.proposed", shortcut, {
        "initiative": init, "title": "Retry failed charges", "anchors": [story]},
        content=first)["id"]
    untracked = log.emit("task.proposed", shortcut, {
        "initiative": init, "title": "A story without its anchor", "anchors": []})["id"]
    t = log.emit("task.created", log.person("p_luis"), {
        "initiative": init, "title": "Retry failed charges", "proposal": proposal})["id"]
    updated = log.emit("task.updated", shortcut, {
        "task": t, "changes": {"title": "Retry failed charges twice"}, "anchors": [story]},
        content=second)["id"]
    another_item = log.emit("task.updated", shortcut, {
        "task": t, "changes": {"title": "Another story"}, "anchors": [other_story]})["id"]
    linking = log.emit("task.updated", shortcut, {
        "task": t, "changes": {"implements": [decision]}, "anchors": [story]})["id"]
    plain = task(log, init, "Written by hand")
    not_proposed = log.emit("task.updated", shortcut, {
        "task": plain, "changes": {"title": "Taken over"}, "anchors": [story]})["id"]
    log.emit("task.updated", log.person("p_luis"), {"task": t, "changes": {"implements": [decision]}})
    scenario(
        "tracker_task_updates",
        "A connector (system actor, source shortcut) proposes a task naming its story with a "
        "tracker anchor, the story's description as the brief; a proposal without a tracker "
        "anchor is invalid by authority (not_tracked). A person accepts it: the task keeps the "
        "proposal's tracker anchors and brief. The connector then updates the task's title and "
        "brief with a task.updated anchored to the same story. Updates anchored to another "
        "story, or on a task that accepted no proposal of that story, are not_tracked; a "
        "connector never changes implements (role_missing); a dev does.",
        log,
        [
            {"until": proposal, "expect": {"task_proposals": {proposal: {
                "state": "proposed", "proposed_by": {"node": "n_shortcut", "source": "shortcut"},
                "implements": [], "tracker": [story], "content": shown(first)}}}},
            {"until": t, "expect": {
                "task_proposals": {proposal: {"state": "accepted", "task": t}},
                "tasks": {t: {"title": "Retry failed charges", "tracker": [story],
                              "implements": [], "brief": shown(first, proposal)}},
                "invalid_by_authority": [{"event": untracked, "reason": "not_tracked"}]}},
            {"until": updated, "expect": {"tasks": {t: {
                "title": "Retry failed charges twice", "brief": shown(second, updated)}}}},
        ],
        {"tasks": {t: {"title": "Retry failed charges twice", "tracker": [story],
                       "implements": [decision], "brief": shown(second, updated)},
                   plain: {"title": "Written by hand", "tracker": [], "implements": [],
                           "brief": None}},
         "decisions": {decision: {"implemented_by": [t], "implementation": "pending"}},
         "conflicts": [],
         "invalid_by_authority": sorted_entries([
             {"event": untracked, "reason": "not_tracked"},
             {"event": another_item, "reason": "not_tracked"},
             {"event": linking, "reason": "role_missing"},
             {"event": not_proposed, "reason": "not_tracked"}])},
    )


def task_briefs() -> None:
    log = base_team()
    init = initiative(log, [API])
    team_scope = "ks_" + sha256_hex("agatha-test:team-scope")[:32]
    billing_scope = "ks_" + sha256_hex("agatha-test:billing-scope")[:32]
    plan, rationale = separable("plan", billing_scope), separable("rationale", team_scope)
    proposed, edited = separable("proposed", billing_scope), separable("edited", billing_scope)
    own = separable("own", billing_scope)
    planned = log.emit("initiative.updated", log.person("p_luis"),
                       {"initiative": init, "changes": {}}, content=plan)["id"]
    log.emit("initiative.updated", log.person("p_luis"),
             {"initiative": init, "changes": {"title": "Payment retries v2"}})
    decision = propose_decision(log, "Retry policy", content=rationale)
    proposal = log.emit("task.proposed", log.agent("p_luis"), {
        "initiative": init, "title": "Retry failed charges"}, content=proposed)["id"]
    t = log.emit("task.created", log.person("p_luis"), {
        "initiative": init, "title": "Retry failed charges", "proposal": proposal})["id"]
    revised = log.emit("task.updated", log.person("p_luis"),
                       {"task": t, "changes": {}}, content=edited)["id"]
    retitled = log.emit("task.updated", log.person("p_luis"),
                        {"task": t, "changes": {"title": "Retry failed charges once"}})["id"]
    written = log.emit("task.created", log.person("p_luis"), {
        "initiative": init, "title": "Alert on retries"}, content=own)["id"]
    plain = task(log, init, "No brief")
    log.emit("content.suppressed", log.person("p_luis"), {"key_scope": billing_scope})
    scenario(
        "task_briefs",
        "Briefs are separable content (kinds task.brief, initiative.brief, decision.rationale; "
        "the projection never decrypts them). A task's brief is the content of the latest "
        "event that carries one among its task.updated, its task.created and the proposal it "
        "accepted: inherited from the proposal, then replaced by a task.updated whose changes "
        "are empty; a later task.updated without content keeps it. A task created with its "
        "own content shows it; a task without any shows none. An initiative's brief comes from "
        "initiative.updated (changes {} when only the brief changes); a decision shows its "
        "rationale as its content. Suppressing the initiative's key scope marks its briefs "
        "suppressed and leaves the decision's rationale, in the team scope, readable.",
        log,
        [
            {"until": t, "expect": {
                "initiatives": {init: {"title": "Payment retries v2",
                                       "brief": shown(plan, planned)}},
                "decisions": {decision: {"content": shown(rationale)}},
                "task_proposals": {proposal: {"content": shown(proposed)}},
                "tasks": {t: {"brief": shown(proposed, proposal), "content": None}}}},
            {"until": revised, "expect": {"tasks": {t: {"brief": shown(edited, revised)}}}},
            {"until": retitled, "expect": {"tasks": {t: {
                "title": "Retry failed charges once", "brief": shown(edited, revised)}}}},
        ],
        {"initiatives": {init: {"state": "open", "brief": shown(plan, planned, True)}},
         "decisions": {decision: {"state": "proposed", "content": shown(rationale)}},
         "task_proposals": {proposal: {"content": shown(proposed, suppressed=True)}},
         "tasks": {t: {"state": "open", "brief": shown(edited, revised, True)},
                   written: {"state": "open", "brief": shown(own, written, True)},
                   plain: {"state": "open", "brief": None}},
         "suppressed_scopes": [billing_scope],
         "conflicts": [], "invalid_by_authority": []},
    )


# --------------------------------------------------------------------------
# Organizations and projects (spec section 6, "Organizations and projects")
# --------------------------------------------------------------------------

ORG = "org_acme"
KYC = "github.com/org/kyc"
KYC_DOCS = "github.com/org/kyc-docs"


def replica(event: dict) -> dict:
    return {"organization": ORG, "event": event["id"]}


def organization_log() -> dict[str, dict]:
    """The organization log the project scenarios replicate from; returns its events by
    name."""
    log = LogBuilder(team=ORG)
    luis = log.person("p_luis")
    found: dict[str, dict] = {}
    found["created"] = log.create_team("p_luis", "Acme", type_="organization.created")
    found["ana_added"] = log.add_person("p_luis", "p_ana")
    found["ana_key"] = log.register_presence_key("p_luis", "p_ana")
    found["bob_added"] = log.add_person("p_luis", "p_bob")
    found["bob_key"] = log.register_presence_key("p_luis", "p_bob")
    found["bob_observer"] = log.grant("p_luis", "p_bob", "observer", scope="organization")

    def project_event(type_: str, data: dict, actor: dict = luis) -> dict:
        return log.emit(type_, actor, data)

    found["payments"] = project_event("project.created", {
        "project": "tm_payments", "name": "Payments", "repos": [API, WEB],
        "log": "payments-log"})
    found["kyc"] = project_event("project.created", {
        "project": "tm_kyc", "name": "KYC", "repos": [KYC], "log": "kyc-log"})
    found["kyc_twice"] = project_event("project.created", {
        "project": "tm_kyc", "name": "KYC again", "repos": [KYC_DOCS], "log": "kyc-2"})
    found["repo_taken"] = project_event("project.created", {
        "project": "tm_cards", "name": "Cards", "repos": [API], "log": "cards-log"})
    found["by_observer"] = project_event("project.created", {
        "project": "tm_cards", "name": "Cards", "repos": ["github.com/org/cards"],
        "log": "cards-log"}, log.person("p_bob"))
    found["docs_added"] = project_event("project.repo_added", {"project": "tm_kyc",
                                                               "repo": KYC_DOCS})
    found["added_twice"] = project_event("project.repo_added", {"project": "tm_kyc",
                                                                "repo": KYC})
    found["unknown_project"] = project_event("project.repo_added", {
        "project": "tm_cards", "repo": "github.com/org/cards"})
    found["web_removed"] = project_event("project.repo_removed", {"project": "tm_payments",
                                                                  "repo": WEB})
    found["removed_twice"] = project_event("project.repo_removed", {"project": "tm_payments",
                                                                    "repo": WEB})
    found["docs_removed"] = project_event("project.repo_removed", {"project": "tm_kyc",
                                                                   "repo": KYC_DOCS})
    found["last_removed"] = project_event("project.repo_removed", {"project": "tm_kyc",
                                                                   "repo": KYC})
    found["archived"] = project_event("project.archived", {"project": "tm_payments"})
    found["after_archive"] = project_event("project.repo_added", {"project": "tm_payments",
                                                                  "repo": WEB})
    found["archived_twice"] = project_event("project.archived", {"project": "tm_payments"})
    found["cards"] = project_event("project.created", {
        "project": "tm_cards", "name": "Cards", "repos": [API], "log": "cards-log"})
    found["team_scope"] = log.grant("p_luis", "p_ana", "dev")
    found["signal"] = log.emit("signal.raised", luis, {
        "severity": 1, "reason": "Posted to the organization log", "anchors": []})
    found["replica_here"] = log.emit("person.added", luis, {
        "person": "p_carla", "name": "Carla", "replicates": replica(found["ana_added"])})
    found["ana_revoked"] = log.emit("key.revoked", luis, {"key": "k_ana_passkey"})
    named = {e["id"]: e for e in found.values()}
    assert len(named) == len(found)
    scenario(
        "organization_log",
        "An organization log starts with organization.created; its creator holds admin at "
        "scope organization. Organization admins create projects with one or more repos, "
        "add and remove repos and archive projects; a project id is created once, a repo "
        "belongs to one active project, a project keeps at least one repo, and an archived "
        "project changes no more and frees its repos. Scope team, work events and replicas "
        "have no place in an organization log.",
        log,
        [{"until": found["docs_added"]["id"],
          "expect": {"projects": {"tm_kyc": {"repos": [KYC, KYC_DOCS]}}}}],
        {"organization": {"id": ORG, "event": found["created"]["id"], "created_by": "p_luis",
                          "name": "Acme", "webauthn_origins": [log.origin]},
         "team": None,
         "persons": {"p_ana": {"added_by": found["ana_added"]["id"]}, "p_carla": None},
         "roles": {"p_luis": {"organization": ["admin"]},
                   "p_bob": {"organization": ["observer"]}, "p_ana": None},
         "keys": {"k_ana_passkey": {"person": "p_ana",
                                    "revoked_by": found["ana_revoked"]["id"]}},
         "projects": {
             "tm_payments": {"event": found["payments"]["id"], "name": "Payments",
                             "repos": [API], "log": "payments-log", "state": "archived",
                             "archived_by": found["archived"]["id"]},
             "tm_kyc": {"event": found["kyc"]["id"], "name": "KYC", "repos": [KYC],
                        "log": "kyc-log", "state": "active"},
             "tm_cards": {"event": found["cards"]["id"], "repos": [API], "state": "active"}},
         "replicas": {},
         "signals": {},
         "conflicts": [],
         "invalid_by_authority": sorted_entries([
             {"event": found["kyc_twice"]["id"], "reason": "project_exists"},
             {"event": found["repo_taken"]["id"], "reason": "repo_exists"},
             {"event": found["by_observer"]["id"], "reason": "role_missing"},
             {"event": found["added_twice"]["id"], "reason": "repo_exists"},
             {"event": found["unknown_project"]["id"], "reason": "reference_unknown"},
             {"event": found["removed_twice"]["id"], "reason": "invalid_transition"},
             {"event": found["last_removed"]["id"], "reason": "invalid_transition"},
             {"event": found["after_archive"]["id"], "reason": "invalid_transition"},
             {"event": found["archived_twice"]["id"], "reason": "invalid_transition"},
             {"event": found["team_scope"]["id"], "reason": "reference_unknown"},
             {"event": found["signal"]["id"], "reason": "wrong_log"},
             {"event": found["replica_here"]["id"], "reason": "wrong_log"}])},
    )
    return found


def project_log(org: dict[str, dict], project: str, name: str) -> LogBuilder:
    """A project log registered by its `project.created`, with p_ana and the
    organization's observer p_bob replicated into it and p_ana a dev there."""
    log = LogBuilder(team=project)
    log.create_team("p_luis", name, organization=ORG, project_event=org[project[3:]]["id"])
    luis = log.person("p_luis")
    log.emit("person.added", luis, {"person": "p_ana", "name": "Ana",
                                    "replicates": replica(org["ana_added"])})
    log.register_presence_key("p_luis", "p_ana", replicates=replica(org["ana_key"]))
    log.grant("p_luis", "p_ana", "dev")
    log.emit("person.added", luis, {"person": "p_bob", "name": "Bob",
                                    "replicates": replica(org["bob_added"])})
    log.register_presence_key("p_luis", "p_bob", replicates=replica(org["bob_key"]))
    log.grant("p_luis", "p_bob", "observer", replicates=replica(org["bob_observer"]))
    return log


def replicas_of(log: LogBuilder) -> dict:
    return {e["id"]: {"type": e["type"], **e["data"]["replicates"]}
            for e in log.events if "replicates" in e["data"]}


def project_replicas(org: dict[str, dict]) -> None:
    payments = project_log(org, "tm_payments", "Payments")
    team = payments.events[0]["id"]
    work = payments.emit("signal.raised", payments.person("p_ana"), {
        "severity": 1, "reason": "Signed with the organization's passkey",
        "anchors": []})["id"]
    missing = payments.grant("p_luis", "p_ana", "decider", replicates={
        "organization": ORG, "event": "sha256:" + "5" * 64})["id"]
    linked_again = payments.emit("team.organization_set", payments.person("p_luis"), {
        "organization": ORG, "project_event": org["payments"]["id"]})["id"]
    org_scope = payments.grant("p_luis", "p_ana", "admin", scope="organization")["id"]
    scenario(
        "project_replicas",
        "A project log registered by its project.created names its organization from "
        "team.created. People, presence keys and organization roles are replicated into it "
        "by events naming the organization-log event they copy (`replicas`): the replicated "
        "passkey signs here, and a replica whose original is missing is valid (the node "
        "flags it). A project's roles are its own; scope organization has no place here, "
        "and a log linked to an organization is not linked again.",
        payments,
        [],
        {"team": {"event": team, "organization": ORG,
                  "project_event": org["payments"]["id"], "repos": []},
         "persons": {"p_ana": {"name": "Ana"}, "p_bob": {"name": "Bob"}},
         "keys": {"k_ana_passkey": {"person": "p_ana", "key_class": "presence"}},
         "roles": {"p_ana": {"team": ["decider", "dev"]}, "p_bob": {"team": ["observer"]}},
         "signals": {work: {"state": "raised"}},
         "replicas": replicas_of(payments),
         "projects": {},
         "conflicts": [],
         "invalid_by_authority": sorted_entries([
             {"event": linked_again, "reason": "organization_exists"},
             {"event": org_scope, "reason": "reference_unknown"}])},
    )
    assert replicas_of(payments)[missing]["event"] == "sha256:" + "5" * 64

    kyc = project_log(org, "tm_kyc", "KYC")
    before = kyc.emit("signal.raised", kyc.person("p_ana"), {
        "severity": 1, "reason": "Before the revocation", "anchors": []})["id"]
    revoked = kyc.emit("key.revoked", kyc.person("p_luis"), {
        "key": "k_ana_passkey", "replicates": replica(org["ana_revoked"])})["id"]
    after = kyc.emit("signal.raised", kyc.person("p_ana"), {
        "severity": 1, "reason": "After the revocation", "anchors": []})["id"]
    scenario(
        "project_revocation_replicated",
        "The same person and passkey replicated into a second project of the organization; "
        "the organization's revocation of the passkey, replicated, refuses it there from "
        "then on, and keeps what it signed before.",
        kyc,
        [{"until": before, "expect": {"keys": {"k_ana_passkey": {"revoked_by": None}}}}],
        {"team": {"organization": ORG, "project_event": org["kyc"]["id"]},
         "keys": {"k_ana_passkey": {"person": "p_ana", "revoked_by": revoked}},
         "signals": {before: {"state": "raised"}, after: None},
         "replicas": replicas_of(kyc),
         "conflicts": [],
         "invalid_by_authority": [{"event": after, "reason": "key_revoked"}]},
    )


def team_organization_set() -> None:
    log = base_team()
    log.onboard("p_luis", "p_ana", ["dev"])
    init = initiative(log, [API])
    work = task(log, init, "Retry failed payments")
    team = log.events[0]["id"]
    project_event = "sha256:" + "6" * 64
    luis = log.person("p_luis")
    by_dev = log.emit("team.organization_set", log.person("p_ana"), {
        "organization": ORG, "project_event": project_event})["id"]
    linked = log.emit("team.organization_set", luis, {
        "organization": ORG, "project_event": project_event})["id"]
    again = log.emit("team.organization_set", luis, {
        "organization": "org_other", "project_event": project_event})["id"]
    api = log.emit("repo.linked", luis, {"repo": API})["id"]
    api_again = log.emit("repo.linked", luis, {"repo": API})["id"]
    web_unknown = log.emit("repo.unlinked", luis, {"repo": WEB})["id"]
    log.emit("repo.linked", luis, {"repo": WEB})
    log.emit("repo.unlinked", luis, {"repo": WEB})
    by_dev_repo = log.emit("repo.linked", log.person("p_ana"), {"repo": WEB})["id"]
    project_here = log.emit("project.created", luis, {
        "project": "tm_test", "name": "Test", "repos": [API], "log": "test-log"})["id"]
    scenario(
        "team_organization_set",
        "An existing team log is linked to an organization by team.organization_set (admin), "
        "once: its state is unchanged but for `team.organization` and "
        "`team.project_event`. repo.linked and repo.unlinked (admin) keep the project's "
        "repos in the log. Project events have no place in a team log.",
        log,
        [{"until": work, "expect": {"team": {"event": team, "organization": None,
                                             "project_event": None, "repos": []},
                                    "tasks": {work: {"state": "open"}}}}],
        {"team": {"event": team, "organization": ORG, "project_event": project_event,
                  "repos": [API]},
         "tasks": {work: {"state": "open"}},
         "projects": {},
         "conflicts": [],
         "invalid_by_authority": sorted_entries([
             {"event": by_dev, "reason": "role_missing"},
             {"event": again, "reason": "organization_exists"},
             {"event": api_again, "reason": "repo_exists"},
             {"event": web_unknown, "reason": "invalid_transition"},
             {"event": by_dev_repo, "reason": "role_missing"},
             {"event": project_here, "reason": "wrong_log"}])},
    )
    assert api in log.by_id and linked in log.by_id


if __name__ == "__main__":
    webauthn()
    webauthn_batch()
    multi_repo_task_closure()
    superseded_decision()
    supersession_chain()
    rejection_conflict_superseded()
    concurrent_queues()
    queue_basis()
    queue_confirmations()
    proposal_dismissals()
    proposal_lists()
    concurrent_role_revocation()
    key_revoked_before_use()
    suppression_keeps_state()
    team_authority()
    key_ownership()
    node_key_registration()
    team_origins()
    team_rp_ids()
    related_origin_recorded()
    strict_gate_evaluators()
    pr_closed_without_merge()
    squash_commit_two_tasks()
    ci_evidence_under_pr_tasks()
    session_summary_suppression()
    decision_rule_versions()
    gate_rule_versions()
    rules_on_alternatives()
    retired_rule()
    gate_follows_supersession()
    replaced_gate()
    requires_evidence_rule()
    threshold_rule()
    evidence_per_pr_and_workflow()
    evidence_merge_commit_and_cancelled_runs()
    threshold_new_counts()
    dispute_resolved_by_trusted_evaluation()
    dispute_inputs()
    batch_signature()
    invitation_batch()
    task_implements()
    decision_returns()
    tracker_task_updates()
    task_briefs()
    project_replicas(organization_log())
    team_organization_set()
    print("phase 1 vectors written to", OUT)
