"""No Python wheel is committed at the repo root.

#843 committed two (about 55 MB). Production installs from requirements.txt (PyPI), so a committed wheel is only dead weight
in every clone and Docker build context. `.gitignore` has `*.whl`; this catches a forced add.
"""
import os
import subprocess

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_no_wheel_is_tracked_at_the_repo_root():
    out = subprocess.run(["git", "ls-files", "--", ":(glob)*.whl"], cwd=ROOT, capture_output=True, text=True, check=True)
    assert out.stdout.split() == []
