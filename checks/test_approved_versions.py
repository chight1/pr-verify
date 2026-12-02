from approved_versions import approved_versions, unreadable_entries

FILE = """\
# Approved after reading the release.
npm cross-spawn 7.1.1 Fixes CVE-2026-137197.

pypi PyYAML 6.0.3 Fixes a crash on empty documents.
"""


def test_each_line_approves_one_exact_version() -> None:
    assert approved_versions(FILE) == {
        ("npm", "cross-spawn", "7.1.1"),
        ("pypi", "pyyaml", "6.0.3"),
    }


def test_a_project_without_the_file_approves_nothing() -> None:
    assert approved_versions(None) == set()


def test_a_line_without_a_reason_approves_nothing_and_is_reported() -> None:
    text = "npm cross-spawn 7.1.1\n"
    assert approved_versions(text) == set()
    assert unreadable_entries(text) == ["npm cross-spawn 7.1.1"]


def test_a_line_for_an_unknown_ecosystem_is_reported() -> None:
    text = "cargo serde 1.0.0 Fixes a panic.\n"
    assert unreadable_entries(text) == ["cargo serde 1.0.0 Fixes a panic."]


def test_comments_and_blank_lines_are_not_reported() -> None:
    assert unreadable_entries(FILE) == []
