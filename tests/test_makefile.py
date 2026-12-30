"""`make publish-site`, against a throwaway remote."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

MAKEFILE = Path(__file__).parents[1] / "Makefile"
IDENTITY = {f"GIT_{role}_{key}": value for role in ("AUTHOR", "COMMITTER")
            for key, value in (("NAME", "Test"), ("EMAIL", "test@example.com"))}


@pytest.fixture
def git(tmp_path):
    if not shutil.which("make"):
        pytest.skip("needs make")
    work = tmp_path / "work"
    work.mkdir()

    def run(*command, check=True, **env):
        return subprocess.run(command,  # noqa: S603 - fixed commands on a temporary repository
                              cwd=work, check=check, capture_output=True, text=True,
                              env={**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, **IDENTITY, **env})

    run("git", "init", "-q", "--bare", "../remote.git")
    run("git", "init", "-q", "-b", "main")
    run("git", "remote", "add", "origin", "../remote.git")
    shutil.copy(MAKEFILE, work)
    (work / "reports").mkdir()
    (work / "reports" / "index.html").write_text("old")
    run("git", "add", ".")
    run("git", "commit", "-qm", "first")
    run("git", "push", "-q", "origin", "main:gh-pages")
    (work / "reports" / "index.html").write_text("new")
    run("git", "commit", "-qam", "second")
    return run


def live(git) -> str:
    return git("git", "ls-remote", "origin", "refs/heads/gh-pages").stdout


def test_publish_site_puts_the_reports_on_the_branch(git):
    git("make", "publish-site")
    git("git", "fetch", "-q", "origin", "gh-pages")
    assert git("git", "show", "FETCH_HEAD:index.html").stdout == "new"


def test_publish_site_never_deletes_the_branch(git):
    """Regression: when the commit failed, the push had an empty source, which deletes the live site."""
    before = live(git)
    assert git("make", "publish-site", check=False, GIT_AUTHOR_NAME="").returncode != 0
    assert before
    assert live(git) == before
