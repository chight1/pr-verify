"""The versions a project approved before they reached the minimum age, one to
a line of approved-versions.pr-verify.txt:

    npm cross-spawn 7.1.1 Fixes CVE-2026-137197.

An ecosystem, a package, one exact version and the reason for approving it. A
line that starts with # is a comment. The gate reads the file from the commit a
pull request merges into, so a pull request cannot approve the versions it adds.
"""

from __future__ import annotations

from registry_lookups import RELEASED
from requirement import normalized

APPROVED_VERSIONS_FILE = "approved-versions.pr-verify.txt"
# Ecosystem, package, version and reason.
ENTRY_FIELDS = 4

ApprovedVersion = tuple[str, str, str]


def entries(text: str | None) -> list[str]:
    """The file's lines that are neither blank nor comments."""
    if text is None:
        return []
    lines = [line.strip() for line in text.splitlines()]
    return [line for line in lines if line and not line.startswith("#")]


def approved_version(entry: str) -> ApprovedVersion | None:
    """The version an entry approves, or None when the entry cannot be read."""
    fields = entry.split(maxsplit=ENTRY_FIELDS - 1)
    if len(fields) < ENTRY_FIELDS:
        return None
    ecosystem, name, version, _reason = fields
    if ecosystem not in RELEASED:
        return None
    if ecosystem == "pypi":
        # Lockfile parsing compares Python names as PyPI does.
        name = normalized(name)
    return (ecosystem, name, version)


def approved_versions(text: str | None) -> set[ApprovedVersion]:
    approved: set[ApprovedVersion] = set()
    for entry in entries(text):
        version = approved_version(entry)
        if version is not None:
            approved.add(version)
    return approved


def unreadable_entries(text: str | None) -> list[str]:
    return [entry for entry in entries(text) if approved_version(entry) is None]


def unreadable_problem(entry: str) -> str:
    ecosystems = ", ".join(sorted(RELEASED))
    return (
        f'{APPROVED_VERSIONS_FILE} has a line that cannot be read: "{entry}". '
        f"Write an ecosystem ({ecosystems}), a package, a version and a reason."
    )
