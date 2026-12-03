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
