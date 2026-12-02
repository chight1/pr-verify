"""Fails a pull request whose dependencies its registry cannot vouch for.

Every direct dependency fails when its registry does not have it, the mark of a
package name a model made up or of one the registry removed as malware, and when
it comes from git or a URL, which no registry dates. One the pull request adds
also fails when the registry has had it for less than 30 days, since it may be
registered to catch a made-up name. A version the pull request adds to a
lockfile fails when it was published less than 7 days ago, which is how a
hijacked maintainer account ships malware before anyone notices, unless a
published advisory names it as the fix for a vulnerability or the project's
approved versions, as the base commit has them, list it. A package it adds to a
lockfile from git or a URL fails, as a direct one does.

With GATE_SCOPE set to changes, only the dependencies the pull request adds are
looked up, so a codebase whose existing dependencies fail can still take a pull
request that adds good ones.

Usage: check_new_dependencies.py. Compares each tracked manifest and lockfile
with its copy on the pull request's base commit, read from the event GitHub
Actions provides.
"""

from __future__ import annotations

import os
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import partial
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, TypeVar

from approved_versions import (
    APPROVED_VERSIONS_FILE,
    ApprovedVersion,
    approved_versions,
    unreadable_entries,
    unreadable_problem,
)
from cpp_manifest_parsing import local_vcpkg_ports, with_vcpkg_configuration
from lockfile_parsing import lockfile_parser, outside_source_parser
from manifest_parsing import manifest_parser
from pull_request import base_sha, fetch_commit, git
from registry_lookups import CREATED, RELEASED, fixes_advisory

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

    from requirement import Requirement

MINIMUM_PACKAGE_AGE = timedelta(days=30)
MINIMUM_VERSION_AGE = timedelta(days=7)
LOOKUP_THREADS = 16

Parsed = TypeVar("Parsed")


@dataclass(frozen=True)
class Dependency:
    ecosystem: str
    requirement: Requirement
    # Whether the pull request adds it, rather than the base commit having it.
    added: bool

    def __str__(self) -> str:
        return f"{self.requirement.name} ({self.ecosystem})"


@dataclass(frozen=True)
class LockedVersion:
    ecosystem: str
    name: str
    version: str

    def __str__(self) -> str:
        return f"{self.name}@{self.version} ({self.ecosystem})"


@dataclass(frozen=True)
class LockedSource:
    """A package a lockfile installs from git or a URL rather than a registry."""

    ecosystem: str
    name: str
    source: str

    def __str__(self) -> str:
        return f"{self.name} ({self.ecosystem})"


def checkout_text(path: str) -> str | None:
    """What a file holds in the checkout; None when there is no such file."""
    file = Path(path)
    if not file.is_file():
        return None
    return file.read_text(encoding="utf-8")


def commit_text(sha: str, path: str) -> str | None:
    """What a file held on a commit; None when the commit had no such file."""
    shown = git("show", f"{sha}:{path}")
    if shown.returncode != 0:
        return None
    return shown.stdout


def manifest_text(path: str, read: Callable[[str], str | None]) -> str | None:
    """A manifest as its package manager reads it: vcpkg.json together with the
    vcpkg-configuration.json beside it, which can name other registries."""
    text = read(path)
    manifest = PurePosixPath(path)
    if text is None or manifest.name != "vcpkg.json":
        return text
    configuration = read(str(manifest.with_name("vcpkg-configuration.json")))
    return with_vcpkg_configuration(text, configuration)


def parsed(text: str | None, parse: Callable[[str], set[Parsed]]) -> set[Parsed]:
    if text is None:
        return set()
    return parse(text)


def added(path: str, base: str, parse: Callable[[str], set[Parsed]]) -> set[Parsed]:
    """What a file holds now that it did not hold on the base commit."""
    return parsed(checkout_text(path), parse) - parsed(commit_text(base, path), parse)


def direct_dependencies(paths: list[str], base: str) -> list[Dependency]:
    """Every dependency the manifests name, each marked as added or already
    there. vcpkg ports kept in the repository are left out, as local paths are."""
    local_ports = local_vcpkg_ports(paths)
    at_base_commit = partial(commit_text, base)
    dependencies: list[Dependency] = []
    for path in paths:
        parser = manifest_parser(path)
        if parser is None:
            continue
        ecosystem, parse = parser
        current = parsed(manifest_text(path, checkout_text), parse)
        at_base = parsed(manifest_text(path, at_base_commit), parse)
        for requirement in sorted(current, key=lambda listed: listed.name):
            if ecosystem == "vcpkg" and requirement.name in local_ports:
                continue
            added_here = requirement not in at_base
            dependencies.append(Dependency(ecosystem, requirement, added=added_here))
    return dependencies


def added_versions(paths: Iterable[str], base: str) -> list[LockedVersion]:
    versions: list[LockedVersion] = []
    for path in paths:
        parser = lockfile_parser(path)
        if parser is None:
            continue
        ecosystem, parse = parser
        new = sorted(added(path, base, parse))
        versions.extend(
            LockedVersion(ecosystem, name, version) for name, version in new
        )
    return versions


def not_on_registry(label: str) -> str:
    return f"{label} is not on its registry. Check the name."


def age_problem(
    label: str, published: datetime | None, now: datetime, minimum: timedelta
) -> str | None:
    """Why something its registry dates fails, or None when it is old enough."""
    if published is None:
        return not_on_registry(label)
    age = now - published
    if age < minimum:
        return f"{label} is {age.days} days old, under the {minimum.days}-day minimum."
    return None


def package_problem(dependency: Dependency, now: datetime) -> str | None:
    requirement = dependency.requirement
    if requirement.outside_source is not None:
        return (
            f"{dependency} comes from {requirement.outside_source}, not a registry. "
            "Publish it to one, or keep its code in the repository."
        )
    created = CREATED[dependency.ecosystem](requirement.name)
    if created is None:
        return not_on_registry(str(dependency))
    # One already on the base commit was old enough when it was added.
    if not dependency.added:
        return None
    return age_problem(str(dependency), created, now, MINIMUM_PACKAGE_AGE)


def added_sources(paths: Iterable[str], base: str) -> list[LockedSource]:
    sources: list[LockedSource] = []
    for path in paths:
        parser = outside_source_parser(path)
        if parser is None:
            continue
        ecosystem, parse = parser
        new = sorted(added(path, base, parse))
        sources.extend(LockedSource(ecosystem, name, source) for name, source in new)
    return sources


def source_problem(locked: LockedSource) -> str:
    return (
        f"{locked} is locked to {locked.source}, not a registry. "
        "Publish it to one, or keep its code in the repository."
    )


def is_approved(locked: LockedVersion, approved: set[ApprovedVersion]) -> bool:
    return (locked.ecosystem, locked.name, locked.version) in approved


def version_problem(
    locked: LockedVersion, now: datetime, approved: set[ApprovedVersion]
) -> str | None:
    released = RELEASED[locked.ecosystem](locked.name, locked.version)
    problem = age_problem(str(locked), released, now, MINIMUM_VERSION_AGE)
    if problem is None or released is None:
        return problem
    if is_approved(locked, approved):
        return None
    # A version too new to trust still passes when an advisory names it as a fix,
    # so a security update is never held back.
    if fixes_advisory(locked.ecosystem, locked.name, locked.version):
        return None
    return problem


def approved_on_base(base: str) -> set[ApprovedVersion]:
    """The approved versions as the base commit has them, so a pull request
    cannot approve the versions it adds."""
    return approved_versions(commit_text(base, APPROVED_VERSIONS_FILE))


def problems(
    dependencies: list[Dependency],
    versions: list[LockedVersion],
    approved: set[ApprovedVersion],
) -> list[str]:
    """Every failure, with the registries asked many packages at a time."""
    now = datetime.now(UTC)
    check_package = partial(package_problem, now=now)
    check_version = partial(version_problem, now=now, approved=approved)
    with ThreadPoolExecutor(max_workers=LOOKUP_THREADS) as pool:
        package_results = list(pool.map(check_package, dependencies))
        version_results = list(pool.map(check_version, versions))
    found = [result for result in package_results if result is not None]
    found.extend(result for result in version_results if result is not None)
    return found


def main() -> int:
    base = base_sha()
    if base is None:
        sys.stdout.write("Not a pull request, so there is no base to compare with.\n")
        return 0
    fetch_commit(base)
    # Lockfiles are among the files the other checks leave out, so every tracked
    # file is read here.
    tracked = git("ls-files").stdout.splitlines()
    dependencies = direct_dependencies(tracked, base)
    if os.environ.get("GATE_SCOPE") == "changes":
        dependencies = [dependency for dependency in dependencies if dependency.added]
    versions = added_versions(tracked, base)
    found = [source_problem(locked) for locked in added_sources(tracked, base)]
    found.extend(problems(dependencies, versions, approved_on_base(base)))
    # A line that cannot be read fails in the pull request that writes it.
    unreadable = unreadable_entries(checkout_text(APPROVED_VERSIONS_FILE))
    found.extend(unreadable_problem(entry) for entry in unreadable)
    for problem in found:
        sys.stderr.write(f"{problem}\n")
    if found:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
