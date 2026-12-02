from datetime import UTC, datetime, timedelta
from pathlib import Path

import check_new_dependencies
import pytest
from approved_versions import APPROVED_VERSIONS_FILE
from check_new_dependencies import (
    MINIMUM_VERSION_AGE,
    LockedVersion,
    age_problem,
    approved_on_base,
    version_problem,
)
from pull_request import git

NOW = datetime(2026, 11, 5, tzinfo=UTC)
LABEL = str(LockedVersion("npm", "left-pad", "1.3.0"))


def test_a_version_the_registry_lacks_fails() -> None:
    problem = age_problem(LABEL, None, NOW, MINIMUM_VERSION_AGE)
    assert problem == "left-pad@1.3.0 (npm) is not on its registry. Check the name."


def test_a_version_under_the_minimum_age_fails() -> None:
    published = NOW - timedelta(days=3)
    problem = age_problem(LABEL, published, NOW, MINIMUM_VERSION_AGE)
    assert problem == "left-pad@1.3.0 (npm) is 3 days old, under the 7-day minimum."


def test_a_version_at_the_minimum_age_passes() -> None:
    published = NOW - MINIMUM_VERSION_AGE
    assert age_problem(LABEL, published, NOW, MINIMUM_VERSION_AGE) is None


YOUNG = LockedVersion("npm", "left-pad", "1.3.0")


@pytest.fixture
def young_release(monkeypatch: pytest.MonkeyPatch) -> None:
    """A registry that released the version 3 days ago, and no advisory for it."""

    def released_three_days_ago(_name: str, _version: str) -> datetime:
        return NOW - timedelta(days=3)

    def names_no_fix(_ecosystem: str, _name: str, _version: str) -> bool:
        return False

    monkeypatch.setitem(check_new_dependencies.RELEASED, "npm", released_three_days_ago)
    monkeypatch.setattr(check_new_dependencies, "fixes_advisory", names_no_fix)


@pytest.mark.usefixtures("young_release")
def test_a_young_version_the_approved_versions_list_passes() -> None:
    approved = {("npm", "left-pad", "1.3.0")}
    assert version_problem(YOUNG, NOW, approved) is None


@pytest.mark.usefixtures("young_release")
def test_a_young_version_fails_when_another_version_is_approved() -> None:
    approved = {("npm", "left-pad", "1.3.1")}
    problem = version_problem(YOUNG, NOW, approved)
    assert problem == "left-pad@1.3.0 (npm) is 3 days old, under the 7-day minimum."


def commit_everything(message: str) -> None:
    git("add", "--all")
    identity = ["-c", "user.name=Test", "-c", "user.email=test@example.com"]
    git(*identity, "commit", "--quiet", "--message", message)


def test_a_line_the_pull_request_adds_approves_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    git("init", "--quiet")
    approvals = tmp_path / APPROVED_VERSIONS_FILE
    approvals.write_text("npm left-pad 1.3.1 Fixes a crash.\n", encoding="utf-8")
    commit_everything("base")
    base = git("rev-parse", "HEAD").stdout.strip()
    approvals.write_text(
        "npm left-pad 1.3.1 Fixes a crash.\nnpm left-pad 1.3.0 Approves itself.\n",
        encoding="utf-8",
    )
    commit_everything("pull request")

    assert approved_on_base(base) == {("npm", "left-pad", "1.3.1")}
