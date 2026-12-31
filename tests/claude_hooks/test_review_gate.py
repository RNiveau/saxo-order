import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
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
            hook_event_name="SubagentStop",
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
        ("specs/034-créer/contracts/a.yaml", False),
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

    assert "0 approval(s)" in repository.refusal()


def _handback(repository: Repository, message: str) -> str:
    return repository.run(
        "record",
        hook_event_name="PreToolUse",
        agent_type="reviewer",
        agent_id="a1",
        tool_name="SubagentHandback",
        tool_input={"message": message},
    )


def _stop(repository: Repository, message: str, **event: Any) -> str:
    return repository.run(
        "record",
        hook_event_name="SubagentStop",
        agent_type="reviewer",
        agent_id="a1",
        last_assistant_message=message,
        **event,
    )


def test_verdict_given_through_the_handback_tool(repository):
    commit = repository.push("app.py", "fix: x\n\nTrack: Light")

    refused = _handback(repository, "VERDICT: APPROVED (minor only)")
    assert "Verdict not recorded" in refused and "deny" in refused
    assert not _handback(
        repository, f"**COMMIT:** `{commit}`\n**VERDICT:** APPROVED"
    )
    assert not _stop(repository, "Report delivered.")

    assert repository.refusal() is None


def test_reviewer_without_verdict_is_asked_once(repository):
    assert json.loads(_stop(repository, "All good"))["decision"] == "block"
    assert not _stop(repository, "All good", stop_hook_active=True)


def test_unknown_commit_is_asked_once(repository):
    report = "COMMIT: 1234567\nVERDICT: APPROVED"

    assert "unknown" in _handback(repository, report)
    assert "unknown" in _stop(repository, report)
    assert not _stop(repository, report, stop_hook_active=True)


def test_damaged_file_is_replaced(repository):
    commit = repository.push("app.py", "fix: x\n\nTrack: Light")
    (repository.path / ".git" / "claude-reviews.json").write_text("[{")

    repository.review(commit)

    assert repository.refusal() is None


def test_simultaneous_verdicts_are_all_kept(repository):
    commit = repository.push("app.py")

    with ThreadPoolExecutor() as pool:
        list(
            pool.map(
                lambda n: repository.review(commit, f"a{n}"),
                range(8),
            )
        )

    reviews = repository.path / ".git" / "claude-reviews.json"
    assert len(json.loads(reviews.read_text())) == 8


@pytest.mark.parametrize(
    "command",
    [
        CREATE,
        "gh api repos/o/r/pulls \\\n  -F body=@pr.md -f head=o:feature",
        "gh api -H 'Accept: application/json' repos/o/r/pulls -f head=feature",
        "gh api repos/$REPO/pulls --method=POST -f head=feature",
        "gh api -X GET repos/o/r/pulls; gh api repos/o/r/pulls -fhead=feature",
        "cat > b.md <<'E'\nIt's done\nE\n" + CREATE,
        "URL=$(gh pr create --fill --head feature)",
        "gh -R o/r pr create --body 'a head=main b' --head=feature",
        "GH_TOKEN=x gh pr create --title t -H feature",
        'URL="$(gh pr create --fill --head feature)"; echo "$URL"',
        'URL="$(' + CREATE + ')"; echo "$URL"',
        'echo "PR: $(gh pr create --fill --head feature)"',
        "URL=`gh pr create --fill --head feature`",
        'echo "PR: `gh pr create --fill --head feature`"',
        "# it's ready\n" + CREATE,
        'gh pr create --head feature --body "Uses \\`x\\`: it doesn\'t"',
        CREATE + ' -f body="Uses \\`x\\`: it doesn\'t block"',
        'gh pr create --head feature --body "Run \\`git push\\` first"',
        'gh pr create --head feature --body "costs \\$(5) it\'s"',
    ],
)
@pytest.mark.parametrize("current_branch", ["main", "feature"])
def test_ways_to_open_a_pull_request(repository, command, current_branch):
    commit = repository.push("app.py")
    repository.git("checkout", "-q", current_branch)

    assert "0 approval(s) out of 2" in repository.refusal(command)
    repository.review(commit, "a1")
    repository.review(commit, "a2")
    assert repository.refusal(command) is None


@pytest.mark.parametrize(
    "command",
    [
        "gh pr create --fill",
        "gh api repos/o/r/pulls --input body.json",
        "curl -d @b.json https://api.github.com/repos/o/r/pulls",
        "curl -d@b.json https://api.github.com/repos/o/r/pulls",
        "gh api repos/o/r/pulls -f head=$BRANCH",
        "gh api graphql -f query='mutation { createPullRequest(input: 1) }'",
        "git push origin feature && " + CREATE,
        "gh pr create --head feature --title 'a",
    ],
)
def test_unclear_ways_are_always_refused(repository, command):
    commit = repository.push("app.py")
    repository.review(commit, "a1")
    repository.review(commit, "a2")

    assert "alone" in repository.refusal(command)


@pytest.mark.parametrize(
    "command",
    [
        "git push -u origin feature",
        "gh api 'repos/o/r/pulls?state=open'",
        "gh api repos/o/r/pulls --jq '.[].number' | cut -d, -f1",
        "gh api repos/o/r/pulls | grep -F feature",
        "gh api -X GET repos/o/r/pulls -f state=open",
        "gh api -X PATCH repos/o/r/pulls/12 -f title=t",
        "gh api repos/o/r/pulls/12/comments -f body=x",
        "curl -fsS https://api.github.com/repos/o/r/pulls",
        "git commit -m 'docs: explain gh pr create'",
        "git commit -F - <<'E'\nIt's gh pr create\nE",
        "grep -rn 'gh pr create' .claude",
        "gh pr create --help",
        "echo it's",
        "git commit -m 'use `gh pr create` or $(gh pr create)'",
        "gh api repos/o/r/issues/1/comments -f body='createPullRequest'",
        "# it's a read\ngh api repos/o/r/pulls --jq .",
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
    assert (
        repository._refusal("mcp__github__create_pull_request_review", {})
        is None
    )


def test_unpushed_branch_is_refused(repository):
    repository.commit("app.py")

    assert "refused" in repository.refusal()


def test_unpushed_commit_is_refused(repository):
    commit = repository.push("app.py")
    repository.review(commit, "a1")
    repository.review(commit, "a2")
    repository.commit("app.py")

    assert "not pushed" in repository.refusal()


def test_branch_without_change_is_refused(repository):
    repository.git("push", "-q", "origin", "feature")

    assert "changes nothing" in repository.refusal()


def test_reviews_are_shared_with_worktrees(repository, tmp_path):
    commit = repository.push("app.py", "fix: x\n\nTrack: Light")
    worktree = tmp_path / "other"
    repository.git("worktree", "add", "-q", "--detach", str(worktree))
    main_folder, repository.path = repository.path, worktree

    repository.review(commit)
    repository.path = main_folder

    assert repository.refusal() is None
