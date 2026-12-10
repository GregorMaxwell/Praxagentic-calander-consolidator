import os

import yaml

from calsync.config import load_config
from calsync.envfile import load_env_file
from calsync.setup_wizard import Wizard, check_link


def scripted(answers):
    it = iter(answers)

    def inp(prompt):
        try:
            return next(it)
        except StopIteration:  # pragma: no cover - test bug
            raise AssertionError(f"wizard asked more than expected: {prompt!r}")
    return inp


def ok_tester(link):
    return True, "5 events in the sync window"


def test_check_link_catches_common_mistakes():
    assert check_link("paste-the-real-ics-link-here")[1]
    assert check_link("https://x/paste-here")[1]
    assert check_link("outlook.com/calendar")[1]
    link, problem, note = check_link(" webcal://cal.example.org/a.ics ")
    assert link == "https://cal.example.org/a.ics" and not problem
    link, problem, note = check_link(
        "https://outlook.office365.com/owa/calendar/abc@x.com/def/calendar.html")
    assert link.endswith("/calendar.ics") and note and not problem
    assert check_link("https://calendar.google.com/calendar/embed?src=x")[1]


def test_fresh_setup_writes_config_and_private_links(tmp_path):
    cfg = tmp_path / "calsync.yaml"
    answers = [
        "Europe/London",          # time zone
        "4", "",                  # target: file, default path
        "",                       # menu default: add
        "Work",
        "paste-the-real-ics-link-here",  # rejected as placeholder
        "y",                      # try again
        "https://outlook.office365.com/owa/calendar/a/b/calendar.html",
        "",                       # privacy: full
        "y", "Oxford Uni", "webcal://ox.example.org/c.ics", "b",   # add another
        "n",                      # no more
        "d",                      # done
        "n",                      # skip preview
    ]
    out = []
    Wizard(cfg, inp=scripted(answers), out=out.append, tester=ok_tester).run()

    data = yaml.safe_load(cfg.read_text())
    assert data["timezone"] == "Europe/London"
    assert data["target"]["type"] == "ics_file"
    names = [(s["name"], s["prefix"], s["privacy"], s["url"]) for s in data["sources"]]
    assert names == [
        ("work", "[Work] ", "full", "${CAL_WORK_URL}"),
        ("oxford-uni", "[Oxford Uni] ", "busy", "${CAL_OXFORD_UNI_URL}"),
    ]
    env = load_env_file(tmp_path / "calsync.env")
    assert env["CAL_WORK_URL"].endswith("/calendar.ics")       # html link fixed
    assert env["CAL_OXFORD_UNI_URL"] == "https://ox.example.org/c.ics"
    assert "https://" not in cfg.read_text()                     # no links in the config
    assert any("placeholder" in line for line in out)


def test_rerun_changes_removes_and_syncs(tmp_path, monkeypatch):
    cfg = tmp_path / "calsync.yaml"
    first = ["Europe/London", "4", "", "", "Work", "https://a.example.org/w.ics", "",
             "", "Home", "https://a.example.org/h.ics", "", "n", "d", "n"]
    Wizard(cfg, inp=scripted(first), out=lambda *_: None, tester=ok_tester).run()

    calls, scheduled = [], []
    second = [
        "",                        # keep target
        "c", "1", "Day Job", "", "t",   # rename Work -> Day Job, keep link, title only
        "r", "2", "y",             # remove Home
        "d",
        "", "", "",                # preview yes, sync yes, schedule yes
    ]
    Wizard(cfg, inp=scripted(second), out=lambda *_: None, tester=ok_tester,
           runner=lambda args: calls.append(args) or 0,
           scheduler=lambda path, minutes, out: scheduled.append(minutes)).run()

    data = yaml.safe_load(cfg.read_text())
    # the internal name stays "work" so existing copies are updated, not re-created
    assert [(s["name"], s["prefix"], s["privacy"]) for s in data["sources"]] == [
        ("work", "[Day Job] ", "title")]
    env = load_env_file(tmp_path / "calsync.env")
    assert list(k for k in env if k.startswith("CAL_")) == ["CAL_WORK_URL"]
    assert env["CAL_WORK_URL"] == "https://a.example.org/w.ics"
    assert calls[0][-1] == "--dry-run" and calls[1][:1] == ["sync"] and scheduled == [30]


def test_env_file_is_loaded_and_beats_stale_environment(tmp_path, monkeypatch):
    fixture = os.path.join(os.path.dirname(__file__), "fixtures", "work.ics")
    (tmp_path / "calsync.yaml").write_text(
        "sources:\n  - {name: w, type: ics, path: '${CAL_W_PATH}'}\ntarget: {type: ics_file}\n")
    (tmp_path / "calsync.env").write_text(f"# comment\nCAL_W_PATH={fixture}\n")
    monkeypatch.setenv("CAL_W_PATH", "paste-the-real-link-here")
    cfg = load_config(tmp_path / "calsync.yaml")
    assert cfg.sources[0].raw["path"] == fixture


def test_imports_existing_hand_written_config(tmp_path, monkeypatch):
    monkeypatch.setenv("OLD_WORK_URL", "https://old.example.org/w.ics")
    cfg = tmp_path / "calsync.yaml"
    cfg.write_text(
        "timezone: Europe/London\n"
        "sources:\n"
        "  - {name: work, type: ics, url: '${OLD_WORK_URL}', prefix: '[Work] ', skip_all_day: true}\n"
        "target: {type: ics_file}\n")
    w = Wizard(cfg, inp=scripted([]), out=lambda *_: None, tester=ok_tester)
    assert w.sources[0]["label"] == "Work" and w.sources[0]["link"] == "https://old.example.org/w.ics"
    w.save()
    data = yaml.safe_load(cfg.read_text())
    assert data["sources"][0]["url"] == "${CAL_WORK_URL}" and data["sources"][0]["skip_all_day"] is True
    assert load_env_file(tmp_path / "calsync.env")["CAL_WORK_URL"] == "https://old.example.org/w.ics"


def test_microsoft_target_step_signs_in_and_picks_calendar(tmp_path):
    class FakeOutlook:
        account = "me@example.com"

        def calendar_names(self):
            return ["Calendar", "Birthdays", "Team"]

    seen = []
    answers = ["Europe/London", "1", "abc-client-id", "",   # Outlook, client id, tenant common
               "3",                                          # pick "Team"
               "", "Work", "https://a.example.org/w.ics", "", "n", "d", "n"]
    out = []
    Wizard(tmp_path / "calsync.yaml", inp=scripted(answers), out=out.append, tester=ok_tester,
           target_factory=lambda t: seen.append(t) or FakeOutlook()).run()
    data = yaml.safe_load((tmp_path / "calsync.yaml").read_text())
    assert data["target"] == {"type": "microsoft", "reminders": "none", "client_id": "abc-client-id",
                              "auth": "device_code", "tenant_id": "common", "calendar_name": "Team"}
    assert seen[0]["client_id"] == "abc-client-id"
    assert any("Signed in as me@example.com" in line for line in out)


def test_windows_launcher_is_valid_python():
    from calsync.schedule import LAUNCHER

    code = LAUNCHER.format(folder=r"C:\Users\Me\cal sync", config="calsync.yaml")
    compile(code, "run-calsync.pyw", "exec")
    assert "--non-interactive" in code and "calsync.log" in code
