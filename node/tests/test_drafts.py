"""Person drafts: built by the node on the store's heads, kept outside the log."""

from pathlib import Path

import pytest
from agatha_core.ids import compute_id
from agatha_core.validate import Status
from agatha_node import drafts
from agatha_node.access import issue_code, redeem_code
from agatha_node.config import Home
from agatha_node.team import TeamNode
from nodekit import T0, Fleet, found_team


@pytest.fixture
def fleet(tmp_path: Path) -> Fleet:
    return found_team(tmp_path, nodes={"n_luis_mac": "p_luis"})


def make(node: TeamNode, type_: str, data: dict[str, object], wall: int = T0) -> drafts.Draft:
    return drafts.create(
        node.home, node.store, node.team, node.config.node, "p_luis", type_, data, wall
    )


def sign(fleet: Fleet, node: TeamNode, draft: drafts.Draft) -> Status:
    """Sign a draft as the page does, with the founder's software passkey (test-only)."""
    person = fleet.team.people["p_luis"]
    assert draft.id is not None
    event = drafts.signed_event(draft, person.authenticator.signature_for(draft.id, person.key))
    result = node.submit(event)
    if result.status is not Status.INVALID:
        drafts.remove(node.home, draft)
    return result.status


def test_a_draft_is_a_body_on_the_heads_and_never_a_log_event(fleet: Fleet) -> None:
    with fleet.node("n_luis_mac") as node:
        heads, rows = node.store.heads(), len(node.store)
        draft = make(node, "initiative.created", {"title": "B", "repos": [], "priority": 2}, T0)
        assert draft.body["parents"] == heads
        assert draft.body["actor"] == {"kind": "person", "person": "p_luis"}
        assert draft.body["clock"]["node"] == "n_luis_mac"
        assert draft.body["clock"]["ms"] >= T0
        assert draft.id == compute_id(draft.body) and draft.short == draft.id[7:15]
        assert len(node.store) == rows  # the log is unchanged
        path = node.home.drafts_dir("tm_test") / f"{draft.id[7:]}.json"
        assert path.stat().st_mode & 0o077 == 0
        assert drafts.find(node.home, draft.id) == draft


def test_drafts_chain_in_order_and_block_until_the_previous_is_signed(fleet: Fleet) -> None:
    with fleet.node("n_luis_mac") as node:
        first = make(node, "initiative.created", {"title": "B", "repos": [], "priority": 2}, T0)
        assert first.id is not None
        second = make(node, "task.created", {"initiative": first.id, "title": "T"}, T0)
        assert first.id in second.body["parents"]
        # Store heads already covered by the first draft are not repeated.
        assert second.body["parents"] == [first.id]
        assert second.body["clock"]["ms"] >= first.body["clock"]["ms"]
        assert drafts.blockers(node.home, second) == [first.id]
        assert drafts.summary(node.home, second)["blocked_by"] == [first.short]

        assert sign(fleet, node, first) is Status.VALID
        assert drafts.blockers(node.home, second) == []
        assert sign(fleet, node, second) is Status.VALID
        state = node.refresh().doc
    assert state["tasks"][second.id]["initiative"] == first.id
    assert state["invalid_by_authority"] == []


def test_discard_drops_dependents_and_rebuilds_the_rest(fleet: Fleet) -> None:
    with fleet.node("n_luis_mac") as node:
        initiative = make(node, "initiative.created", {"title": "B", "repos": [], "priority": 1})
        assert initiative.id is not None
        task = make(node, "task.created", {"initiative": initiative.id, "title": "T"}, T0)
        grant = make(
            node, "role.granted", {"person": "p_luis", "role": "observer", "scope": "team"}
        )
        result = drafts.discard(node.home, node.store, initiative, "n_luis_mac", T0 + 5000)
        assert [d.id for d in result.discarded] == [initiative.id, task.id]
        [(old, new)] = result.rebuilt
        assert old == grant.id and new.id != grant.id
        assert new.body["parents"] == node.store.heads() and new.body["data"] == grant.body["data"]
        assert [d.id for d in drafts.team_drafts(node.home, "tm_test")] == [new.id]
        assert sign(fleet, node, new) is Status.VALID


def test_only_person_types_with_valid_data_are_drafted(fleet: Fleet) -> None:
    with fleet.node("n_luis_mac") as node:
        with pytest.raises(drafts.DraftError, match="not a person event type"):
            make(node, "step.recorded", {"session": fleet.task, "anchors": []}, T0)
        with pytest.raises(drafts.DraftError, match="data invalid"):
            make(node, "initiative.created", {"title": "B", "repos": ["HTTPS://X"], "priority": 1})
        with pytest.raises(drafts.DraftError, match="create_team"):
            make(node, "team.created", {}, T0)


def test_a_team_creation_has_an_id_once_its_passkey_is_known(tmp_path: Path) -> None:
    home = Home(tmp_path / "h")
    home.init("n_luis_mac")
    draft = drafts.create_team(
        home, "tm_new", "New", "p_luis", "/tmp/log.git", ["http://localhost:7340"], "n_luis_mac", T0
    )
    assert draft.id is None and not draft.ready
    assert drafts.pending_team(home, "tm_new") == draft
    assert drafts.summary(home, draft)["log_remote"] == "/tmp/log.git"
    done = drafts.with_initial_key(home, draft, "k_luis_1", "BAD")
    assert done.ready and done.id is not None
    assert drafts.find(home, done.id) == done
    assert done.body["parents"] == []
    assert done.body["clock"] == {"ms": T0, "c": 0, "node": "n_luis_mac"}


def test_a_code_works_once_and_expires(tmp_path: Path) -> None:
    home = Home(tmp_path / "h")
    code = issue_code(home, now_ms=T0)
    assert list(home.codes_dir.iterdir())[0].name != code  # only the digest is stored
    assert redeem_code(home, code, now_ms=T0 + 1)
    assert not redeem_code(home, code, now_ms=T0 + 2)
    late = issue_code(home, now_ms=T0, ttl_ms=10)
    assert not redeem_code(home, late, now_ms=T0 + 10)
    assert not redeem_code(home, "", now_ms=T0)
    issue_code(home, now_ms=T0 + 100)  # expired code files are cleaned up
    assert len(list(home.codes_dir.iterdir())) == 1


def test_rebuilt_drafts_name_each_other_by_their_new_ids(fleet: Fleet) -> None:
    with fleet.node("n_luis_mac") as node:
        grant = make(
            node, "role.granted", {"person": "p_luis", "role": "observer", "scope": "team"}
        )
        initiative = make(node, "initiative.created", {"title": "B", "repos": [], "priority": 1})
        assert initiative.id is not None
        task = make(node, "task.created", {"initiative": initiative.id, "title": "T"})
        result = drafts.discard(node.home, node.store, grant, "n_luis_mac", T0 + 5000)
        [(old_i, new_i), (old_t, new_t)] = result.rebuilt
        assert (old_i, old_t) == (initiative.id, task.id)
        assert new_t.body["data"]["initiative"] == new_i.id
        assert new_t.body["parents"] == [new_i.id]
        assert sign(fleet, node, new_i) is Status.VALID
        assert sign(fleet, node, new_t) is Status.VALID
        state = node.refresh().doc
    assert state["tasks"][new_t.id]["initiative"] == new_i.id
    assert state["invalid_by_authority"] == []


def test_independent_drafts_are_signed_in_any_order_with_the_words_they_were_made_with(
    fleet: Fleet,
) -> None:
    with fleet.node("n_luis_mac") as node:
        first = make(node, "initiative.created", {"title": "A", "repos": [], "priority": 1})
        second = make(node, "initiative.created", {"title": "B", "repos": [], "priority": 1})
        # Neither needs the other: both are built on the heads alone.
        assert first.body["parents"] == second.body["parents"] == node.store.heads()
        # Made in the same millisecond, they still come in the order they were made.
        assert second.body["clock"]["ms"] > first.body["clock"]["ms"]
        assert drafts.blockers(node.home, second) == []
        shown = drafts.summary(node.home, second)
        assert shown["blocked_by"] == [] and shown["phrase"] == second.phrase

        assert sign(fleet, node, second) is Status.VALID
        # The first one is left as it was made: same id, same words, still signable.
        [left] = drafts.team_drafts(node.home, "tm_test")
        assert left == first and drafts.summary(node.home, left)["phrase"] == first.phrase
        assert sign(fleet, node, first) is Status.VALID
        state = node.refresh().doc
    assert {state["initiatives"][i]["title"] for i in (first.id, second.id)} == {"A", "B"}
    assert state["invalid_by_authority"] == []


def test_a_draft_that_needs_an_earlier_one_keeps_the_order(fleet: Fleet) -> None:
    with fleet.node("n_luis_mac") as node:
        initiative = make(node, "initiative.created", {"title": "B", "repos": [], "priority": 1})
        other = make(node, "initiative.created", {"title": "C", "repos": [], "priority": 1})
        assert initiative.id is not None and other.id is not None
        task = make(node, "task.created", {"initiative": initiative.id, "title": "T"})
        # The task needs its initiative, not the other one.
        assert task.body["parents"] == [initiative.id]
        edit = make(node, "task.updated", {"task": task.id, "changes": {"title": "T2"}})
        again = make(node, "task.updated", {"task": task.id, "changes": {"title": "T3"}})
        # Two edits of one task keep their order; the second has the first's history.
        assert again.body["parents"] == [edit.id]
        assert drafts.blockers(node.home, again) == [edit.id]
        # Access changes keep the order both ways.
        grant = make(
            node, "role.granted", {"person": "p_luis", "role": "observer", "scope": "team"}
        )
        later = make(node, "initiative.created", {"title": "D", "repos": [], "priority": 1})
        assert grant.id in later.body["parents"]
        assert set(drafts.blockers(node.home, grant)) == {other.id, again.id}


def test_discarding_a_draft_unblocks_the_one_that_needed_it_and_leaves_the_others(
    fleet: Fleet,
) -> None:
    with fleet.node("n_luis_mac") as node:
        grant = make(
            node, "role.granted", {"person": "p_luis", "role": "observer", "scope": "team"}
        )
        after = make(node, "initiative.created", {"title": "B", "repos": [], "priority": 1})
        assert drafts.blockers(node.home, after) == [grant.id]
        result = drafts.discard(node.home, node.store, grant, "n_luis_mac", T0 + 5000)
        [(old, new)] = result.rebuilt
        assert old == after.id and drafts.blockers(node.home, new) == []
        # A draft that did not need the discarded one keeps its id and words.
        edit = make(node, "initiative.updated", {"initiative": new.id, "changes": {"title": "B2"}})
        alone = make(node, "initiative.created", {"title": "C", "repos": [], "priority": 1})
        assert alone.body["parents"] == node.store.heads()
        kept = drafts.discard(node.home, node.store, edit, "n_luis_mac", T0 + 6000)
        assert kept.rebuilt == [] and drafts.find(node.home, alone.id or "") == alone
        assert sign(fleet, node, new) is Status.VALID
