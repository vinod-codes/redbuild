# 🔴 redbuild — "why is my build red?"

**A CI failure explainer for beginners.** Paste a failed build log and get a plain-English diagnosis plus the exact command to fix it — in seconds, with no jargon and no guesswork.

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![Python 3.8+](https://img.shields.io/badge/Python-3.8%2B-blue.svg)](https://www.python.org/)
[![Tests: 12 passing](https://img.shields.io/badge/tests-12%20passing-brightgreen.svg)](#testing)

```
$ python3 redbuild.py samples/pytest-failure.log
redbuild: A test failed (pytest)
Category: Tests
Failing location: tests/test_auth.py:42
Evidence: tests/test_auth.py:42: AssertionError

What happened:
At least one test failed. The failing test is named in the log (file, test function,
and usually the exact assert line). The build is red because the code under test
does not do what the test expects — either the code has a bug or the test's
expectation is out of date.

How to fix it:
Run just the failing test locally with -v to see the full failure, read the assert
that failed, then fix the code (or the test, if the expectation is wrong).
Fix command: pytest <test-file>::<test-name> -v
```

## What it is

A first CI failure looks like this:

```
executor failed running [/bin/sh -c pip install -r requirements.txt]: exit code: 1
```

The log is long, the real error is buried, and the fix is never stated. New developers lose hours on failures with a one-line fix — a missing secret, a taken port, a Terraform typo. Log viewers just show the log again. redbuild explains it.

redbuild is a **rule-based parser** (regex patterns — no LLM, no AI, no network). Paste a log and it returns what happened in plain English, the exact line that gave it away, the failing detail, and how to fix it — steps plus the exact fix command.

If the log matches nothing, redbuild says **"Not recognised"** and exits with code 2 instead of inventing a diagnosis. It never guesses.

## Quick start

```bash
# Diagnose a log file
python3 redbuild.py samples/pytest-failure.log

# Or use the web UI
python3 redbuild.py --web --port 8104
# open http://localhost:8104

# See all 12 patterns
python3 redbuild.py --list-patterns
```

Python 3.8+, stdlib only — nothing to install. Logs can also be piped in: `cat build.log | python3 redbuild.py`.

## Features

| Feature | What it does |
|---|---|
| 12 failure patterns | Disk full, Docker, npm/pip, Terraform, pytest, env vars, permissions, ports, modules |
| Plain-English diagnosis | What happened, the evidence line, the failing detail |
| Exact fix command | The command to run, not just advice |
| Honest "Not recognised" | Unknown logs: no diagnosis, exit code 2, never a guess |
| Root cause over wrapper | Disk-full inside a Docker build is diagnosed as disk-full |
| Web UI + JSON API | Paste a log in the browser, or `POST /api/diagnose` |
| Exit codes | 0 = recognised, 2 = not recognised, 1 = usage/file error |

## Example output

Twelve realistic sample logs live in `samples/`, shaped like real GitHub Actions / Docker / pytest / Terraform output. All diagnosed correctly — verified live, 3 Dec 2026 (12/12):

| Sample log | Diagnosis redbuild gave |
|---|---|
| `npm-dependency-failure.log` | npm dependency conflict (ERESOLVE) |
| `pip-install-failure.log` | pip could not install a package |
| `docker-build-failure.log` | Docker build failed at a build step |
| `terraform-init-failure.log` | Terraform is not initialised / provider install failed |
| `terraform-plan-error.log` | Terraform configuration error — main.tf line 14 |
| `pytest-failure.log` | A test failed (pytest) — tests/test_auth.py:42 |
| `missing-env-var.log` | Missing environment variable — DATABASE_URL |
| `permission-denied.log` | Permission denied |
| `disk-full.log` | Disk full (no space left on device) |
| `port-in-use.log` | Port already in use — port 8000 |
| `module-not-found.log` | Python module not installed — requests |
| `command-not-found.log` | Command not found — yarn |

The web UI returns the same diagnosis as the CLI (verified live: the pytest sample gives "A test failed (pytest), tests/test_auth.py:42" in both; `POST /api/diagnose` returns `"recognised": true, "pattern_id": "pytest-failure"`).

## Tech stack

| Layer | Technology | Why |
|---|---|---|
| Language | Python 3.8+ | Standard library only — `argparse`, `re`, `http.server` |
| Parser | Regex patterns | Most specific first |
| Web UI | `http.server` in the same script | One file, no framework, no dependencies |
| Tests | `unittest` (stdlib) | No test dependencies |

## Project structure

```
redbuild/
├── redbuild.py            # the whole app: parser, CLI, web UI (stdlib only)
├── samples/               # 12 labelled sample failed logs
├── tests/
│   └── test_redbuild.py   # 12 tests (unittest, stdlib only)
└── README.md              # this file
```

## Testing

```bash
python3 -m unittest discover -s tests -v
```

12 tests, all passing, verified 3 Dec 2026 (also 12 passed under pytest): every sample log diagnosed to its pattern, detail extraction, unknown/empty logs never guessed, root-cause-over-wrapper ordering, and CLI exit codes.

## Limits

- **Rule-based, not AI:** only the 12 patterns in its library are recognised. Anything else gets an honest "not recognised", never a plausible-sounding guess.
- **It reads the log you paste.** If the log is truncated before the real error line, or the error is in a step whose output was not included, it cannot diagnose it.
- **It does not run your build or apply fixes** — it tells you the command; you run it. It never touches your repo, CI, or secrets.
- **Fix commands are starting points.** `--legacy-peer-deps` unblocks an npm install but papers over a real version conflict; the real fix is to pin agreeing versions. redbuild says so in its own output.
- **English-language logs only**, and patterns are tuned to the common phrasing of npm, pip, Docker, Terraform, pytest, and POSIX shells. A tool that words the same failure differently will not match.
- **Runs locally only.** Not deployed anywhere.

## Contributing

Personal project by Vinod Guruswamy — issues welcome. Next step: grow the pattern library from real failures, with community-contributed patterns the way lint rules are contributed.

## License

MIT — see [LICENSE](LICENSE).
