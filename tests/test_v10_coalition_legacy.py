"""Compatibility routing must preserve failures and reject live mechanisms."""
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
import io
import json
import unittest
from unittest.mock import patch

from versions.v10_coalition.legacy_adapter import DisabledLeader, main, replay_legacy


class LegacyRouteTests(unittest.TestCase):
    def test_exact_arguments_and_drift_exit_status_are_preserved(self):
        args = ("--source-root", "/source with spaces", "--archives", "/archive",
                "--out", "/new-output", "--require-bitwise", "--workers", "7")
        with patch("versions.v10.compatibility.main", return_value=3) as legacy:
            self.assertEqual(replay_legacy(args), 3)
            legacy.assert_called_once_with(list(args))

    def test_live_mechanisms_never_reach_legacy_replayer(self):
        invalid = [dict(leader=True), dict(beta=1), dict(beta=1e-300),
                   dict(beta=float("nan")), dict(beta=float("inf")),
                   dict(purges=True), dict(sigma=.1), dict(sigma=-.1),
                   dict(turnover=True), dict(automatic_return=False),
                   dict(leader="False"), dict(beta=False)]
        for values in invalid:
            with self.subTest(values=values):
                with patch("versions.v10.compatibility.main") as legacy:
                    with self.assertRaises(ValueError):
                        replay_legacy([], switches=replace(DisabledLeader(), **values))
                    legacy.assert_not_called()

    def test_cli_separates_route_switches_and_retains_legacy_options(self):
        stream = io.StringIO()
        args = ["--no-leader", "--beta", "0", "--no-purges", "--sigma", "0",
                "--no-turnover", "--automatic-return", "--source-root", "/source",
                "--archives", "/archive", "--case", "n3-h12-cost0", "--paths", "4096"]
        with patch("versions.v10.compatibility.main", return_value=0) as legacy:
            with redirect_stdout(stream):
                self.assertEqual(main(args), 0)
            legacy.assert_called_once_with(args[8:])
        notice = json.loads(stream.getvalue())
        self.assertFalse(notice["algebraic_reduction_proven"])
        self.assertIn("not algebraic reduction", notice["scope"])
        self.assertEqual(notice["switches"], {
            "leader": False, "beta": 0., "purges": False,
            "sigma": 0., "turnover": False, "automatic_return": True})

    def test_invalid_cli_fails_before_printing_a_replay_notice(self):
        output, error = io.StringIO(), io.StringIO()
        with patch("versions.v10.compatibility.main") as legacy:
            with redirect_stdout(output), redirect_stderr(error):
                with self.assertRaises(SystemExit) as caught:
                    main(["--leader", "--archives", "/archive"])
            self.assertEqual(caught.exception.code, 2)
            legacy.assert_not_called()
        self.assertEqual(output.getvalue(), "")
        self.assertIn("requires leader=False", error.getvalue())


if __name__ == "__main__":
    unittest.main()
