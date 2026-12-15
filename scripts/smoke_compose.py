"""End-to-end check of the real container, using only disposable state.

    python scripts/smoke_compose.py [--port 18088] [--output DIR] [--keep]

Builds the image and runs docker-compose.yml under a throwaway project name,
environment file and volume; the repository's own .env is never read. Drives a
browser through setup, import and two projects from one pattern, restarts and then
recreates the container, and checks everything survived and stays private. Needs Docker, `npm ci` in
app/frontend and `npx playwright install chromium`.
"""
import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app/backend/tests"))
from test_stitch_foundation import tiny_pdf  # noqa: E402  (the same original fixture)


def run(*command, check=True, **options):
    result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", **options)
    if check and result.returncode:
        sys.exit(f"$ {' '.join(command)}\n{result.stdout}{result.stderr}\nexit={result.returncode}")
    return result.stdout.strip()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=18088)
    parser.add_argument("--output", type=Path, default=None)
    parser.add_argument("--keep", action="store_true", help="leave the container running")
    options = parser.parse_args()
    work = Path(tempfile.mkdtemp(prefix="stitch-smoke-"))
    output = (options.output or work / "output").resolve()
    output.mkdir(parents=True, exist_ok=True)

    (work / "smoke.env").write_text(f"STITCH_PORT={options.port}\nSTITCH_BIND=127.0.0.1\n", encoding="utf-8")
    (work / "pattern.pdf").write_bytes(tiny_pdf(
        "Round 1: 6 sc in magic ring", "Round 2: 2 sc in each st", "Round 3: sc, inc, repeat", "Border: sc around"))
    # Shell variables would override the file, so drop any that Compose reads.
    clean = {key: value for key, value in os.environ.items()
             if not key.startswith(("STITCH_", "COMPOSE_", "TRUSTED_PROXIES", "ALLOWED_ORIGINS"))}
    project = f"stitch-smoke-{uuid.uuid4().hex[:8]}"
    compose = ["docker", "compose", "--env-file", str(work / "smoke.env"), "-p", project,
               "-f", str(ROOT / "docker-compose.yml")]
    container = f"{project}-app-1"
    evidence = {}

    def inside(script):
        return run("docker", "exec", container, "sh", "-c", script)

    def browser(phase):
        line = run("node", "scripts/smoke-studio-browser.cjs", phase, f"http://127.0.0.1:{options.port}",
                   str(work / "pattern.pdf"), str(output), cwd=ROOT / "app/frontend").splitlines()[-1]
        evidence[phase] = json.loads(line)

    try:
        run(*compose, "up", "-d", "--build", "--wait", env=clean)
        browser("before")
        evidence["effective_ids"] = inside("grep -E '^(Uid|Gid|CapEff|NoNewPrivs):' /proc/1/status").replace("\t", " ").splitlines()
        evidence["process_1"] = inside("tr '\\0' ' ' < /proc/1/cmdline")
        evidence["data_owners"] = inside("find /data -exec stat -c '%u:%g' {} + | sort | uniq -c")
        evidence["data_entries"] = inside("ls -A /data /data/logs").split()
        evidence["writable_outside_data_and_tmp"] = inside("touch /app/probe 2>&1 || true")
        assert evidence["effective_ids"][0].split()[1:] == ["99"] * 4, evidence["effective_ids"]

        run(*compose, "restart", env=clean)
        run(*compose, "up", "-d", "--wait", env=clean)
        started = time.monotonic()
        run(*compose, "stop", env=clean)
        evidence["stop_seconds"] = round(time.monotonic() - started, 2)
        evidence["stop_exit_code"] = int(run("docker", "inspect", "-f", "{{.State.ExitCode}}", container))
        evidence["shutdown_log"] = [line for line in run("docker", "logs", "--tail", "6", container).splitlines() if "INFO" in line]
        assert evidence["stop_seconds"] < 8 and evidence["stop_exit_code"] in (0, 143), evidence
        # Recreate from the image: only the volume may carry state across.
        run(*compose, "rm", "-f", env=clean)
        run(*compose, "up", "-d", "--wait", env=clean)
        browser("after")
        evidence["health"] = run("docker", "inspect", "-f", "{{.State.Health.Status}}", container)
        evidence["integrity_check"] = inside(
            "python -c \"import sqlite3; print(sqlite3.connect('file:/data/recipes.db?mode=ro', uri=True)"
            ".execute('PRAGMA integrity_check').fetchone()[0])\"")
        for name in ("token", "%74oken", "ToKe%6E"):
            inside(f"wget -q -O /dev/null 'http://127.0.0.1:8080/api/recipes?{name}=dummy-credential&probe=1' || true")
        logs = run("docker", "logs", container) + inside("cat /data/logs/*.log")
        assert "disposable-smoke-password" not in logs, "password reached the logs"
        assert "dummy-credential" not in logs, "query credential reached the logs"
        evidence["redacted_log_lines"] = sorted({line.split('"')[1] for line in logs.splitlines() if "probe=1" in line})
        assert len(evidence["redacted_log_lines"]) == 3, evidence["redacted_log_lines"]
        evidence["image_id"] = run("docker", "inspect", "-f", "{{.Image}}", container)
        root_run = subprocess.run(["docker", "run", "--rm", "--user", "0:0", "stitch-studio:local"], capture_output=True, text=True)
        evidence["refuses_root"] = [root_run.returncode, root_run.stderr.strip()]
        assert root_run.returncode == 1
        evidence["result"] = "PASS"
    finally:
        for name in ("session.json", "facts.json"):
            (output / name).unlink(missing_ok=True)
        if not options.keep:
            run(*compose, "down", "-v", "--remove-orphans", check=False, env=clean)
    text = json.dumps(evidence, indent=2)
    (output / "smoke-result.json").write_text(text + "\n", encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
