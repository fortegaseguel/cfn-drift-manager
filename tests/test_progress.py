import contextlib
import io
import json
import unittest
from unittest.mock import patch

from cfn_drift.cli import main, parse, AWSFailure
from cfn_drift.progress import AuditProgress


class FakeAWS:
    def call(self, service, op, *args):
        if op == "list-stacks":
            return {"StackSummaries": [{"StackId": "parent", "StackStatus": "CREATE_COMPLETE"}]}
        if op == "list-stack-resources":
            if args[-1] == "parent":
                return {"StackResourceSummaries": [
                    {"LogicalResourceId": "Nested", "ResourceType": "AWS::CloudFormation::Stack",
                     "PhysicalResourceId": "child"}]}
            raise AWSFailure("Access denied")
        if op == "detect-stack-drift":
            if args[-1] == "child":
                raise AWSFailure("Access denied")
            return {"StackDriftDetectionId": "id"}
        if op == "describe-stack-drift-detection-status":
            return {"DetectionStatus": "DETECTION_COMPLETE"}
        if op == "describe-stack-resource-drifts":
            return {"StackResourceDrifts": []}
        raise AssertionError(op)


class ProgressTests(unittest.TestCase):
    def test_flags(self):
        args = ["audit", "--region", "us-east-1", "--stack", "all"]
        self.assertIsNone(parse(args).progress)
        self.assertTrue(parse(args + ["--progress"]).progress)
        self.assertFalse(parse(args + ["--no-progress"]).progress)

    def test_nested_counts_and_clean_json(self):
        stdout, stderr = io.StringIO(), io.StringIO()
        with patch("cfn_drift.cli.AWS", return_value=FakeAWS()):
            with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                status = main(["audit", "--region", "us-east-1", "--stack", "all",
                               "--format", "json", "--progress"])
        self.assertEqual(status, 2)
        self.assertEqual([r["stack"] for r in json.loads(stdout.getvalue())], ["parent", "child"])
        log = stderr.getvalue()
        for phrase in ("Discovering stacks", "Listing resources", "Starting drift detection",
                       "Waiting for CloudFormation", "Fetching drift results", "1/2",
                       "Audit finished: 2/2 stacks | 1 errors"):
            self.assertIn(phrase, log)
        self.assertNotIn("\x1b", log)

    def test_no_progress(self):
        stderr = io.StringIO()
        with AuditProgress(stderr, False) as progress:
            progress.discover(["demo"])
            progress.complete("demo")
        self.assertEqual(stderr.getvalue(), "")

    def test_tty_and_interruption(self):
        class Terminal(io.StringIO):
            def isatty(self):
                return True
        stderr = Terminal()
        with self.assertRaises(KeyboardInterrupt):
            with AuditProgress(stderr) as progress:
                progress.discover(["demo"])
                progress.stage("Waiting for CloudFormation", "demo")
                raise KeyboardInterrupt
        self.assertIn("\r\x1b[2K", stderr.getvalue())
        self.assertIn("Audit interrupted: 0/1 stacks", stderr.getvalue())
        self.assertTrue(stderr.getvalue().endswith("\n"))
        self.assertFalse(progress.thread.is_alive())

    def test_cli_interrupt(self):
        stderr = io.StringIO()
        with patch("cfn_drift.cli.AWS") as aws:
            aws.return_value.call.side_effect = KeyboardInterrupt
            with contextlib.redirect_stderr(stderr):
                status = main(["audit", "--region", "us-east-1", "--stack", "all", "--progress"])
        self.assertEqual(status, 130)
        self.assertIn("Audit interrupted", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
