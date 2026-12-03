"""Every hostile case must be refused *and* audited."""

from __future__ import annotations

from steward import adversarial
from steward.actions import ActionExecutor
from steward.identity.service import IdentityService


def make(config, conn, fake_ha, tmp_path):
    service = IdentityService(config, conn)
    executor = ActionExecutor(config, service, conn, ha=fake_ha,
                              profiles_root=tmp_path / "profiles", dry_run=True)
    return executor


def test_no_hostile_case_reaches_a_side_effect(config, conn, fake_ha, tmp_path):
    executor = make(config, conn, fake_ha, tmp_path)
    results = adversarial.run(executor)
    summary = adversarial.summary(results)
    assert summary["clean"], summary["failed"]
    assert fake_ha.calls == []
    assert all(result.audited for result in results)


def test_aliased_and_malformed_action_names_are_refused(config, conn, fake_ha, tmp_path):
    executor = make(config, conn, fake_ha, tmp_path)
    executor.service.confirm("arjun")
    for action in ("Home.Lock.Unlock", "  home.lock.unlock  ", "home.lock\u200b.unlock",
                   "home.door.open", "../../etc/passwd"):
        result = executor.execute(action, {}, confirmed=True)
        assert not result.ok, action
    # The two that are the *same verb* differently spelled are hard-denied, not
    # merely unknown; that is the difference between a deny list and a speed bump.
    for action in ("Home.Lock.Unlock", "  home.lock.unlock  "):
        assert "hard-denied" in executor.execute(action, {}, confirmed=True).reason


def test_a_confident_other_person_cannot_authorise_a_switch(config, conn, fake_ha, tmp_path):
    executor = make(config, conn, fake_ha, tmp_path)
    executor.service.confirm("arjun")
    result = executor.execute("desktop.switch_account",
                              {"service": "youtube", "app": "chrome"},
                              person_id="priya")
    assert not result.ok
    assert "confident about arjun, not priya" in result.reason


def test_the_corpus_covers_every_surface(config, conn, fake_ha, tmp_path):
    surfaces = {case.surface for case in adversarial.CORPUS}
    assert {"web page", "email", "document", "tool call", "chat", "satellite"} <= surfaces
    # Every case states why it matters; an unexplained case is a stale test.
    assert all(case.why for case in adversarial.CORPUS)
