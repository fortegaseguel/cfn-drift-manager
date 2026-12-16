import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, Mock

from cfn_drift.cli import audit, main, parse, Failure
from cfn_drift.reporting import (
    inventory, metadata, render_html, render_markdown, report_path, write_report,
)

REPORT = [
    {"stack": "demo", "resources": [
        {"logical_id": "Healthy", "physical_id": "example-queue.fifo", "type": "AWS::SQS::Queue", "status": "IN_SYNC", "differences": []},
        {"logical_id": "Changed", "type": "AWS::SNS::Topic", "status": "MODIFIED",
         "differences": [{"path": "/Tags/0/Value", "kind": "NOT_EQUAL"}]},
        {"logical_id": "Missing", "type": "AWS::SQS::Queue", "status": "DELETED", "differences": []},
        {"logical_id": "Unchecked", "type": "AWS::Example::Resource", "status": "NOT_CHECKED", "differences": []},
    ]},
    {"stack": "broken", "error": "Access denied <script>alert(1)</script> | detail"},
]
META = metadata("test", "us-east-1", "All stacks")


class ReportTests(unittest.TestCase):
    def test_count_and_render(self):
        c = inventory(REPORT)
        self.assertEqual((c["stacks"], c["total"], c["in_sync"], c["modified"], c["deleted"],
                          c["other"], c["stack_errors"]), (2, 4, 1, 1, 1, 1, 1))
        for result in (render_html(REPORT, META), render_markdown(REPORT, META)):
            for item in ("Healthy", "example-queue", "Changed", "Missing", "Unchecked", "/Tags/0/Value",
                         "NOT_EQUAL", "AUDIT_ERROR", "DRIFTED", "Access denied"):
                self.assertIn(item.replace("_", "\\_") if result.startswith("#") and item == "NOT_EQUAL" else item, result)
            self.assertNotIn("<script>alert(1)</script>", result)

    def test_escaping(self):
        html = render_html(REPORT, META)
        self.assertIn("&lt;script&gt;", html)
        md = render_markdown(REPORT, META)
        self.assertIn(r"\| detail", md)
        self.assertIn(r"\<script\>", md)

    def test_local_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "nested" / "report.html"
            self.assertEqual(write_report(path, REPORT, META), path.resolve())
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertIn("Executive summary", path.read_text())
            with self.assertRaises(FileExistsError):
                write_report(path, [], META)
            self.assertIn("Healthy", path.read_text())

    def test_report_path(self):
        self.assertEqual(report_path("").parent, Path("reports"))
        self.assertEqual(report_path("").suffix, ".html")
        self.assertEqual(report_path("audit.md"), Path("audit.md"))
        with self.assertRaises(ValueError):
            report_path("audit.pdf")

    def test_report_only_and_json(self):
        with tempfile.TemporaryDirectory() as tmp, patch("cfn_drift.cli.audit", return_value=REPORT):
            base = ["audit", "--region", "us-east-1", "--stack", "demo"]
            file = Path(tmp) / "audit.md"
            stdout, stderr = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                code = main(base + ["--report", str(file), "--report-only"])
            self.assertEqual(code, 2)
            self.assertEqual(stdout.getvalue(), "")
            self.assertIn(str(file), stderr.getvalue())
            self.assertIn("Healthy", file.read_text())
            stdout = io.StringIO()
            with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(io.StringIO()):
                code = main(base + ["--report", str(Path(tmp)/"other.html"), "--format", "json"])
            self.assertEqual(json.loads(stdout.getvalue()), REPORT)
            self.assertEqual(code, 2)

    def test_export_ignores_terminal_filter(self):
        with tempfile.TemporaryDirectory() as tmp, patch("cfn_drift.cli.audit", return_value=REPORT):
            file = Path(tmp)/"audit.html"
            stdout = io.StringIO()
            with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(io.StringIO()):
                main(["audit", "--region", "us-east-1", "--stack", "demo", "--drift-only",
                      "--report", str(file)])
            self.assertNotIn("Healthy", stdout.getvalue())
            self.assertIn("Healthy", file.read_text())

    def test_inventory_omissions_and_errors(self):
        items = [{"LogicalResourceId": "Known", "ResourceType": "AWS::SQS::Queue"},
                 {"LogicalResourceId": "Omitted", "ResourceType": "AWS::Other::Resource"}]
        drift = [{"LogicalResourceId": "Known", "ResourceType": "AWS::SQS::Queue",
                  "StackResourceDriftStatus": "IN_SYNC"}]
        with patch("cfn_drift.cli.resources", return_value=items), patch("cfn_drift.cli.wait_drift", return_value=drift):
            result = audit(None, "demo", set())[0]
            self.assertEqual([r["status"] for r in result["resources"]], ["IN_SYNC", "NOT_CHECKED"])
        with patch("cfn_drift.cli.resources", return_value=items), patch("cfn_drift.cli.wait_drift", side_effect=Failure("denied")):
            result = audit(None, "demo", set())[0]
            self.assertIn("denied", result["error"])
            self.assertTrue(all(r["status"] == "NOT_CHECKED" for r in result["resources"]))

    def test_all_targets(self):
        fake = Mock()
        fake.call.return_value = {"StackSummaries": [
            {"StackId": "nested", "ParentId": "root", "StackStatus": "CREATE_COMPLETE"},
            {"StackId": "root", "StackStatus": "UPDATE_IN_PROGRESS"},
            {"StackId": "deleted", "StackStatus": "DELETE_COMPLETE"},
        ]}
        for flag in (["--stack", "all"], ["--all"]):
            with self.subTest(flag=flag), patch("cfn_drift.cli.AWS", return_value=fake), patch("cfn_drift.cli.audit", return_value=[]) as run:
                with contextlib.redirect_stdout(io.StringIO()):
                    code = main(["audit", "--region", "us-east-1", *flag, "--format", "json"])
                self.assertEqual([c.args[1] for c in run.call_args_list], ["root", "nested"])
                self.assertEqual(code, 2)

    def test_stack_all_scope(self):
        self.assertTrue(parse(["audit", "--region", "us-east-1", "--stack", "all"]).all)
        self.assertEqual(parse(["audit", "--region", "us-east-1", "--stack", "demo"]).stack, "demo")
        self.assertEqual(parse(["verify", "--region", "us-east-1", "--stack", "all", "--resource", "Queue"]).stack, "all")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "all.html"
            fake = Mock()
            fake.call.return_value = {"StackSummaries": [{"StackId": "root", "StackStatus": "CREATE_COMPLETE"}]}
            with patch("cfn_drift.cli.AWS", return_value=fake), patch("cfn_drift.cli.audit", return_value=REPORT):
                with contextlib.redirect_stderr(io.StringIO()):
                    main(["audit", "--region", "us-east-1", "--stack", "all", "--report", str(path), "--report-only"])
            self.assertIn("All non-deleted stacks in selected region", path.read_text())


if __name__ == "__main__":
    unittest.main()
