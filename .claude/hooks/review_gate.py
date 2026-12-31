#!/usr/bin/env python3
"""Refuse a pull request whose code was not approved by enough reviewers.

`record` stores the verdict of a `reviewer` agent, `check` runs before the
tools that can open a pull request. See "Development Flow" in CLAUDE.md.

This prevents a step from being forgotten. It is not a security barrier:
whoever can edit the repository can edit this file.
"""

import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

REVIEWER = "reviewer"
BASE = "origin/main"
APPROVED = "APPROVED"
STANDARD_REVIEWS = 2
LIGHT_REVIEWS = 1

COMMIT_LINE = re.compile(r"^\W*COMMIT:\W*([0-9a-f]{7,40})\W*$", re.MULTILINE)
VERDICT_LINE = re.compile(
    r"^\W*VERDICT:\W*(APPROVED|CHANGES REQUESTED)\W*$", re.MULTILINE
)
LIGHT_TRAILER = re.compile(r"^Track: Light$", re.MULTILINE | re.IGNORECASE)

GH_PR_CREATE = re.compile(r"\bgh\s+pr\s+(create|new)\b")
PULLS_ENDPOINT = re.compile(r"\brepos/[^\s/]+/[^\s/]+/pulls(?=[\s\"']|$)")
READ_METHOD = re.compile(r"(-X|--method|--request)[\s=]*GET\b")
WRITE_OPTION = re.compile(
    r"(?<!\S)(-f|-F|--field|--raw-field|--input|-d|--data\S*|--json"
    r"|(-X|--method|--request)[\s=]*POST)"
)
HEAD_OPTION = re.compile(
    r"(?:\bhead=|--head[\s=]+|\s-H\s+|\"head\"\s*:\s*)[\"']?([\w./:-]+)"
)

Review = dict[str, str]


class GateError(Exception):
    """Its message tells Claude why the pull request is refused."""


def git(cwd: str, *arguments: str) -> str:
    result = subprocess.run(
        ["git", *arguments], cwd=cwd, capture_output=True, text=True
    )
    if result.returncode != 0:
        raise GateError(f"git {arguments[0]} failed: {result.stderr.strip()}")
    return result.stdout.strip()


def reviews_path(cwd: str) -> Path:
    """In the git folder: never committed, and shared by the worktrees."""
    folder = git(cwd, "rev-parse", "--git-common-dir")
    return Path(cwd, folder, "claude-reviews.json")


def load_reviews(cwd: str) -> list[Review]:
    path = reviews_path(cwd)
    return json.loads(path.read_text()) if path.exists() else []


def record(event: dict[str, Any]) -> None:
    """Store a verdict. A report without one is ignored: the pull request
    stays refused."""
    if event.get("agent_type") != REVIEWER:
        return
    report = (event.get("tool_input") or {}).get("message") or event.get(
        "last_assistant_message"
    )
    if not isinstance(report, str):
        return
    commits = COMMIT_LINE.findall(report)
    verdicts = VERDICT_LINE.findall(report)
    if not commits or not verdicts:
        return

    cwd = event["cwd"]
    commit = git(cwd, "rev-parse", "--verify", f"{commits[-1]}^{{commit}}")
    agent = event["agent_id"]
    reviews = [
        review
        for review in load_reviews(cwd)
        if (review["agent"], review["commit"]) != (agent, commit)
    ]
    reviews.append({"agent": agent, "commit": commit, "verdict": verdicts[-1]})
    reviews_path(cwd).write_text(json.dumps(reviews, indent=2))


def opened_branch(event: dict[str, Any]) -> str | None:
    """The branch of the pull request this call opens, None if it opens
    none, and an empty string for the current branch."""
    tool_input = event.get("tool_input") or {}
    if event.get("tool_name") != "Bash":
        return str(tool_input.get("head") or "")

    command = str(tool_input.get("command") or "").replace("\\\n", " ")
    uses_api = (
        PULLS_ENDPOINT.search(command)
        and WRITE_OPTION.search(command)
        and not READ_METHOD.search(command)
    )
    if not uses_api and not GH_PR_CREATE.search(command):
        return None
    head = HEAD_OPTION.search(command)
    return head.group(1) if head else ""


def is_documentation(path: str) -> bool:
    """The files of .claude change how Claude works: they are code."""
    return path.endswith(".md") and not path.startswith(".claude/")


def required_reviews(cwd: str, commit: str) -> int:
    base = git(cwd, "merge-base", BASE, commit)
    files = git(
        cwd, "diff", "--name-only", "--no-renames", base, commit
    ).splitlines()
    if all(is_documentation(path) for path in files):
        return 0
    messages = git(cwd, "log", "--format=%B", f"{base}..{commit}")
    if LIGHT_TRAILER.search(messages):
        return LIGHT_REVIEWS
    return STANDARD_REVIEWS


def check(event: dict[str, Any]) -> None:
    branch = opened_branch(event)
    if branch is None:
        return
    cwd = event["cwd"]
    branch = branch.rsplit(":", 1)[-1] or git(cwd, "branch", "--show-current")
    commit = git(
        cwd,
        "rev-parse",
        "--verify",
        f"refs/remotes/origin/{branch}^{{commit}}",
    )

    required = required_reviews(cwd, commit)
    if required == 0:
        return
    reviews = [r for r in load_reviews(cwd) if r["commit"] == commit]
    if any(review["verdict"] != APPROVED for review in reviews):
        raise GateError(
            f"a reviewer requested changes on {commit[:9]}. Fix them, or "
            "explain to that same reviewer why they are not needed."
        )
    if len(reviews) < required:
        raise GateError(
            f"{commit[:9]}, the pushed commit of {branch}, has "
            f"{len(reviews)} approval(s) out of {required}. Start a "
            f"`{REVIEWER}` agent on this commit."
        )


def deny(reason: str) -> None:
    print(
        json.dumps(
            {
                "hookSpecificOutput": {
                    "hookEventName": "PreToolUse",
                    "permissionDecision": "deny",
                    "permissionDecisionReason": (
                        f"Pull request refused: {reason} "
                        'See "Development Flow" in CLAUDE.md.'
                    ),
                }
            }
        )
    )


def main() -> None:
    event = json.load(sys.stdin)
    if sys.argv[1] == "record":
        record(event)
        return
    try:
        check(event)
    except Exception as e:
        deny(str(e) if isinstance(e, GateError) else repr(e))


if __name__ == "__main__":
    main()
