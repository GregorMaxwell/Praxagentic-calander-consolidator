from datetime import date, datetime, timezone
from pathlib import Path

import icalendar
import pytest

from calsync.config import parse_config
from calsync.engine import SafetyAbort, run_sync
from calsync.model import ManagedRef
from calsync.targets.ics_file import IcsFileTarget

FIX = Path(__file__).parent / "fixtures"
NOW = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)


def make_cfg(tmp_path, **over):
    data = {
        "timezone": "Europe/London",
        "window": {"past_days": 7, "future_days": 30},
        "dedupe": True,
        "sources": [
            {"name": "work", "type": "ics", "path": str(FIX / "work.ics"), "prefix": "[Work] "},
            {"name": "personal", "type": "ics", "path": str(FIX / "personal.ics"),
             "prefix": "[Personal] ", "privacy": "busy"},
        ],
        "target": {"type": "ics_file", "path": str(tmp_path / "out.ics")},
    }
    data.update(over)
    return parse_config(data, tmp_path / "calsync.yaml")


class MemoryTarget:
    """In-memory target to test the engine without any calendar service."""

    def __init__(self):
        self.events = {}
        self.calls = []

    def list_managed(self, start, end):
        return [ManagedRef(e.sync_id, e.source, e.content_hash(), handle=k) for k, e in self.events.items()]

    def create(self, ev):
        self.events[ev.sync_id] = ev
        self.calls.append("create")

    def update(self, ref, ev):
        self.events[ref.handle] = ev
        self.calls.append("update")

    def delete(self, ref):
        self.events.pop(ref.handle)
        self.calls.append("delete")

    def close(self):
        pass


def summaries(target):
    return sorted(e.summary for e in target.events.values())


def test_first_sync_creates_expected_events(tmp_path):
    t = MemoryTarget()
    r = run_sync(make_cfg(tmp_path), t, now=NOW)
    names = summaries(t)
    # recurring stand-up expanded, with the moved instance
    assert names.count("[Work] Team stand-up") >= 4
    assert "[Work] Team stand-up (moved)" in names
    # cancelled events and calsync's own copies are skipped
    assert not any("Cancelled" in n for n in names)
    assert not any("must not loop" in n for n in names)
    # privacy: personal events are masked
    assert "[Personal] Busy" in names
    assert not any("Dentist" in n for n in names)
    # dedupe: lunch appears in both, kept once from the first source
    assert names.count("[Work] Lunch with Sam") == 1
    assert r["duplicates_merged"] == 1
    assert r["errors"] == []


def test_second_run_is_idempotent(tmp_path):
    cfg, t = make_cfg(tmp_path), MemoryTarget()
    run_sync(cfg, t, now=NOW)
    t.calls.clear()
    r = run_sync(cfg, t, now=NOW)
    assert t.calls == []
    assert r["create"] == r["update"] == r["delete"] == 0


def test_changes_in_source_update_target(tmp_path):
    t = MemoryTarget()
    run_sync(make_cfg(tmp_path), t, now=NOW)
    cfg2 = make_cfg(tmp_path)
    cfg2.sources[0].prefix = "W: "
    r = run_sync(cfg2, t, now=NOW)
    assert r["update"] > 0 and r["create"] == 0
    assert any(n.startswith("W: ") for n in summaries(t))


def test_failed_source_keeps_its_events(tmp_path):
    t = MemoryTarget()
    run_sync(make_cfg(tmp_path), t, now=NOW)
    before = len(t.events)
    broken = make_cfg(tmp_path)
    broken.sources[1].raw["path"] = str(tmp_path / "missing.ics")
    r = run_sync(broken, t, now=NOW)
    assert r["delete"] == 0
    assert r["kept_because_source_failed"] >= 1
    assert len(t.events) == before


def test_removed_source_is_pruned(tmp_path):
    t = MemoryTarget()
    run_sync(make_cfg(tmp_path), t, now=NOW)
    cfg = make_cfg(tmp_path)
    cfg.sources = cfg.sources[:1]
    run_sync(cfg, t, now=NOW)
    assert not any(n.startswith("[Personal]") for n in summaries(t))


def test_safety_limit_blocks_mass_delete(tmp_path):
    t = MemoryTarget()
    run_sync(make_cfg(tmp_path), t, now=NOW)
    cfg = make_cfg(tmp_path, safety={"max_deletes": 1})
    cfg.sources = cfg.sources[:1]
    with pytest.raises(SafetyAbort):
        run_sync(cfg, t, now=NOW)
    run_sync(cfg, t, now=NOW, force=True)


def test_dry_run_changes_nothing(tmp_path):
    t = MemoryTarget()
    r = run_sync(make_cfg(tmp_path), t, now=NOW, dry_run=True)
    assert r["create"] > 0 and t.events == {}


def test_floating_time_uses_configured_zone(tmp_path):
    t = MemoryTarget()
    cfg = make_cfg(tmp_path)
    cfg.sources[1].privacy = "full"
    run_sync(cfg, t, now=NOW)
    choir = next(e for e in t.events.values() if "Choir" in e.summary)
    assert choir.start == datetime(2026, 12, 16, 19, 0, tzinfo=timezone.utc)  # London = UTC in Dec


def test_all_day_events_and_filters(tmp_path):
    t = MemoryTarget()
    run_sync(make_cfg(tmp_path), t, now=NOW)
    closed = next(e for e in t.events.values() if "Office closed" in e.summary)
    assert closed.all_day and closed.start == date(2026, 12, 24) and not closed.busy

    cfg = make_cfg(tmp_path)
    cfg.sources[0].skip_all_day = True
    cfg.sources[0].exclude_keywords = ["lunch"]
    t2 = MemoryTarget()
    run_sync(cfg, t2, now=NOW)
    assert not any("Office closed" in n for n in summaries(t2))
    # lunch now comes from the personal source instead (masked)
    assert not any("Lunch" in n for n in summaries(t2))


def test_ics_file_target_round_trip(tmp_path):
    cfg = make_cfg(tmp_path)
    r1 = run_sync(cfg, IcsFileTarget(cfg), now=NOW)
    out = tmp_path / "out.ics"
    cal = icalendar.Calendar.from_ical(out.read_text())
    uids = [str(c["UID"]) for c in cal.walk("VEVENT")]
    assert len(uids) == r1["create"] and all(u.endswith("@calsync") for u in uids)
    r2 = run_sync(cfg, IcsFileTarget(cfg), now=NOW)
    assert r2["create"] == r2["update"] == r2["delete"] == 0


def test_output_file_can_be_fed_back_without_loops(tmp_path):
    cfg = make_cfg(tmp_path)
    run_sync(cfg, IcsFileTarget(cfg), now=NOW)
    data = {
        "sources": [{"name": "loop", "type": "ics", "path": str(tmp_path / "out.ics")}],
        "target": {"type": "ics_file", "path": str(tmp_path / "out2.ics")},
    }
    t = MemoryTarget()
    run_sync(parse_config(data, tmp_path / "x.yaml"), t, now=NOW)
    assert t.events == {}


def test_env_vars_expand_and_missing_ones_error(tmp_path, monkeypatch):
    from calsync.config import ConfigError

    monkeypatch.setenv("MY_ICS", str(FIX / "work.ics"))
    data = {"sources": [{"name": "w", "type": "ics", "path": "${MY_ICS}"}],
            "target": {"type": "ics_file"}}
    assert parse_config(data).sources[0].raw["path"] == str(FIX / "work.ics")
    data["sources"][0]["path"] = "${NOT_SET_ANYWHERE}"
    with pytest.raises(ConfigError):
        parse_config(data)


def test_copies_with_foreign_uids_are_not_mirrored_again(tmp_path):
    """Outlook/Google give copies new UIDs; the calsync note must stop loops."""
    ics = (FIX / "personal.ics").read_text().replace(
        "DESCRIPTION:Private details",
        "DESCRIPTION:Mirrored from 'work' by calsync.",
    )
    src = tmp_path / "target-feed.ics"
    src.write_text(ics)
    data = {"sources": [{"name": "loop", "type": "ics", "path": str(src)}],
            "target": {"type": "ics_file", "path": str(tmp_path / "o.ics")}}
    t = MemoryTarget()
    run_sync(parse_config(data, tmp_path / "x.yaml"), t, now=NOW)
    assert not any("Dentist" in n for n in summaries(t))


def test_purge_removes_only_calsync_events(tmp_path):
    from calsync.engine import purge

    t = MemoryTarget()
    cfg = make_cfg(tmp_path)
    run_sync(cfg, t, now=NOW)
    assert purge(cfg, t, yes=False, now=NOW)["deleted"] == 0 and t.events
    out = purge(cfg, t, yes=True, now=NOW)
    assert out["found"] == out["deleted"] > 0 and t.events == {}


def test_titles_with_a_configured_prefix_are_not_copied_again(tmp_path):
    feed = tmp_path / "feed.ics"
    feed.write_text((FIX / "personal.ics").read_text().replace("SUMMARY:Dentist", "SUMMARY:[Work] Dentist"))
    cfg = make_cfg(tmp_path)
    cfg.sources[1].raw["path"] = str(feed)
    cfg.sources[1].privacy = "full"
    t = MemoryTarget()
    run_sync(cfg, t, now=NOW)
    assert not any("Dentist" in n for n in summaries(t))


def test_call_links_and_html_details_are_kept(tmp_path):
    feed = tmp_path / "live.ics"
    feed.write_text(
        "BEGIN:VCALENDAR\nVERSION:2.0\nPRODID:x\n"
        "BEGIN:VEVENT\nUID:t1@live\nDTSTART:20261211T100000Z\nDTEND:20261211T110000Z\n"
        "SUMMARY:Teams call\nX-MICROSOFT-SKYPETEAMSMEETINGURL:https://teams.live.com/meet/9999\n"
        "X-ALT-DESC;FMTTYPE=text/html:<p>Agenda: <b>budget</b></p><p>Bring numbers</p>\n"
        "END:VEVENT\n"
        "BEGIN:VEVENT\nUID:t2@live\nDTSTART:20261212T100000Z\nDTEND:20261212T110000Z\n"
        "SUMMARY:Zoom chat\nDESCRIPTION:Dial in here https://us02web.zoom.us/j/123?pwd=abc. Thanks\n"
        "END:VEVENT\nEND:VCALENDAR\n"
    )
    data = {"sources": [{"name": "personal", "type": "ics", "path": str(feed), "add_source_note": False}],
            "target": {"type": "ics_file"}}
    t = MemoryTarget()
    run_sync(parse_config(data, tmp_path / "x.yaml"), t, now=NOW)
    by = {e.summary: e for e in t.events.values()}
    teams = by["Teams call"].description
    assert teams.startswith("Join: https://teams.live.com/meet/9999") and "Agenda: budget" in teams
    assert "Bring numbers" in teams
    assert "https://us02web.zoom.us/j/123?pwd=abc" in by["Zoom chat"].description
    assert not by["Zoom chat"].description.startswith("Join:")  # link already in the text
