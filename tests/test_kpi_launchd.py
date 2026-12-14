"""The KPI binary quote recorder LaunchAgent (com.agentdesk.kpi) and its install (static checks; launchd is Mac-only).
Pre-registration: research/kx1_prereg.md (section 3)."""
import plistlib
import re
import subprocess
from pathlib import Path

from agentdesk import health

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ROOT / "tools"


def test_kpi_plist_fires_on_the_recording_windows():
    pl = plistlib.loads((TOOLS / "launchd" / "com.agentdesk.kpi.plist").read_bytes())
    assert pl["Label"] == "com.agentdesk.kpi"
    assert pl["ProgramArguments"] == ["__APP__/.venv/bin/python", "__APP__/src/research/kx1_quotes.py", "--out",
                                      "__HOME__/.agentdesk/kpi"]
    times = {(d["Hour"], d["Minute"]) for d in pl["StartCalendarInterval"]}
    assert times == {(h, 30) for h in range(8, 15)} | {(14, 50)}
    assert pl["RunAtLoad"] is False and "KeepAlive" not in pl
    assert pl["StandardErrorPath"].startswith("__HOME__/.agentdesk/kpi/")
    assert (ROOT / "research" / "kx1_quotes.py").exists()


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
