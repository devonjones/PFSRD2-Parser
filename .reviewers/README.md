# Reviewer roster notes (orchestrator only)

This file is never shown to reviewers. Anything a reviewer needs lives in its own file.

1. **Project.** PFSRD2-Parser: Python HTML to JSON parsers on BeautifulSoup, with a deliberate fail-fast ("strategic fragility") design. Shared helpers live in `universal/`; parsers in `pfsrd2/`; entry points are extensionless Python scripts and `*.sh` runners in `bin/`.
2. **Roster.** The starters `code-reviewer`, `pr-test-analyzer`, `type-design-analyzer`, plus the project reviewers. A reviewer runs only if its file is in this directory.
3. **Dropped defaults.** `silent-failure-hunter` is covered by `error-handling-reviewer` and `strategic-fragility-reviewer`; `comment-analyzer` by `clarity-reviewer`; `code-simplifier` by `complexity-reviewer` and `dead-code-reviewer`.
4. **Ownership split.** `strategic-fragility-reviewer` owns exception swallowing and defensive defaults in `pfsrd2/` and `universal/`; `error-handling-reviewer` covers everything else (`bin/`, tests helpers). `concurrency-reviewer` owns thread/task lifecycle; `resource-leak-reviewer` owns handles, connections and caches. The Do NOT lists encode this.
5. **Acknowledged overlap.** `test-coverage-reviewer` and `pr-test-analyzer` overlap on purpose (config.json): hard coverage rules versus criticality-scored gaps. `overlap_acknowledged` takes one partner per key; use Do NOT carve-outs for any other overlap.
6. **CI facts the specs rely on** (`.github/workflows/lint.yml`, `pyproject.toml`): black, `ruff check` (E, W, F, I, UP, B, C4, SIM; E722, SIM102, SIM108, SIM115, B011 ignored on purpose; `bin/` excluded), JSON schema formatting check, `pytest tests/`. There is no mypy, pyright, bandit, vulture, C901 or coverage run, so reviewers do not assume them.
7. **Existing code is not a baseline for findings.** Existing code already breaks the C901, indented-import and defensive-`.get()` floors. Specs scope findings to added or changed lines; untouched offenders are P3 at most.
8. **Severity.** Each reviewer states its own P1/P2/P3 defaults. P1 blocks and is not deferrable; P2/P3 may be deferred with a beads ticket. Starters keep their Critical/High scale and Output format (tracked upstream).
9. **Data repo.** `pfsrd2-data` and `pfsrd2-web` are separate repos; this roster reviews `PFSRD2-Parser` only.
10. **Fast-iteration seed files** (`bin/errors.pf2.<type>`) and the parser-run protocol are developer workflow in CLAUDE.md, not review rules.

## Running a review round

These rules override the `pr-review-loop` skill where the two differ.

1. **Roster.** In every round, dispatch each reviewer whose `Spawn when:` line matches the whole PR diff (`git diff origin/main...HEAD`), not only the reviewers that found something. Match again before each round: a fix can add a trigger. When unsure, dispatch. HTML-only changes live in `pfsrd2-web` and skip the roster.
2. **Clean round.** Every matching reviewer was dispatched, read the whole diff and reported, nothing changed afterwards, and no P1 or P2 is still open. Any change, even for a P3, means another round. Fix a P3, or file a ticket for it. A missing test for the PR's own code is fixed, never ticketed.
3. **Brief.** Give each reviewer one file with its own spec, its earlier comments, the whole diff, and a copy of rules 4 and 5, since reviewers don't see this file. Split it into files of under 20,000 characters each, so one read shows a whole file.
4. **Caps on ares.** Run every script, mutation and single test file with the `pfsrd2` pyenv Python inside `systemd-run --user --scope -q -p MemoryMax=2G -p MemorySwapMax=0 -p CPUQuota=100% timeout 120`. Point `TMPDIR` and `PYTEST_DEBUG_TEMPROOT` at a folder under `~/.cache` and remove it afterwards. An uncapped probe has frozen the machine.
5. **Copies.** Reviewers never change the PR's worktree. They mutate copies under `~/.cache`. A script run from a copy can import the main checkout instead, so print the module's `__file__` before trusting a result.
6. **Full suite.** Run it on the final code, with these limits in place of rule 4's: under `flock ~/.cache/ares.lock`, with `MemoryMax=6G`, `CPUQuota=400%`, one BLAS thread and no 120 s timeout. Set `PFSRD2_OLLAMA_URL` to the full address of a model server that answers, ending in `/api/generate`. Without one, the LLM tests are skipped without failing, so give the passed and skipped counts in the round report and explain any jump in skips.
7. **Report.** Post one PR comment per round, clean rounds included: who was dispatched, who reported, who was skipped and why, each finding and how it was settled, and CI from `gh pr checks` read just before posting.
8. **Data checks go stale.** If a fix changes code that someone had already checked against real data, name that check in the merge request. Whoever made it runs it again on the final commit before the merge.
9. **Merging.** The PM merges. A clean round leads to a merge request, not a merge.
10. **Rebase** only for a conflict, not because `main` moved.
11. **Gemini reviewer.** `config.json` runs `code-reviewer` on Gemini through Antigravity, with Claude as the fallback. Devon allowed this on 2027-01-02, for any reviewer here: "any public repo can use gemini for any reviewers it wishes". What it reads goes to Google, and it runs on the host, where it, and any PR code it runs, can read and write the home folder.
    - Use it only on PRs that Devon or their Claudes wrote. On any other PR, such as a dependency bot's, run `code-reviewer` as a Claude Task.
    - Never give it book text, a PDF or a path to either. If a review needs one, use Claude.
    - It gets its brief from the skill's `pi-review.sh`, not from rule 3, so it doesn't see rules 4 and 5. Cap the whole run instead: in the recorder Task's prompt, start `pi-review.sh` inside `systemd-run --user --scope -q -p MemoryMax=2G -p MemorySwapMax=0 -p CPUQuota=100%`, with `TMPDIR` in a folder under `~/.cache`. If a finding rests on code it ran, repeat that run as rule 5 says: its copy may have imported the main checkout.
    - In the round report, say which model ran and which of its findings were real, so Gemini can be compared with Claude.
