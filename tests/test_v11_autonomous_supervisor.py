"""Process-safety checks for the task supervisor; no model calls or simulations."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace

SOURCE = Path(__file__).resolve().parents[1] / "scripts/continue_v11_autonomous.py"
if not SOURCE.exists():
    SOURCE = Path(__file__).with_name("continue_v11_autonomous.py")
SPEC = importlib.util.spec_from_file_location("v11_supervisor", SOURCE)
supervisor = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(supervisor)


class SupervisorTests(unittest.TestCase):
    def test_owner_revocation_blocks_restart_without_a_model_call(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            assignment = root / "assignment.md"
            assignment.write_text("Historical assignment, revoked by the user.")
            (root / "disabled-by-user.json").write_text('{"reason":"no external LLM workers"}')
            args = ["supervisor", "--worktree", str(root), "--state-dir", str(root),
                    "--assignment", str(assignment)]
            with patch.object(supervisor.sys, "argv", args), \
                    patch.object(supervisor, "compute_active", return_value=False), \
                    patch.object(supervisor.subprocess, "Popen", side_effect=AssertionError("model spawn forbidden")):
                self.assertEqual(supervisor.main(), 0)

    def test_compute_unknown_never_looks_idle(self):
        for result, expected in (
            (SimpleNamespace(stdout="active\n", returncode=0), True),
            (SimpleNamespace(stdout="inactive\n", returncode=3), False),
            (SimpleNamespace(stdout="", returncode=1), None),
        ):
            with patch.object(supervisor.subprocess, "run", return_value=result):
                self.assertIs(supervisor.compute_active(), expected)
        with patch.object(supervisor.subprocess, "run", side_effect=OSError()):
            self.assertIsNone(supervisor.compute_active())

    def test_atomic_checkpoint_and_crash_session_recovery(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            supervisor.write_json(directory / "status.json", {"turn": 1})
            self.assertEqual(supervisor.read_json(directory / "status.json"), {"turn": 1})
            (directory / "turn-0001.events.jsonl").write_text(
                json.dumps({"type": "thread.started", "thread_id": "same-session"}) + "\n{partial"
            )
            self.assertEqual(supervisor.recover_session(directory), "same-session")

    def test_actual_child_is_resumed_by_exact_id(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            assignment = root / "assignment.md"
            assignment.write_text("Continue the authorized task.")
            fake = root / "codex"
            fake.write_text(
                "#!/usr/bin/env python3\nimport sys,json,pathlib\n"
                "sys.stdin.read()\n"
                "with pathlib.Path('argv.jsonl').open('a') as f: f.write(json.dumps(sys.argv[1:])+'\\n')\n"
                "print(json.dumps({'type':'thread.started','thread_id':'same-session'}),flush=True)\n"
                "print(json.dumps({'type':'turn.completed'}),flush=True)\n"
            )
            fake.chmod(0o700)
            state = {}
            self.assertEqual(supervisor.run_turn(root, root, assignment, str(fake), state), 0)
            self.assertEqual(state["session_id"], "same-session")
            self.assertEqual(supervisor.run_turn(root, root, assignment, str(fake), state), 0)
            args = [json.loads(line) for line in (root / "argv.jsonl").read_text().splitlines()]
            self.assertNotIn("resume", args[0])
            self.assertEqual(args[1][args[1].index("resume") + 1], "same-session")
            self.assertNotIn("--model", args[1])
            self.assertNotIn("--dangerously-bypass-approvals-and-sandbox", args[1])

    def test_a_final_message_or_marker_cannot_claim_completion(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "turn-0001.last.md").write_text("All done.")
            self.assertFalse(supervisor.completed(root, root))
            supervisor.write_json(root / "completion.json", {
                "schema": "ai-race-v11-autonomous-completion/1", "status": "complete",
                "scientific_runs": ["tiny-audit"], "reports": [],
            })
            self.assertFalse(supervisor.completed(root, root))

    def test_wrong_resumed_thread_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            assignment = root / "assignment.md"
            assignment.write_text("Continue.")
            fake = root / "codex"
            fake.write_text(
                "#!/usr/bin/env python3\nimport sys,json\nsys.stdin.read()\n"
                "print(json.dumps({'type':'thread.started','thread_id':'wrong-session'}),flush=True)\n"
            )
            fake.chmod(0o700)
            with self.assertRaisesRegex(RuntimeError, "different session"):
                supervisor.run_turn(root, root, assignment, str(fake), {"session_id": "expected"})


if __name__ == "__main__":
    unittest.main()
