from contextlib import chdir
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from approved_versions import APPROVED_VERSIONS_FILE
from check_new_dependencies import (
    MINIMUM_VERSION_AGE,
    LockedVersion,
    age_problem,
    approved_on_base,
    is_approved,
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


def test_a_version_the_approved_versions_list_is_approved() -> None:
    assert is_approved(YOUNG, {("npm", "left-pad", "1.3.0")})


def test_approving_one_version_approves_no_other() -> None:
    assert not is_approved(YOUNG, {("npm", "left-pad", "1.3.1")})


def commit_everything(message: str) -> None:
    git("add", "--all")
    identity = ["-c", "user.name=Test", "-c", "user.email=test@example.com"]
    git(*identity, "commit", "--quiet", "--message", message)


def test_a_line_the_pull_request_adds_approves_nothing() -> None:
    with TemporaryDirectory() as repository, chdir(repository):
        git("init", "--quiet")
        approvals = Path(APPROVED_VERSIONS_FILE)
        merged_line = "npm left-pad 1.3.1 Fixes a crash.\n"
        approvals.write_text(merged_line, encoding="utf-8")
        commit_everything("base")
        base = git("rev-parse", "HEAD").stdout.strip()
        added_line = "npm left-pad 1.3.0 Approves itself.\n"
        approvals.write_text(merged_line + added_line, encoding="utf-8")
        commit_everything("pull request")

        assert approved_on_base(base) == {("npm", "left-pad", "1.3.1")}
