"""CI runs the Chromium browser tests (#669, 2027-01-01). The `tests` job has no browser, so every browser test
skipped itself there; a `browser-tests` job now installs Chromium, and REQUIRE_CHROMIUM=1 turns a "no Chromium" skip
into a failure so a broken install can't read as green."""
import os
import pathlib
import subprocess
import sys

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[1]


def _jobs():
    return yaml.safe_load((ROOT / ".github" / "workflows" / "qa.yml").read_text())["jobs"]


def test_workflow_has_a_browser_tests_job():
    jobs = _jobs()
    assert "browser-tests" in jobs
    steps = jobs["browser-tests"]["steps"]
    runs = " ".join(s.get("run", "") for s in steps)
    assert "playwright install --with-deps chromium" in runs
    run_step = [s for s in steps if "pytest" in s.get("run", "")]
    assert len(run_step) == 1
    assert run_step[0].get("env", {}).get("REQUIRE_CHROMIUM") == "1"
    assert "chromium\\.launch" in run_step[0]["run"]


def test_required_jobs_are_unchanged():
    jobs = _jobs()
    assert "tests" in jobs and "secret-scan" in jobs
    assert "playwright install" not in " ".join(s.get("run", "") for s in jobs["tests"]["steps"])


def test_the_job_selects_every_file_that_launches_chromium():
    import re
    picked = sorted(p.name for p in (ROOT / "tests").glob("test_*.py")
                    if re.search(r"chromium\.launch|sync_playwright", p.read_text()))
    assert len(picked) >= 30, picked   # about 40 on 2027-01-01


def _run(tmp_path, env_value):
    (tmp_path / "conftest.py").write_text("from tests.conftest import pytest_runtest_makereport  # noqa: F401\n")
    (tmp_path / "test_x.py").write_text(
        "import pytest\n"
        "def test_browser():\n    pytest.skip('no Chromium available')\n"
        "def test_other():\n    pytest.skip('node not available')\n")
    env = dict(os.environ, PYTHONPATH=str(ROOT))
    env.pop("REQUIRE_CHROMIUM", None)
    if env_value:
        env["REQUIRE_CHROMIUM"] = env_value
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "no:xdist",
                        str(tmp_path / "test_x.py")], capture_output=True, text=True, env=env, cwd=tmp_path)
    return r.stdout + r.stderr


def test_require_chromium_turns_a_browser_skip_into_a_failure(tmp_path):
    out = _run(tmp_path, "1")
    assert "1 failed" in out and "1 skipped" in out, out


def test_without_the_flag_browser_skips_stay_skips(tmp_path):
    out = _run(tmp_path, None)
    assert "2 skipped" in out and "failed" not in out, out
