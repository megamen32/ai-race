#!/usr/bin/env python3
"""Keep the authorized v11 task moving in the existing Codex session.

This is process orchestration, not a scientific solver or a scientific gate.
It inherits the installed Codex account, model, permissions and proxy settings.
"""
from __future__ import annotations

import argparse
import datetime as dt
import fcntl
import hashlib
import json
import os
from pathlib import Path
import selectors
import signal
import subprocess
import sys
import time

STOP = False
COMPUTE_UNIT = "ai-race-v11-compute.service"


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat()


def read_json(path, default=None):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return default


def write_json(path, value):
    temp = path.with_name(path.name + ".tmp")
    with temp.open("w") as stream:
        json.dump(value, stream, indent=2, ensure_ascii=False)
        stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())
    temp.replace(path)
    directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for data in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(data)
    return h.hexdigest()


def compute_active():
    try:
        result = subprocess.run(
            ["systemctl", "--user", "is-active", COMPUTE_UNIT],
            capture_output=True, text=True, timeout=10,
        )
        status = result.stdout.strip()
        if status in ("active", "activating", "reloading", "deactivating"):
            return True
        if status in ("inactive", "failed", "unknown") and result.returncode in (3, 4):
            return False
        return None
    except (OSError, subprocess.TimeoutExpired):
        return None


def recover_session(state_dir):
    for path in sorted(state_dir.glob("turn-*.events.jsonl"), reverse=True):
        with path.open("rb") as stream:
            for line in stream:
                try:
                    event = json.loads(line)
                except (ValueError, UnicodeDecodeError):
                    continue
                if event.get("type") == "thread.started" and event.get("thread_id"):
                    return event["thread_id"]
    return None


def end_process(process):
    if process.poll() is not None:
        return process.returncode
    try:
        os.killpg(process.pid, signal.SIGTERM)
    except ProcessLookupError:
        return process.wait(timeout=10)
    try:
        return process.wait(timeout=45)
    except subprocess.TimeoutExpired:
        os.killpg(process.pid, signal.SIGKILL)
        return process.wait(timeout=10)


def completed(root, state_dir):
    """Require a study-level read-only verifier, not a model's final message.

    The implementation task must supply this verifier with meaningful tests.
    It must validate every frozen final manifest and batch via engine helpers,
    all required gates, report hashes, exclusions and independent namespaces.
    Missing verifier/evidence is incomplete, never implicit success.
    """
    receipt = state_dir / "completion.json"
    data = read_json(receipt, {})
    if data.get("schema") != "ai-race-v11-autonomous-completion/1":
        return False
    if data.get("status") != "complete" or not data.get("scientific_runs"):
        return False
    reports = data.get("reports", [])
    if not reports:
        return False
    for entry in reports:
        try:
            path = (root / entry["path"]).resolve()
            path.relative_to(root)
            if digest(path) != entry["sha256"]:
                return False
        except (OSError, ValueError, KeyError, TypeError):
            return False
    verifier = root / "scripts/verify_v11_autonomous_completion.py"
    python = root / "out/venv-v10-width/bin/python"
    if not verifier.is_file() or not python.is_file():
        return False
    with (state_dir / "completion-verification.log").open("a") as log:
        try:
            result = subprocess.run(
                [str(python), str(verifier), "--completion", str(receipt)],
                cwd=root, stdout=log, stderr=subprocess.STDOUT, timeout=21600,
            )
        except (OSError, subprocess.TimeoutExpired):
            return False
    return result.returncode == 0


def pause(seconds):
    deadline = time.monotonic() + seconds
    while not STOP and time.monotonic() < deadline:
        time.sleep(min(2, max(0, deadline - time.monotonic())))


def stop(signum, frame):
    global STOP
    STOP = True


def run_turn(root, state_dir, assignment, codex, state):
    number = int(state.get("turn", 0)) + 1
    prefix = state_dir / ("turn-%04d" % number)
    session = state.get("session_id")
    command = [codex, "--no-daemon", "exec", "--json",
               "--output-last-message", str(prefix) + ".last.md"]
    if session:
        command.extend(["resume", session, "-"])
        prompt = (
            "Continue the same already authorized AI Race v11 task to its final "
            "scientific report. Read " + str(assignment) + " and the current "
            "checkpoint in " + str(state_dir) + ". Reconcile current processes "
            "and immutable receipts before starting anything; do not duplicate "
            "running work. A milestone, passing tests or a plan is not completion. "
            "Keep implementing or executing the next required stage without "
            "asking the user to say continue. Preserve scientific gates. "
            "The supervisor resumed this exact session after its prior turn "
            "ended or was interrupted. Report concrete progress to checkpoint.md.\n"
        )
    else:
        command.extend(["--cd", str(root), "-"])
        prompt = assignment.read_text()
    state.update(turn=number, phase="agent_running", supervisor_pid=os.getpid(),
                 turn_started_at=now(), heartbeat_at=now())
    write_json(state_dir / "status.json", state)
    events_count = 0
    with (Path(str(prefix) + ".events.jsonl")).open("ab", buffering=0) as events, \
            (Path(str(prefix) + ".stderr.log")).open("ab", buffering=0) as errors:
        process = subprocess.Popen(command, cwd=root, stdin=subprocess.PIPE,
                                   stdout=subprocess.PIPE, stderr=errors,
                                   start_new_session=True)
        state["agent_pid"] = process.pid
        write_json(state_dir / "status.json", state)
        process.stdin.write(prompt.encode())
        process.stdin.close()
        selector = selectors.DefaultSelector()
        selector.register(process.stdout, selectors.EVENT_READ)
        buffer = b""
        last_heartbeat = 0.0
        deadline = time.monotonic() + 21600
        ended = False
        while not ended:
            if STOP or time.monotonic() >= deadline:
                state["interruption_reason"] = "service_stop" if STOP else "turn_deadline"
                end_process(process)
                break
            for key, _ in selector.select(5):
                chunk = os.read(key.fd, 65536)
                if not chunk:
                    ended = True
                    break
                events.write(chunk)
                buffer += chunk
                while b"\n" in buffer:
                    line, buffer = buffer.split(b"\n", 1)
                    try:
                        event = json.loads(line)
                    except (ValueError, UnicodeDecodeError):
                        continue
                    events_count += 1
                    state["last_event_type"] = event.get("type", "unknown")
                    state["last_actual_event_at"] = now()
                    if event.get("type") == "thread.started" and event.get("thread_id"):
                        if session and event["thread_id"] != session:
                            end_process(process)
                            selector.close()
                            process.stdout.close()
                            raise RuntimeError("Codex resumed a different session; refusing to continue")
                        state["session_id"] = event["thread_id"]
                        write_json(state_dir / "status.json", state)
            if time.monotonic() - last_heartbeat >= 15:
                state.update(heartbeat_at=now(), events_in_turn=events_count)
                write_json(state_dir / "status.json", state)
                last_heartbeat = time.monotonic()
            if process.poll() is not None and not selector.select(0):
                ended = True
        selector.close()
        process.stdout.close()
        try:
            code = process.wait(timeout=45)
        except subprocess.TimeoutExpired:
            code = end_process(process)
    state.update(last_exit_code=code, turn_finished_at=now(), agent_pid=None)
    return code


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--worktree", type=Path, required=True)
    parser.add_argument("--state-dir", type=Path, required=True)
    parser.add_argument("--assignment", type=Path, required=True)
    parser.add_argument("--codex", default="/usr/local/bin/codex")
    args = parser.parse_args()
    root = args.worktree.resolve()
    state_dir = args.state_dir.resolve()
    os.umask(0o077)
    state_dir.mkdir(parents=True, exist_ok=True)
    revocations = (
        state_dir / "disabled-by-user.json",
        root / "versions/v11/results/autonomous-launch/disabled-by-user.json",
    )
    if any(path.is_file() for path in revocations):
        print("External LLM worker was disabled by the user; no model process started.", flush=True)
        return 0
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    with (state_dir / ".supervisor.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("A supervisor already owns this task.", flush=True)
            return 0
        state = read_json(state_dir / "status.json", {})
        if not state.get("session_id"):
            recovered = recover_session(state_dir)
            if recovered:
                state["session_id"] = recovered
        state.update(schema="ai-race-v11-supervisor/1", worktree=str(root),
                     assignment=str(args.assignment.resolve()),
                     supervisor_pid=os.getpid(), supervisor_started_at=now())
        failures = int(state.get("consecutive_failures", 0))
        while not STOP:
            active = compute_active()
            if active is not False:
                state.update(phase="compute_running" if active else "compute_state_unknown",
                             heartbeat_at=now())
                write_json(state_dir / "status.json", state)
                pause(30)
                continue
            if completed(root, state_dir):
                state.update(phase="complete", completed_at=now(), heartbeat_at=now())
                write_json(state_dir / "status.json", state)
                print("Study completion independently verified.", flush=True)
                return 0
            code = run_turn(root, state_dir, args.assignment.resolve(), args.codex, state)
            if STOP:
                break
            failures = failures + 1 if code else 0
            delay = min(3600, 60 * 2 ** min(failures - 1, 6)) if failures else 15
            state.update(phase="retry_wait" if failures else "continuing",
                         consecutive_failures=failures, next_turn_delay_seconds=delay,
                         heartbeat_at=now())
            write_json(state_dir / "status.json", state)
            print(json.dumps({"at": now(), "turn": state["turn"], "exit": code,
                              "next_turn_in_seconds": delay}), flush=True)
            pause(delay)
        state.update(phase="interrupted", heartbeat_at=now(), supervisor_pid=None)
        write_json(state_dir / "status.json", state)
    return 0


if __name__ == "__main__":
    sys.exit(main())
