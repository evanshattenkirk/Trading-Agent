"""The KPI binary quote recorder LaunchAgent (com.agentdesk.kpi) and its install (static checks; launchd is Mac-only).
Pre-registration: research/kx1_prereg.md (section 3)."""
import importlib.util
import plistlib
import re
import subprocess
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from agentdesk import health

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ROOT / "tools"


def test_kpi_plist_fires_on_the_recording_windows():
    pl = plistlib.loads((TOOLS / "launchd" / "com.agentdesk.kpi.plist").read_bytes())
    assert pl["Label"] == "com.agentdesk.kpi"
    assert pl["ProgramArguments"] == ["__APP__/.venv/bin/python", "__APP__/src/research/kx1_quotes.py", "--out",
                                      "__HOME__/.agentdesk/kpi"]
    # Every hour at :30 and :50, no hour named: launchd uses the Mac's own zone, and on Eastern time a fixed 14:50
    # was 13:50 CT, so no full slot was ever taken (full review 2026-12-22, finding 7).
    assert pl["StartCalendarInterval"] == [{"Minute": 30}, {"Minute": 50}]
    assert pl["RunAtLoad"] is False and "KeepAlive" not in pl
    assert pl["StandardErrorPath"].startswith("__HOME__/.agentdesk/kpi/")
    assert (ROOT / "research" / "kx1_quotes.py").exists()


@pytest.mark.parametrize("zone", ["America/New_York", "America/Chicago", "America/Los_Angeles"])
def test_every_slot_is_taken_once_whatever_zone_the_mac_is_in(zone):
    """The day's fires, as launchd makes them in `zone`, against the script's own Central-time slots."""
    spec = importlib.util.spec_from_file_location("kx1_quotes", ROOT / "research" / "kx1_quotes.py")
    q = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(q)
    pl = plistlib.loads((TOOLS / "launchd" / "com.agentdesk.kpi.plist").read_bytes())
    fires = [datetime(2026, 12, 22, h, d["Minute"], tzinfo=ZoneInfo(zone)).astimezone(q.CT)
             for h in range(24) for d in pl["StartCalendarInterval"] if d.get("Hour", h) == h]
    taken = sorted((f"{t:%H:%M}", q.slot_for(t)) for t in fires if q.slot_for(t))
    assert taken == [(f"{h:02d}:30", "near") for h in range(8, 14)] + [("14:30", "full"), ("14:50", "full")]


def test_install_paper_loads_the_kpi_job_even_while_an_engine_runs():
    s = (TOOLS / "install_paper.sh").read_text()
    assert subprocess.run(["bash", "-n", str(TOOLS / "install_paper.sh")]).returncode == 0
    assert 'write_plist "$APP/src/tools/launchd/$KPI.plist" "$KPI_PLIST"' in s
    m = re.search(r'load_job "\$KPI"', s)
    assert m and m.start() > s.index("fi", s.index('if [ -n "$RUNNING" ]'))


def test_manager_panel_watches_the_kpi_job_and_points_at_its_log():
    assert "com.agentdesk.kpi" in health.JOBS and health.JOB_LOGS["kpi"] == "kpi"

    class R:
        def __init__(self, rc, out):
            self.returncode, self.stdout = rc, out

    def run(cmd, **_):
        job = cmd[-1].rsplit("/", 1)[-1]
        return R(0, "last exit code = 1" if job == "com.agentdesk.kpi" else "last exit code = 0")
    r = health.jobs(run, platform="darwin")
    assert r["state"] == health.BAD and "kpi last exit 1" in r["detail"] and "kpi/kpi.log" in r["cmd"]
