import contextlib
import io
import json
import unittest
from unittest.mock import patch
from cfn_drift.cli import main, parse
from cfn_drift.display import rows, summary, filter_rows, table, clean

REPORT = [
    {"stack": "demo", "resources": [
        {"logical_id": "ReallyLongLogicalResourceIdentifierForWrappingTests",
         "type": "AWS::SQS::Queue", "status": "MODIFIED",
         "differences": [{"path": "/Tags/0/Value","kind": "NOT_EQUAL"}]},
        {"logical_id": "Healthy", "type": "AWS::SQS::Queue", "status": "IN_SYNC", "differences": []},
        {"logical_id": "Skipped", "type": "AWS::Example::Resource", "status": "NOT_CHECKED", "differences": []},
    ]},
    {"stack":"broken", "error":"Access denied"}
]

class DisplayTests(unittest.TestCase):
    def test_counts(self):
        self.assertEqual(summary(list(rows(REPORT))), {"total":3,"in_sync":1,"modified":1,"deleted":0,"other":1,"errors":1})
    def test_filter_and_search(self):
        items = list(rows(REPORT))
        self.assertEqual(len(filter_rows(items, True)), 3)
        self.assertEqual(len(filter_rows(items, True, "tags", "demo")), 1)
        self.assertEqual(filter_rows(items, search="healthy")[0]["status"],"IN_SYNC")
    def test_table_preserves_details(self):
        result=table(REPORT,"test","us-east-1",width=100)
        for text in ("MODIFIED","NOT_CHECKED","/Tags/0/Value","NOT_EQUAL","Access denied","Resources: 3"):
            self.assertIn(text,result)
        self.assertNotIn("\033",result)
        self.assertIn("\033[33m",table(REPORT,"test","us-east-1",color=True))
    def test_narrow_table(self):
        result=table(REPORT,"test","us-east-1",width=55)
        self.assertIn("ReallyLongLogicalResourceIdentifierForWrappingTests",result)
        self.assertIn("/Tags/0/Value",result)
    def test_drift_only(self):
        self.assertNotIn("Healthy",table(REPORT,"test","us-east-1",drift_only=True))
    def test_sanitize(self):
        self.assertNotIn("\033",clean("\033[31mhello"))
    def test_json_compatible(self):
        with patch("cfn_drift.cli.audit",return_value=REPORT):
            stream=io.StringIO()
            with contextlib.redirect_stdout(stream):
                status=main(["audit","--region","us-east-1","--stack","demo","--format","json"])
            self.assertEqual(json.loads(stream.getvalue()), REPORT)
            self.assertEqual(status,2)
    def test_table_preserves_exit_status(self):
        with patch("cfn_drift.cli.audit",return_value=REPORT):
            stream=io.StringIO()
            with contextlib.redirect_stdout(stream):
                status=main(["audit","--region","us-east-1","--stack","demo","--format","table"])
            self.assertIn("MODIFIED",stream.getvalue())
            self.assertEqual(status,2)

if __name__ == "__main__":
    unittest.main()
