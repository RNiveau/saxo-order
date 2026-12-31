#!/usr/bin/env python3
"""Refuse a pull request whose code was not approved by enough reviewers.

`record` stores the verdict of a `reviewer` agent, `check` runs before the
tools that can open a pull request. See "Development Flow" in CLAUDE.md.

This prevents a step from being forgotten. It is not a security barrier:
whoever can edit the repository can edit this file.
"""

import fcntl
import json
import re
import shlex
import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

REVIEWER = "reviewer"
BASE = "origin/main"
APPROVED = "APPROVED"
STANDARD_REVIEWS = 2
LIGHT_REVIEWS = 1
CONNECTOR_SUFFIX = "__create_pull_request"

COMMIT_LINE = re.compile(r"^\W*COMMIT:\W*([0-9a-f]{7,40})\W*$", re.MULTILINE)
VERDICT_LINE = re.compile(
    r"^\W*VERDICT:\W*(APPROVED|CHANGES REQUESTED)\W*$", re.MULTILINE
)
LIGHT_TRAILER = re.compile(r"^Track: Light$", re.MULTILINE | re.IGNORECASE)

HEREDOC = re.compile(
    r"<<-?\s*(['\"]?)(\w+)\1([^\n]*)\n.*?^\s*\2[ \t]*$",
    re.DOTALL | re.MULTILINE,
)
SEPARATORS = ";|&()`\n"
SUBSTITUTION = re.compile(r"\$\(|`")
REPOSITORY_OPTIONS = ("-R", "--repo")
METHOD_OPTIONS = ("-X", "--method", "--request")
FIELD_OPTIONS = ("-f", "-F", "--field", "--raw-field")
BODY_OPTIONS = (
    "--input",
    "-d",
    "--data",
    "--data-raw",
    "--data-binary",
    "--json",
)
GRAPHQL_MUTATION = re.compile(r"\bcreatePullRequest\b")
RUN_ALONE = (
    "run the command that opens it alone, after the push, and name the "
    "branch: gh api repos/<owner>/<repo>/pulls -f head=<branch> ..."
)

Review = dict[str, str]


class GateError(Exception):
    """Its message tells Claude why the pull request is refused."""


class InvalidVerdict(GateError):
    """The reviewer can correct it."""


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


@contextmanager
def stored_reviews(cwd: str) -> Iterator[list[Review]]:
    """The reviews, saved on exit. Two reviewers may finish together."""
    with reviews_path(cwd).open("a+") as file:
        fcntl.flock(file, fcntl.LOCK_EX)
        file.seek(0)
        try:
            reviews = json.loads(file.read() or "[]")
        except json.JSONDecodeError:
            reviews = []
        yield reviews
        file.seek(0)
        file.truncate()
        json.dump(reviews, file, indent=2)


def record(event: dict[str, Any]) -> None:
    """Store a verdict, or raise to make the reviewer write it properly."""
    if event.get("agent_type") != REVIEWER:
        return
    is_handback = event.get("hook_event_name") == "PreToolUse"
    report = str(
        event["tool_input"].get("message")
        if is_handback
        else event.get("last_assistant_message")
    )
    commits = COMMIT_LINE.findall(report)
    verdicts = VERDICT_LINE.findall(report)
    agent = event["agent_id"]
    cwd = event["cwd"]

    with stored_reviews(cwd) as reviews:
        if not commits or not verdicts:
            # After a handback, the closing text holds no verdict
            is_known = any(review["agent"] == agent for review in reviews)
            if not is_handback and (is_known or event.get("stop_hook_active")):
                return
            raise InvalidVerdict(
                "the report must end with exactly two lines, "
                "'COMMIT: <full hash>' and 'VERDICT: APPROVED' or "
                "'VERDICT: CHANGES REQUESTED', with nothing after them."
            )
        try:
            commit = git(
                cwd, "rev-parse", "--verify", f"{commits[-1]}^{{commit}}"
            )
        except GateError:
            if event.get("stop_hook_active"):
                return
            raise InvalidVerdict(f"the commit {commits[-1]} is unknown.")
        reviews[:] = [
            review
            for review in reviews
            if (review["agent"], review["commit"]) != (agent, commit)
        ]
        reviews.append(
            {"agent": agent, "commit": commit, "verdict": verdicts[-1]}
        )


def without_inert_text(text: str) -> str:
    """Drop the comments, and the `$` and backticks that run nothing because
    they are escaped or between single quotes."""
    kept: list[str] = []
    quote = ""
    is_escaped = is_comment = False
    for character in text:
        if is_comment:
            is_comment = character != "\n"
            if is_comment:
                continue
        elif is_escaped:
            is_escaped = False
            if character in "$`":
                kept.pop()
                continue
        elif quote == "'":
            if character == "'":
                quote = ""
            elif character in "$`":
                continue
        elif character == "\\":
            is_escaped = True
        elif quote:
            if character == quote:
                quote = ""
        elif character in "'\"":
            quote = character
        elif character == "#" and (not kept or kept[-1] in " \t\n;"):
            is_comment = True
            continue
        kept.append(character)
    return "".join(kept)


def split_commands(text: str) -> list[list[str]]:
    """The words of each simple command. Raises ValueError when the quotes
    cannot be read."""
    text = HEREDOC.sub(r"\3", text.replace("\\\n", " "))
    return split_words(without_inert_text(text))


def split_words(text: str) -> list[list[str]]:
    lexer = shlex.shlex(text, posix=True, punctuation_chars=SEPARATORS)
    lexer.whitespace = " \t\r"
    lexer.whitespace_split = True
    lexer.commenters = ""
    commands: list[list[str]] = [[]]
    for word in lexer:
        if word and all(character in SEPARATORS for character in word):
            commands.append([])
        else:
            commands[-1].append(word)
            if substitution := SUBSTITUTION.search(word):
                nested = split_words(word[substitution.end() :])
                commands[-1:-1] = nested
    return [command for command in commands if command]


def option_values(words: list[str], names: tuple[str, ...]) -> list[str]:
    """Handles `-f x`, `-fx`, `--field x` and `--field=x`."""
    values = []
    for index, word in enumerate(words):
        for name in names:
            if word == name:
                values.extend(words[index + 1 : index + 2])
            elif name.startswith("--") and word.startswith(f"{name}="):
                values.append(word[len(name) + 1 :])
            elif not name.startswith("--") and word.startswith(name):
                values.append(word[len(name) :])
    return values


def opened_branches(command: list[str]) -> list[str]:
    """The branch of the pull request this command opens, if it opens one.
    Empty when it is not named."""
    program = next(
        (i for i, w in enumerate(command) if Path(w).name in ("gh", "curl")),
        None,
    )
    if program is None:
        return []
    is_gh = Path(command[program]).name == "gh"
    words = command[program + 1 :]
    if is_gh and words and words[0].startswith(REPOSITORY_OPTIONS):
        words = words[1 if "=" in words[0] else 2 :]

    if is_gh and words[:2] in (["pr", "create"], ["pr", "new"]):
        if "--help" in words or "-h" in words:
            return []
        return (option_values(words, ("-H", "--head")) or [""])[-1:]
    if is_gh and words[:1] != ["api"]:
        return []
    if "graphql" in words and any(map(GRAPHQL_MUTATION.search, words)):
        return [""]

    if not any(
        word.split("?")[0].rstrip("/").endswith("/pulls") and " " not in word
        for word in words
    ):
        return []
    fields = option_values(words, FIELD_OPTIONS) if is_gh else []
    methods = option_values(words, METHOD_OPTIONS)
    sends_data = bool(fields or option_values(words, BODY_OPTIONS))
    if (methods[-1].upper() != "POST") if methods else not sends_data:
        return []
    heads = [f.removeprefix("head=") for f in fields if f.startswith("head=")]
    return (heads or [""])[-1:]


def branches_to_check(event: dict[str, Any]) -> list[str]:
    tool = str(event.get("tool_name"))
    tool_input = event.get("tool_input") or {}
    if tool.endswith(CONNECTOR_SUFFIX):
        return [str(tool_input.get("head") or "")]
    if tool != "Bash":
        return []

    text = str(tool_input.get("command") or "")
    try:
        commands = split_commands(text)
    except ValueError:
        if re.search(r"\bgh\s+pr\s+(create|new)\b|/pulls\s", text):
            raise GateError(f"the command cannot be read, {RUN_ALONE}")
        return []
    branches = [b for command in commands for b in opened_branches(command)]
    if branches and any(command[0] == "git" for command in commands):
        raise GateError(RUN_ALONE)
    return branches


def is_documentation(path: str) -> bool:
    """The files of .claude change how Claude works: they are code."""
    if path.startswith("specs/"):
        return True
    return path.endswith(".md") and not path.startswith(".claude/")


def required_reviews(cwd: str, commit: str) -> int:
    base = git(cwd, "merge-base", BASE, commit)
    files = git(
        cwd, "diff", "--name-only", "--no-renames", "-z", base, commit
    ).split("\0")[:-1]
    if not files:
        raise GateError(f"{commit[:9]} changes nothing compared to {BASE}.")
    if all(is_documentation(path) for path in files):
        return 0
    messages = git(cwd, "log", "--format=%B", f"{base}..{commit}")
    if LIGHT_TRAILER.search(messages):
        return LIGHT_REVIEWS
    return STANDARD_REVIEWS


def is_pushed(cwd: str, branch: str, commit: str) -> bool:
    """Whether the local branch, if any, holds nothing more than origin."""
    if not git(cwd, "branch", "--list", branch):
        return True
    ahead = git(cwd, "rev-list", f"{commit}..refs/heads/{branch}")
    return not ahead


def check(event: dict[str, Any]) -> None:
    for branch in branches_to_check(event):
        check_branch(event["cwd"], branch.rsplit(":", 1)[-1])


def check_branch(cwd: str, branch: str) -> None:
    if not branch or "$" in branch:
        raise GateError(f"its branch is not written in full, {RUN_ALONE}")
    commit = git(
        cwd,
        "rev-parse",
        "--verify",
        f"refs/remotes/origin/{branch}^{{commit}}",
    )
    if not is_pushed(cwd, branch, commit):
        raise GateError(f"{branch} has commits that are not pushed.")

    required = required_reviews(cwd, commit)
    if required == 0:
        return
    with stored_reviews(cwd) as stored:
        reviews = [r for r in stored if r["commit"] == commit]
    if any(review["verdict"] != APPROVED for review in reviews):
        raise GateError(
            f"a reviewer requested changes on {commit[:9]}. Fix them in a new "
            "commit, or explain to that same reviewer why they are not needed."
        )
    if len(reviews) < required:
        raise GateError(
            f"{commit[:9]}, the pushed commit of {branch}, has "
            f"{len(reviews)} approval(s) out of {required}. Start a "
            f"`{REVIEWER}` agent on this commit."
        )


def refuse(event: dict[str, Any], reason: str) -> None:
    if event.get("hook_event_name") == "SubagentStop":
        print(json.dumps({"decision": "block", "reason": reason}))
        return
    print(
        json.dumps(
            {
                "hookSpecificOutput": {
                    "hookEventName": "PreToolUse",
                    "permissionDecision": "deny",
                    "permissionDecisionReason": reason,
                }
            }
        )
    )


def main() -> None:
    event = json.load(sys.stdin)
    try:
        if sys.argv[1] == "record":
            record(event)
        else:
            check(event)
    except Exception as e:
        reason = str(e) if isinstance(e, GateError) else repr(e)
        if isinstance(e, InvalidVerdict):
            refuse(event, f"Verdict not recorded: {reason}")
        elif sys.argv[1] == "record":
            # Nothing the reviewer can do: its report must still arrive
            print(f"Verdict not recorded: {reason}", file=sys.stderr)
        else:
            refuse(
                event,
                f"Pull request refused: {reason} "
                'See "Development Flow" in CLAUDE.md.',
            )


if __name__ == "__main__":
    main()
