import json

import pytest

from test_phase2_translate_saved import files
from phase2_admit import Blocked
from phase2_admit_saved import process
from phase2_emit_saved import emit_saved


@pytest.fixture
def spool(tmp_path):
    bundle, events = tmp_path / "bundles", tmp_path / "events"
    for path in (bundle, events):
        path.mkdir(mode=0o700)
    return bundle, events


def test_emits_one_scoped_event_without_question_content_and_replays(spool, tmp_path):
    bundle, events = spool
    result = emit_saved(*files(), *spool, ["Q1"])
    assert emit_saved(*files(), *spool, ["Q1"]) == result
    assert len(list(events.glob("*.json"))) == 1
    assert json.loads(next(events.glob("*.json")).read_bytes())["question_ids"] == ["Q1"]
    assert all(b'"learner"' not in f.read_bytes() for f in bundle.glob("*/*.json"))
    queue = tmp_path / "jobs.sqlite"
    assert process(events, bundle, queue)["created"] == 4
    assert process(events, bundle, queue)["created"] == 0


@pytest.mark.parametrize("selection", [[], ["Q2"], ["Q1", "Q1"], ["../Q1"]])
def test_emits_nothing_on_invalid_selection(spool, selection):
    with pytest.raises(Blocked):
        emit_saved(*files(), *spool, selection)
    assert all(not list(d.iterdir()) for d in spool)


def test_emits_nothing_on_failed_package(spool):
    with pytest.raises(Blocked, match="saved_package_not_verified"):
        emit_saved(*files(package="failed"), *spool, ["Q1"])
    assert all(not list(d.iterdir()) for d in spool)


def test_does_not_overwrite_corrupt_existing_bundle(spool):
    emit_saved(*files(), *spool, ["Q1"])
    bundle, events = spool
    list(events.glob("*.json"))[0].unlink()
    changed = next(bundle.glob("*/inventory.json"))
    changed.write_bytes(b"invalid")
    with pytest.raises(Blocked):
        emit_saved(*files(), *spool, ["Q1"])
    assert changed.read_bytes() == b"invalid"
    assert not list(events.glob("*.json"))


def test_rejects_publicly_readable_spool(spool):
    spool[1].chmod(0o755)
    with pytest.raises(Blocked, match="directory_not_private"):
        emit_saved(*files(), *spool, ["Q1"])
    assert not list(spool[0].iterdir())
