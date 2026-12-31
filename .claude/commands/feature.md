---
description: Run the whole development flow for a change, from the spec to the pull request.
---

## User Input

```text
$ARGUMENTS
```

Follow the "Development Flow" of `CLAUDE.md` for this need, in order. Never skip a step nor start the next one early.

1. **Frame**: read the code involved, choose the track and say which one. Ask only the questions whose answer changes the result.
2. **Spec**: on the Light track, give a short plan in the conversation. Otherwise write the spec and open its own pull request. Then stop until the user validates it.
3. **Implement**: before adding an enum, a constant, a label table, a class or a helper, search the repository for an equivalent and reuse it. When a copy cannot be avoided, say why. When both must match, add a test that keeps them in step or, where no test is possible, a comment that names the source. Write the code and its tests, run every check of the CI, then commit and push the branch. On the Light track, one commit message must end with the trailer `Track: Light`.
4. **First review**: start a `reviewer` agent with the commit, its base and the spec path (or the plan). Fix what it reports, commit, and ask the same agent to review the new commit, until it approves.
5. **Second review** (not on the Light track): start a new `reviewer` agent. Give it the same inputs and nothing else: not that a review took place, nor what it found. If it requests changes, fix them, then have the new commit approved by two reviewers, at least one of them new.
6. **Pull request**: open it, in a command of its own that names the branch, with a short summary of the reviews: what they found, what was fixed, what was left and why.

When you disagree with a finding, explain why to the reviewer that made it and let it decide. After three rounds without an approval, stop and ask the user.

Give the user a short status at each step, and the findings that matter in plain words.
