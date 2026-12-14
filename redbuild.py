#!/usr/bin/env python3
"""redbuild — "why is my build red?" A rule-based CI failure explainer.

Paste a failed CI log (GitHub Actions, Jenkins, Docker build, pytest,
npm, Terraform) and get a plain-English diagnosis plus the exact fix
command. No LLM, no network, no third-party dependencies: the parser is
a small library of regex patterns matched against the log text.

Usage:
    python3 redbuild.py samples/pytest-failure.log
    cat build.log | python3 redbuild.py
    python3 redbuild.py --list-patterns
    python3 redbuild.py --web [--port 8104]

Exit codes: 0 = log recognised (or patterns listed), 2 = log not
recognised, 1 = usage / file error.
"""

import argparse
import html
import json
import re
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs

__version__ = "1.0.0"
DEFAULT_PORT = 8104


def _pattern(pattern_id, title, category, regex, diagnosis, fix, fix_command):
    return {
        "id": pattern_id,
        "title": title,
        "category": category,
        "regex": re.compile(regex, re.IGNORECASE | re.MULTILINE),
        "diagnosis": diagnosis,
        "fix": fix,
        "fix_command": fix_command,
    }


# ---------------------------------------------------------------- patterns
# Order matters: the most specific patterns are checked first.
PATTERNS = [
    _pattern(
        "disk-full",
        "Disk full (no space left on device)",
        "Resources",
        r"No space left on device|ENOSPC",
        "The machine running the build ran out of disk space. Builds "
        "fail at random steps once the disk is full — usually while "
        "writing a file, a cache, or a Docker layer — so the failing "
        "step is a symptom, not the cause.",
        "Free space first: check usage, then remove what you do not "
        "need (old Docker images/containers, build caches, node_modules "
        "in old checkouts). Then re-run the build.",
        "df -h && docker system prune -af",
    ),
    _pattern(
        "docker-build-failure",
        "Docker build failed at a build step",
        "Docker",
        r"failed to solve|executor failed running|ERROR \[.+?\]|"
        r"failed to compute cache key|docker: .*(?:failed|error)",
        "Docker failed while running one step of your Dockerfile (or "
        "while finding a file to COPY). The step named in the log is the "
        "one that broke — everything before it was fine and is cached.",
        "Read the failing step in the log, reproduce that single command "
        "locally, fix it, then rebuild. Use --no-cache only if you "
        "suspect a stale layer; it does not fix a broken command.",
        "docker build --no-cache -t <image-name> .",
    ),
    _pattern(
        "npm-dependency-conflict",
        "npm dependency conflict (ERESOLVE)",
        "Dependency install",
        r"npm ERR! code ERESOLVE|npm ERR! Could not resolve dependency",
        "npm stopped because two packages want different versions of the "
        "same dependency, and npm cannot pick one that satisfies both. "
        "Nothing was installed.",
        "Open the conflicting versions named in the log, pin them to "
        "versions that agree, or — as a quick unblock only — retry with "
        "--legacy-peer-deps, which tells npm to ignore the peer-version "
        "conflict the way older npm did.",
        "npm install --legacy-peer-deps",
    ),
    _pattern(
        "pip-install-failure",
        "pip could not install a package",
        "Dependency install",
        r"ERROR: Could not find a version that satisfies the requirement|"
        r"ERROR: Failed building wheel for|ERROR: No matching distribution found",
        "pip could not find or build the package version your "
        "requirements ask for. Usually the version does not exist for "
        "your Python version, the package name is misspelled, or a "
        "package needs a compiler / system library that is missing.",
        "Check the exact package name and version on PyPI, make sure it "
        "supports your Python version, then install it explicitly. If "
        "it is a build failure, install the system build tools first.",
        "pip install <package-name>==<version>",
    ),
    _pattern(
        "terraform-init-failure",
        "Terraform is not initialised / provider install failed",
        "Terraform",
        r"Terraform has not been successfully initialized|"
        r"Error: Failed to install provider|"
        r"Error: Failed to query available provider packages",
        "Terraform has not downloaded the provider plugins (or the "
        "backend) it needs, so it refuses to run any other command. "
        "This happens on a fresh checkout, after deleting .terraform, "
        "or when the provider version in your config cannot be found.",
        "Run terraform init in the same directory as your .tf files. If "
        "it still fails, check the provider name and version constraint "
        "and that the machine can reach the Terraform registry.",
        "terraform init",
    ),
    _pattern(
        "terraform-plan-error",
        "Terraform configuration error",
        "Terraform",
        r"Error: (?:Invalid (?:resource|argument|value|block definition)|"
        r"Unsupported argument|Missing required argument|"
        r"Reference to undeclared resource|Invalid function argument)",
        "Terraform understood your files but found a mistake in the "
        "configuration itself — a wrong argument name, a missing "
        "required argument, or a reference to a resource that does not "
        "exist. Terraform names the file and line in the error.",
        "Open the file and line Terraform points to, fix the argument "
        "or reference it names, then validate before planning again.",
        "terraform validate && terraform plan",
    ),
    _pattern(
        "pytest-failure",
        "A test failed (pytest)",
        "Tests",
        r"FAILED\s+\S+\.py::\S+|"
        r"AssertionError|"
        r"FAILED .+ - (?:AssertionError|KeyError|TypeError|ValueError)",
        "At least one test failed. The failing test is named in the log "
        "(file, test function, and usually the exact assert line). The "
        "build is red because the code under test does not do what the "
        "test expects — either the code has a bug or the test's "
        "expectation is out of date.",
        "Run just the failing test locally with -v to see the full "
        "failure, read the assert that failed, then fix the code (or "
        "the test, if the expectation is wrong).",
        "pytest <test-file>::<test-name> -v",
    ),
    _pattern(
        "missing-env-var",
        "Missing environment variable",
        "Configuration",
        r"KeyError: '([A-Z_][A-Z0-9_]*)'|"
        r"(?:required )?environment variable .*?(?:not set|is not set|undefined|missing)|"
        r"\$[A-Z_][A-Z0-9_]*: unbound variable|"
        r"environ\[.([A-Z_][A-Z0-9_]*).\]",
        "Your code (or a tool in the pipeline) tried to read an "
        "environment variable that was never set in this run. The build "
        "did not fail because of your code logic — it failed because a "
        "secret or setting (API key, database URL, token) is missing "
        "from the CI environment.",
        "Set the variable in your CI settings (GitHub Actions secrets / "
        "variables, Jenkins credentials, or your .env file locally) and "
        "re-run. Never paste the real secret value into a log or a "
        "chat message.",
        "export <VARIABLE_NAME>=<value>",
    ),
    _pattern(
        "permission-denied",
        "Permission denied",
        "Permissions",
        r"Permission denied|EACCES: permission denied|"
        r"Operation not permitted",
        "The build tried to read, write, or execute a file (or open a "
        "port below 1024) that the user running the build is not "
        "allowed to touch. Common causes: a script without the execute "
        "bit, files owned by another user, or a read-only checkout.",
        "Give the file execute permission (chmod +x), or fix ownership "
        "with chown. Do not reach for sudo / running as root first — "
        "fix the permission on the file that actually needs it.",
        "chmod +x <script-name>",
    ),
    _pattern(
        "port-in-use",
        "Port already in use",
        "Resources",
        r"Address already in use|EADDRINUSE|"
        r"port \d+ is already (?:in use|allocated)|"
        r"Bind for .* failed: port is already allocated",
        "Something is already listening on the port your app (or test "
        "server) tried to use — usually a previous run of the same app "
        "that never stopped, or another service on the same port.",
        "Find what owns the port and stop it, or start your app on a "
        "different port. In CI, make sure a previous step did not leave "
        "a server running.",
        "lsof -i :<port>   # then: kill <PID>",
    ),
    _pattern(
        "module-not-found",
        "Python module not installed (ModuleNotFoundError)",
        "Dependency install",
        r"ModuleNotFoundError: No module named '([\w\.]+)'",
        "Python cannot find a module your code imports. The package is "
        "not installed in the environment running the code — often "
        "because the CI job installed requirements into a different "
        "Python, or the step that installs them never ran.",
        "Install the missing package into the same Python that runs the "
        "code, and make sure your requirements file lists it.",
        "pip install <missing-module>",
    ),
    _pattern(
        "command-not-found",
        "Command not found",
        "Environment",
        r"(?:bash|zsh|sh): ([\w\-\.]+): command not found|"
        r"command not found: ([\w\-\.]+)|"
        r"'([\w\-\.]+)' is not recognized as an internal or external command",
        "The shell tried to run a program that is not installed (or not "
        "on PATH) in this environment. The build machine does not have "
        "that tool — it is not a bug in your code.",
        "Install the tool in the CI environment (apt/brew/choco, or a "
        "setup action such as setup-python / setup-node), or fix the "
        "PATH / spelling of the command.",
        "sudo apt-get install <tool-name>   # or: brew install <tool-name>",
    ),
]


def _extract_detail(log_text, pattern_id):
    """Pull a useful detail (file:line, variable name, port) from the log."""
    detail = None
    if pattern_id == "pytest-failure":
        m = re.search(r"(\S+\.py):(\d+)", log_text)
        if m:
            detail = "Failing location: %s:%s" % (m.group(1), m.group(2))
        else:
            m = re.search(r"FAILED\s+(\S+\.py::\S+)", log_text)
            if m:
                detail = "Failing test: %s" % m.group(1)
    elif pattern_id == "missing-env-var":
        m = re.search(r"KeyError: '([A-Z_][A-Z0-9_]*)'", log_text)
        if not m:
            m = re.search(r"environ\[.([A-Z_][A-Z0-9_]*).\]", log_text)
        if m:
            detail = "Missing variable: %s" % m.group(1)
    elif pattern_id == "port-in-use":
        m = re.search(r"port (\d+)", log_text, re.IGNORECASE)
        if not m:
            m = re.search(r":(\d+)", log_text)
        if m:
            detail = "Port: %s" % m.group(1)
    elif pattern_id == "module-not-found":
        m = re.search(r"No module named '([\w\.]+)'", log_text)
        if m:
            detail = "Missing module: %s" % m.group(1)
    elif pattern_id == "command-not-found":
        m = re.search(r"command not found: ([\w\-\.]+)", log_text)
        if not m:
            m = re.search(r": ([\w\-\.]+): command not found", log_text)
        if m:
            detail = "Missing command: %s" % m.group(1)
    elif pattern_id == "docker-build-failure":
        m = re.search(r"ERROR \[([^\]]+)\]", log_text)
        if m:
            detail = "Failing Docker stage: %s" % m.group(1)
    elif pattern_id == "terraform-plan-error":
        m = re.search(r"on (\S+\.tf) line (\d+)", log_text)
        if m:
            detail = "Location: %s line %s" % (m.group(1), m.group(2))
    return detail


def explain(log_text):
    """Diagnose a CI log. Returns a dict; 'recognised' is False when
    no pattern in the library matches — redbuild never guesses."""
    if not log_text or not log_text.strip():
        return {
            "recognised": False,
            "pattern_id": None,
            "title": "Empty log",
            "category": None,
            "diagnosis": "No log text was provided, so there is nothing to diagnose.",
            "fix": "Paste the failed build log and try again.",
            "fix_command": None,
            "evidence": None,
            "detail": None,
        }
    for pattern in PATTERNS:
        match = pattern["regex"].search(log_text)
        if match:
            # The first line that matched, as evidence for the user.
            evidence = None
            for line in log_text.splitlines():
                if pattern["regex"].search(line):
                    evidence = line.strip()
                    break
            return {
                "recognised": True,
                "pattern_id": pattern["id"],
                "title": pattern["title"],
                "category": pattern["category"],
                "diagnosis": pattern["diagnosis"],
                "fix": pattern["fix"],
                "fix_command": pattern["fix_command"],
                "evidence": evidence,
                "detail": _extract_detail(log_text, pattern["id"]),
            }
    return {
        "recognised": False,
        "pattern_id": None,
        "title": "Not recognised",
        "category": None,
        "diagnosis": (
            "This log does not match any failure pattern in redbuild's "
            "library, so redbuild cannot diagnose it — and it will not guess. "
            "The failure may be a pattern the library does not cover yet, "
            "or the log may be truncated before the real error line."
        ),
        "fix": (
            "1) Scroll to the end of the log and look for the first line "
            "containing 'Error', 'error', 'FAILED', or 'failed'.\n"
            "2) Search that exact error message online.\n"
            "3) Check the obvious causes first: a recent change in the "
            "last commit, a missing secret/variable, or a service that "
            "is down."
        ),
        "fix_command": None,
        "evidence": None,
        "detail": None,
    }


def format_text(result):
    """Plain-text rendering of a diagnosis (CLI output)."""
    lines = []
    if result["recognised"]:
        lines.append("redbuild: %s" % result["title"])
        lines.append("Category: %s" % result["category"])
        if result.get("detail"):
            lines.append(result["detail"])
        if result.get("evidence"):
            lines.append("Evidence: %s" % result["evidence"])
        lines.append("")
        lines.append("What happened:")
        lines.append(result["diagnosis"])
        lines.append("")
        lines.append("How to fix it:")
        lines.append(result["fix"])
        lines.append("Fix command: %s" % result["fix_command"])
    else:
        lines.append("redbuild: %s" % result["title"])
        lines.append("")
        lines.append(result["diagnosis"])
        lines.append("")
        lines.append("What to try next:")
        lines.append(result["fix"])
    return "\n".join(lines) + "\n"


# ------------------------------------------------------------------- web UI
PAGE_TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head><meta charset="utf-8"><title>redbuild — why is my build red?</title>
<style>
body{{font-family:system-ui,sans-serif;max-width:760px;margin:2em auto;padding:0 1em;color:#1a1a1a}}
h1{{font-size:1.6em}} textarea{{width:100%;height:220px;font-family:monospace}}
button{{padding:.6em 1.2em;font-size:1em;cursor:pointer}}
.result{{border:1px solid #999;border-left:5px solid {colour};padding:1em;margin-top:1em;background:#f7f7f7}}
code{{background:#eee;padding:0 .3em}} pre{{white-space:pre-wrap;background:#222;color:#eee;padding:1em;overflow-x:auto}}
.small{{color:#555;font-size:.9em}}
</style></head>
<body>
<h1>&#128308; redbuild — why is my build red?</h1>
<p>Paste a failed CI log (GitHub Actions, Jenkins, Docker, pytest, npm, Terraform)
and get a plain-English diagnosis plus the exact fix command. Rule-based — no AI,
no data leaves your machine.</p>
<form method="post" action="/diagnose">
<textarea name="log" placeholder="Paste your failed build log here...">{log}</textarea><br><br>
<button type="submit">Explain this failure</button>
</form>
{result}
<p class="small">redbuild {version} — rule-based parser, {n_patterns} failure patterns.
Unknown logs get an honest "not recognised" answer, never a guess.</p>
</body></html>"""

RESULT_TEMPLATE = """<div class="result">
<h2>{title}</h2>
{detail}
{evidence}
<p>{diagnosis}</p>
<p><strong>How to fix it:</strong> {fix}</p>
{fix_command}
</div>"""


def _render_result(result):
    if result["recognised"]:
        colour = "#c0392b"
        detail = "<p><strong>%s</strong></p>" % html.escape(result["detail"]) if result.get("detail") else ""
        evidence = (
            "<p>Evidence: <code>%s</code></p>" % html.escape(result["evidence"])
            if result.get("evidence")
            else ""
        )
        fix_command = (
            "<p>Fix command: <code>%s</code></p>" % html.escape(result["fix_command"])
            if result.get("fix_command")
            else ""
        )
        return RESULT_TEMPLATE.format(
            title=html.escape(result["title"]),
            detail=detail,
            evidence=evidence,
            diagnosis=html.escape(result["diagnosis"]),
            fix=html.escape(result["fix"]),
            fix_command=fix_command,
        )
    colour = "#888"
    return RESULT_TEMPLATE.format(
        title=html.escape(result["title"]),
        detail="",
        evidence="",
        diagnosis=html.escape(result["diagnosis"]),
        fix=html.escape(result["fix"]),
        fix_command="",
    )


def _page(log="", result=None):
    colour = "#c0392b" if (result and result["recognised"]) else "#888"
    return PAGE_TEMPLATE.format(
        colour=colour,
        log=html.escape(log),
        result=_render_result(result) if result else "",
        version=__version__,
        n_patterns=len(PATTERNS),
    )


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):  # keep the demo output quiet
        pass

    def _send(self, body, status=200, content_type="text/html; charset=utf-8"):
        data = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            self._send(_page())
        elif self.path == "/api/patterns":
            self._send(
                json.dumps(
                    [{"id": p["id"], "title": p["title"], "category": p["category"]}
                     for p in PATTERNS],
                    indent=2,
                ),
                content_type="application/json",
            )
        else:
            self._send("<h1>404</h1><p>Try <a href='/'>/</a>.</p>", status=404)

    def do_POST(self):
        if self.path == "/diagnose":
            length = int(self.headers.get("Content-Length", 0))
            fields = parse_qs(self.rfile.read(length).decode("utf-8", "replace"))
            log_text = fields.get("log", [""])[0]
            self._send(_page(log=log_text, result=explain(log_text)))
        elif self.path == "/api/diagnose":
            length = int(self.headers.get("Content-Length", 0))
            try:
                payload = json.loads(self.rfile.read(length).decode("utf-8", "replace"))
                log_text = payload.get("log", "")
            except (ValueError, UnicodeDecodeError):
                log_text = ""
            self._send(json.dumps(explain(log_text), indent=2),
                       content_type="application/json")
        else:
            self._send("<h1>404</h1>", status=404)


def serve(port):
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print("redbuild web UI: http://127.0.0.1:%d/  (Ctrl-C to stop)" % port)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


# ---------------------------------------------------------------------- CLI
def main(argv=None):
    parser = argparse.ArgumentParser(
        description="redbuild — explain why a CI build is red."
    )
    parser.add_argument("logfile", nargs="?",
                        help="path to a failed build log (default: read stdin)")
    parser.add_argument("--list-patterns", action="store_true",
                        help="list the failure patterns redbuild recognises")
    parser.add_argument("--web", action="store_true",
                        help="start the web UI instead of the CLI")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT,
                        help="web UI port (default %(default)s)")
    parser.add_argument("--json", action="store_true",
                        help="output the diagnosis as JSON")
    args = parser.parse_args(argv)

    if args.list_patterns:
        for p in PATTERNS:
            print("%-28s %s — %s" % (p["id"], p["category"], p["title"]))
        print("\n%d patterns." % len(PATTERNS))
        return 0

    if args.web:
        serve(args.port)
        return 0

    if args.logfile:
        try:
            with open(args.logfile, "r", encoding="utf-8", errors="replace") as f:
                log_text = f.read()
        except OSError as exc:
            print("redbuild: cannot read %s: %s" % (args.logfile, exc), file=sys.stderr)
            return 1
    else:
        if sys.stdin.isatty():
            parser.print_help()
            return 1
        log_text = sys.stdin.read()

    result = explain(log_text)
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print(format_text(result), end="")
    return 0 if result["recognised"] else 2


if __name__ == "__main__":
    sys.exit(main())
