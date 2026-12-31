import json
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, Optional

import pytest

HOOK = Path(__file__).parents[2] / ".claude" / "hooks" / "review_gate.py"
CREATE = "gh api repos/o/r/pulls -f title=t -f head=feature -f base=main"


class Repository:
    def __init__(self, path: Path) -> None:
        self.path = path
        origin = path.parent / "origin.git"
        subprocess.run(["git", "init", "-q", "--bare", origin], check=True)
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.email", "t@example.com")
        self.git("config", "user.name", "t")
        self.git("config", "commit.gpgsign", "false")
        self.git("remote", "add", "origin", str(origin))
        self.commit("README.md")
        self.git("push", "-q", "origin", "main")
        self.git("checkout", "-q", "-b", "feature")

    def git(self, *arguments: str) -> str:
        return subprocess.run(
            ["git", *arguments],
            cwd=self.path,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()

    def commit(self, name: str, message: str = "change") -> str:
        file = self.path / name
        file.parent.mkdir(parents=True, exist_ok=True)
        with file.open("a") as f:
            f.write("x\n")
        self.git("add", ".")
        self.git("commit", "-q", "-m", message)
        return self.git("rev-parse", "HEAD")

    def push(self, name: str, message: str = "change") -> str:
        commit = self.commit(name, message)
        self.git("push", "-q", "origin", "feature")
        return commit

    def run(self, action: str, **event: Any) -> str:
        return subprocess.run(
            [sys.executable, str(HOOK), action],
            input=json.dumps({"cwd": str(self.path), **event}),
            check=True,
            capture_output=True,
            text=True,
        ).stdout

    def review(
        self,
        commit: str,
        agent: str = "a1",
        verdict: str = "APPROVED",
        agent_type: str = "reviewer",
    ) -> None:
        self.run(
            "record",
            agent_type=agent_type,
            agent_id=agent,
            last_assistant_message=(
                f"No finding.\n\nCOMMIT: {commit}\nVERDICT: {verdict}"
            ),
        )

    def refusal(self, command: str = CREATE) -> Optional[str]:
        return self._refusal("Bash", {"command": command})

    def _refusal(self, tool: str, tool_input: Dict[str, Any]) -> Optional[str]:
        output = self.run("check", tool_name=tool, tool_input=tool_input)
        if not output:
            return None
        decision = json.loads(output)["hookSpecificOutput"]
        assert decision["permissionDecision"] == "deny"
        return decision["permissionDecisionReason"]


@pytest.fixture
def repository(tmp_path: Path) -> Repository:
    path = tmp_path / "work"
    path.mkdir()
    return Repository(path)


def test_two_reviewers_must_approve(repository):
    commit = repository.push("app.py")

    assert "0 approval(s) out of 2" in repository.refusal()
    repository.review(commit, "a1")
    repository.review(commit, "a1")
    assert "1 approval(s) out of 2" in repository.refusal()
    repository.review(commit, "a2")
    assert repository.refusal() is None


def test_new_commit_cancels_the_approvals(repository):
    commit = repository.push("app.py")
    repository.review(commit, "a1")
    repository.review(commit, "a2")

    repository.push("app.py")

    assert "0 approval(s)" in repository.refusal()


def test_requested_changes_cannot_be_outvoted(repository):
    commit = repository.push("app.py")
    repository.review(commit, "a1", "CHANGES REQUESTED")
    repository.review(commit, "a2")
    repository.review(commit, "a3")

    assert "requested changes" in repository.refusal()
    repository.review(commit, "a1")
    assert repository.refusal() is None


def test_light_track_needs_one_review(repository):
    commit = repository.push("app.py", "fix: typo\n\nTrack: Light")

    assert "0 approval(s) out of 1" in repository.refusal()
    repository.review(commit)
    assert repository.refusal() is None


@pytest.mark.parametrize(
    "path, reviewed",
    [
        ("specs/034-x/spec.md", False),
        ("CLAUDE.md", False),
        (".claude/agents/reviewer.md", True),
        ("config.yml", True),
    ],
)
def test_only_documentation_needs_no_review(repository, path, reviewed):
    repository.push(path)

    assert (repository.refusal() is not None) is reviewed


def test_only_a_reviewer_verdict_counts(repository):
    commit = repository.push("app.py", "fix: x\n\nTrack: Light")

    repository.review(commit, agent_type="general-purpose")
    repository.run(
        "record",
        agent_type="reviewer",
        agent_id="a1",
        last_assistant_message="VERDICT: APPROVED",
    )

    assert "0 approval(s)" in repository.refusal()


def test_verdict_given_through_the_handback_tool(repository):
    commit = repository.push("app.py", "fix: x\n\nTrack: Light")

    repository.run(
        "record",
        agent_type="reviewer",
        agent_id="a1",
        tool_name="SubagentHandback",
        tool_input={
            "message": f"**COMMIT:** `{commit}`\n**VERDICT:** APPROVED"
        },
    )

    assert repository.refusal() is None


@pytest.mark.parametrize(
    "command",
    [
        CREATE,
        "cd /x && gh api -X POST 'repos/o/r/pulls' --input body.json",
        "gh api repos/o/r/pulls \\\n  -F body=@pr.md -f head=o:feature",
        "gh pr create --title t --head feature",
        "gh pr create --fill",
        "curl -d @b.json https://api.github.com/repos/o/r/pulls",
    ],
)
def test_ways_to_open_a_pull_request(repository, command):
    repository.push("app.py")

    assert "0 approval(s) out of 2" in repository.refusal(command)


@pytest.mark.parametrize(
    "command",
    [
        "git push -u origin feature",
        "gh api 'repos/o/r/pulls?state=open'",
        "gh api repos/o/r/pulls --jq '.[].number'",
        "gh api -X GET repos/o/r/pulls -f state=open",
        "gh api -X PATCH repos/o/r/pulls/12 -f title=t",
        "gh api repos/o/r/pulls/12/comments -f body=x",
    ],
)
def test_other_commands_are_allowed(repository, command):
    repository.push("app.py")

    assert repository.refusal(command) is None


def test_github_connector(repository):
    repository.push("app.py")

    refusal = repository._refusal(
        "mcp__github__create_pull_request", {"head": "feature"}
    )

    assert "0 approval(s) out of 2" in refusal


def test_unpushed_branch_is_refused(repository):
    repository.commit("app.py")

    assert "refused" in repository.refusal()


def test_unpushed_commit_does_not_count(repository):
    repository.push("app.py")
    local = repository.commit("app.py")
    repository.review(local, "a1")
    repository.review(local, "a2")

    assert "0 approval(s)" in repository.refusal()


def test_reviews_are_shared_with_worktrees(repository, tmp_path):
    commit = repository.push("app.py", "fix: x\n\nTrack: Light")
    worktree = tmp_path / "other"
    repository.git("worktree", "add", "-q", "--detach", str(worktree))
    main_folder, repository.path = repository.path, worktree

    repository.review(commit)
    repository.path = main_folder

    assert repository.refusal() is None
