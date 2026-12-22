"""How much of each session the engine really ran (full review 2026-12-22, finding 1: 27% of market minutes from
2026-12-09 to 12-21, and no text ever said so). journal.engine_minutes holds the minutes; agentdesk/coverage.py reads
them for the phone alerts and the weekly report."""
import copy
from datetime import date, time

from agentdesk import alerts, coverage, health
from agentdesk.clock import at_ct
from agentdesk.config import load_config
from agentdesk.journal import Journal

CFG = load_config()
THU, FRI, MON = date(2026, 12, 17), date(2026, 12, 18), date(2026, 12, 21)
XMAS_EVE = date(2026, 12, 24)
GREEN = {"checks": [health.row("Engine", health.OK, "running in paper mode")], "state": health.OK}


def at(d, hh, mm=0):
    return at_ct(d, time(hh, mm))


def ran(path, day, *spans):
    j = Journal(path)
    for a, b in spans:
        t = at(day, *a)
        while t < at(day, *b):
            j.record_minute(str(day), "paper", t)
            t += 60
    j.db.close()


def cfg_for(tmp_path):
    c = copy.deepcopy(CFG)
    c["journal_path"] = str(tmp_path / "j.db")
    c["alerts"] = {**c["alerts"], "morning": False}
    return c


def check(cfg, now, tmp_path, sent, ok=True):
    def sender(text, to, banner=True):
        sent.append(text)
        return ok
    return alerts.check(cfg, now, fetcher=lambda url: GREEN, sender=sender, to="+15550001234",
                        state_path=tmp_path / "state.json")


def started(cfg, tmp_path, now):
    """The first check after an install: says hello, and judges no session that ended before it."""
    sent = []
    check(cfg, now, tmp_path, sent)
    assert sent == [alerts.HELLO]
    return []


# ---------------------------------------------------------------- reading the minutes
def test_minutes_ran_and_the_gaps(tmp_path):
    cfg = cfg_for(tmp_path)
    ran(cfg["journal_path"], THU, ((8, 30), (9, 12)), ((9, 31), (15, 0)))
    c = coverage.session(cfg["journal_path"], THU, cfg)
    assert (c.ran, c.total) == (390 - 19, 390)
    assert c.gaps == [(at(THU, 9, 12), at(THU, 9, 31))]
    assert "09:12-09:31" in c.missing()


def test_an_early_close_counts_to_noon(tmp_path):
    cfg = cfg_for(tmp_path)
    ran(cfg["journal_path"], XMAS_EVE, ((8, 30), (12, 30)))
    c = coverage.session(cfg["journal_path"], XMAS_EVE, cfg)
    assert (c.ran, c.total, c.gaps) == (210, 210, [])


def test_so_far_today_counts_only_the_minutes_that_have_passed(tmp_path):
    cfg = cfg_for(tmp_path)
    ran(cfg["journal_path"], THU, ((8, 30), (9, 0)))
    c = coverage.session(cfg["journal_path"], THU, cfg, until=at(THU, 9, 0) + 40)
    assert (c.ran, c.total) == (30, 30)


def test_no_journal_or_no_table_yet_means_no_minutes(tmp_path):
    cfg = cfg_for(tmp_path)
    assert coverage.session(cfg["journal_path"], THU, cfg).ran == 0
    assert not (tmp_path / "j.db").exists()                       # reading never creates it


def test_an_unreadable_journal_is_not_a_missed_day(tmp_path):
    cfg = cfg_for(tmp_path)
    (tmp_path / "j.db").write_bytes(b"not a database, but long enough to look like one" * 50)
    assert coverage.session(cfg["journal_path"], THU, cfg) is None


# ---------------------------------------------------------------- texts
def test_a_session_cut_short_is_texted_once_after_the_close(tmp_path):
    cfg = cfg_for(tmp_path)
    sent = started(cfg, tmp_path, at(THU, 7, 30))
    ran(cfg["journal_path"], THU, ((8, 30), (10, 22)))
    check(cfg, at(THU, 15, 2), tmp_path, sent)
    assert sent == []
    check(cfg, at(THU, 15, 11), tmp_path, sent)
    assert len(sent) == 1
    assert "112 of 390" in sent[0] and "29%" in sent[0] and "Thu Dec 17" in sent[0] and "10:22-15:00" in sent[0]
    assert "lid open" in sent[0]
    check(cfg, at(THU, 15, 16), tmp_path, sent)
    assert len(sent) == 1


def test_missed_days_are_texted_when_the_mac_wakes_and_not_at_night(tmp_path):
    cfg = cfg_for(tmp_path)
    sent = started(cfg, tmp_path, at(THU, 16))
    check(cfg, at(MON, 22, 30), tmp_path, sent)                    # asleep Friday and Monday; 22:30 is outside the window
    assert sent == []
    check(cfg, at(date(2026, 12, 22), 7, 5), tmp_path, sent)
    assert len(sent) == 1
    assert "Fri Dec 18" in sent[0] and "Mon Dec 21" in sent[0] and "Sat" not in sent[0]
    assert sent[0].count("didn't run") == 2


def test_a_full_session_sends_nothing(tmp_path):
    cfg = cfg_for(tmp_path)
    sent = started(cfg, tmp_path, at(THU, 7, 30))
    ran(cfg["journal_path"], THU, ((8, 33), (15, 0)))
    check(cfg, at(THU, 12), tmp_path, sent)
    check(cfg, at(THU, 15, 11), tmp_path, sent)
    assert sent == []


def test_waking_mid_session_texts_once_that_day(tmp_path):
    cfg = cfg_for(tmp_path)
    sent = started(cfg, tmp_path, at(date(2026, 12, 16), 16))
    ran(cfg["journal_path"], THU, ((8, 30), (9, 12)))
    check(cfg, at(THU, 9, 20), tmp_path, sent)                     # 8 minutes: not worth a text
    assert sent == []
    check(cfg, at(THU, 9, 31), tmp_path, sent)
    assert len(sent) == 1 and "19 of the first 61" in sent[0] and "09:12-09:31" in sent[0]
    check(cfg, at(THU, 10, 30), tmp_path, sent)
    assert len(sent) == 1


def test_holidays_and_weekends_are_not_missed_sessions(tmp_path):
    cfg = cfg_for(tmp_path)
    sent = started(cfg, tmp_path, at(XMAS_EVE, 15))
    check(cfg, at(date(2026, 12, 25), 15, 30), tmp_path, sent)
    check(cfg, at(date(2026, 12, 27), 15, 30), tmp_path, sent)
    assert sent == []


def test_an_unreadable_journal_is_judged_at_a_later_check(tmp_path, monkeypatch):
    cfg = cfg_for(tmp_path)
    sent = started(cfg, tmp_path, at(THU, 7, 30))
    real = coverage.session
    monkeypatch.setattr(coverage, "session", lambda *a, **k: None)
    check(cfg, at(THU, 15, 11), tmp_path, sent)
    assert sent == []
    monkeypatch.setattr(coverage, "session", real)
    check(cfg, at(THU, 15, 16), tmp_path, sent)
    assert len(sent) == 1
