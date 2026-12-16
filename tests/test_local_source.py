import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from cfn_drift import cli, local_source as source
from cfn_drift.review import ReviewError
from cfn_drift.web_review import ReviewSession
from cfn_drift.reporting import metadata

TEMPLATE = {"Resources": {"Queue": {"Type": "AWS::SQS::Queue", "Properties": {"VisibilityTimeout": 30}}}}
DRIFT = {"ResourceType": "AWS::SQS::Queue", "StackResourceDriftStatus": "MODIFIED",
         "ExpectedProperties": '{"VisibilityTimeout":30}', "ActualProperties": '{"VisibilityTimeout":60}',
         "PropertyDifferences": [{"PropertyPath": "/VisibilityTimeout", "DifferenceType": "NOT_EQUAL",
                                  "ExpectedValue": "30", "ActualValue": "60"}]}


class SourceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def write(self, name, template=TEMPLATE):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(template))
        return path

    def discover(self, env, selected=None):
        return source.discover(self.root, "demo", env, cli.TemplateLoader, selected)

    def test_environments_and_stack_matching(self):
        self.write("project/demo/production.yaml")
        self.write("project/demo/staging.yaml")
        self.write("project/demo/dev.json")
        self.assertEqual(self.discover("production")["path"], "project/demo/production.yaml")
        self.assertEqual(self.discover("staging")["path"], "project/demo/staging.yaml")
        self.assertEqual(self.discover("development")["path"], "project/demo/dev.json")
        self.assertEqual(self.discover("auto")["status"], "environment_required")
        with self.assertRaises(ReviewError):
            self.discover("production", "project/demo/dev.json")

    def test_ambiguous_and_manual(self):
        self.write("a/production/demo.yml")
        self.write("b/production/demo.yml")
        self.assertEqual(self.discover("production")["status"], "ambiguous")
        self.assertEqual(self.discover("production", "b/production/demo.yml")["path"], "b/production/demo.yml")
        with self.assertRaises(ReviewError):
            self.discover("production", "../outside.yml")

    def test_symlink_and_non_template_skipped(self):
        p = self.write("other.json")
        (self.root / "demo.json").symlink_to(p)
        self.write("prod/demo.yml", {"NotResources": {}})
        self.assertEqual(self.discover("production")["status"], "not_found")
        with self.assertRaises(ReviewError):
            self.discover("production", "demo.json")

    def test_source_inventory(self):
        newer = copy.deepcopy(TEMPLATE)
        newer["Resources"]["LocalOnly"] = {"Type": "AWS::SQS::Queue"}
        newer["Resources"]["Queue"]["Properties"]["VisibilityTimeout"] = 80
        rows = source.inventory(TEMPLATE, newer)
        self.assertEqual({r["logical_id"]:r["status"] for r in rows}, {"LocalOnly":"LOCAL_ONLY","Queue":"CHANGED"})
        self.assertEqual(source.differences({}, {"x":None})[0]["before_present"], False)

    def session(self):
        self.write("prod/demo.yml")
        aws = Mock(profile="Production", region="us-east-1")
        aws.call.return_value = {"Account": "123456789012"}
        report = [{"stack":"demo","resources":[{"logical_id":"Queue","status":"MODIFIED","type":"AWS::SQS::Queue"}]}]
        return ReviewSession(aws, report, metadata("Production","us-east-1","demo"), self.root/"reports", cli, str(self.root))

    def test_account_mapping_and_local_adoption(self):
        draft = copy.deepcopy(TEMPLATE)
        draft["Resources"]["Pending"] = {"Type":"AWS::SQS::Queue"}
        s = self.session()
        self.write("prod/demo.yml", draft)
        self.assertEqual(s.source_for("demo")["account"], "123456789012")
        fresh = (DRIFT, TEMPLATE, TEMPLATE["Resources"]["Queue"])
        with patch.object(s, "fresh", return_value=fresh):
            req = {"key":"0:0","revision":s.revision}
            plan = s.dispatch("plan", {**req,"direction":"adopt"})
            result = s.dispatch("apply", {**req,"plan":plan["id"],"confirmation":plan["confirmation"]})
            saved = json.loads(Path(result["result"]["path"]).read_text())
            self.assertIn("Pending", saved["Resources"])
            self.assertEqual(saved["Resources"]["Queue"]["Properties"]["VisibilityTimeout"],60)
            self.assertEqual(json.loads((self.root/"prod/demo.yml").read_text()), draft)
            plan = s.dispatch("plan", {**req,"direction":"local"})
            draft["Resources"]["Pending"]["Properties"] = {"VisibilityTimeout":120}
            self.write("prod/demo.yml", draft)
            with self.assertRaisesRegex(ReviewError, "State changed"):
                s.dispatch("apply", {**req,"plan":plan["id"],"confirmation":plan["confirmation"]})

    def test_conflict_and_local_deployed_proposals(self):
        s = self.session()
        draft = copy.deepcopy(TEMPLATE)
        draft["Resources"]["Queue"]["Properties"]["VisibilityTimeout"] = 90
        draft["Resources"]["Pending"] = {"Type":"AWS::SQS::Queue"}
        self.write("prod/demo.yml", draft)
        with patch.object(s, "fresh", return_value=(DRIFT,TEMPLATE,TEMPLATE["Resources"]["Queue"])):
            with self.assertRaisesRegex(ReviewError, "both changed"):
                s.prepare("0:0", "adopt")
            kept = s.prepare("0:0", "deployed")[0]["candidate"]
            self.assertEqual(kept["Resources"]["Queue"], TEMPLATE["Resources"]["Queue"])
            self.assertIn("Pending", kept["Resources"])
            self.assertEqual(s.prepare("0:0", "local")[0]["candidate"], draft)

    def test_cli_account_map(self):
        args = cli.parse(["ui","--region","us-east-1","--template-account","123456789012=staging"])
        self.assertEqual(args.template_account, {"123456789012":"staging"})

    def test_tag_merge_preserves_unrelated_local_tags(self):
        base = {"Resources":{"Queue":{"Type":"AWS::SQS::Queue","Properties":{"Tags":[{"Key":"service","Value":"old"}]}}}}
        local = copy.deepcopy(base)
        local["Resources"]["Queue"]["Properties"]["Tags"].append({"Key":"pending","Value":"draft"})
        adopted = copy.deepcopy(base)
        adopted["Resources"]["Queue"]["Properties"]["Tags"][0]["Value"] = "new"
        changes = [{"path":"/Tags","tag":"service"}]
        result = source.merge_adoption(local, base, adopted, "Queue", changes)
        self.assertEqual(result["Resources"]["Queue"]["Properties"]["Tags"],
                         [{"Key":"service","Value":"new"},{"Key":"pending","Value":"draft"}])

    def test_override_only_literals_and_confirmation(self):
        s = self.session()
        draft = copy.deepcopy(TEMPLATE)
        draft["Resources"]["Queue"]["Properties"]["VisibilityTimeout"] = 80
        self.write("prod/demo.yml", draft)
        req = {"key":"0:0","revision":s.revision}
        with patch.object(s, "fresh", side_effect=[
                ({**DRIFT,"Timestamp":"first"}, TEMPLATE,TEMPLATE["Resources"]["Queue"]),
                ({**DRIFT,"Timestamp":"second"}, TEMPLATE,TEMPLATE["Resources"]["Queue"])]):
            plan = s.dispatch("plan", {**req,"direction":"adopt_override"})
            result = s.dispatch("apply", {**req,"plan":plan["id"],"confirmation":plan["confirmation"]})
            self.assertEqual(json.loads(Path(result["result"]["path"]).read_text())["Resources"]["Queue"]["Properties"]["VisibilityTimeout"],60)
        draft["Resources"]["Queue"]["Properties"]["VisibilityTimeout"] = {"Ref":"Timeout"}
        self.write("prod/demo.yml", draft)
        with patch.object(s,"fresh",return_value=(DRIFT,TEMPLATE,TEMPLATE["Resources"]["Queue"])):
            with self.assertRaisesRegex(ReviewError,"both changed"):
                s.prepare("0:0","adopt_override")

    def test_stack_comparison_and_getatt(self):
        s = self.session()
        path = self.root/"prod/demo.yml"
        path.write_text("Resources:\n  Queue:\n    Type: AWS::SQS::Queue\n    Properties:\n      VisibilityTimeout: 90\n  Other:\n    Type: AWS::SQS::Queue\n    Properties:\n      QueueName: !GetAtt Queue.Arn\n")
        with patch("cfn_drift.web_review.load_original",return_value=TEMPLATE):
            data = s.dispatch("source-stack",{"key":"0","revision":s.revision})
        self.assertEqual(data["status"],"matched")
        rows = {row["logical_id"]:row for row in data["inventory"]}
        self.assertEqual(rows["Other"]["status"],"LOCAL_ONLY")
        self.assertEqual(rows["Queue"]["aws_status"],"MODIFIED")
        self.assertEqual(s.source_for("demo")["template"]["Resources"]["Other"]["Properties"]["QueueName"],{"Fn::GetAtt":["Queue","Arn"]})

    def test_account_override_beats_profile_and_arn_guard(self):
        s = self.session()
        s.account_env["123456789012"] = "staging"
        self.write("staging/demo.yml")
        self.assertEqual(s.source_for("demo")["path"],"staging/demo.yml")
        with self.assertRaisesRegex(ReviewError,"does not match"):
            s.source_for("arn:aws:cloudformation:us-east-1:000000000000:stack/demo/id")

    def test_directory_environment_overrides_filename_and_project(self):
        self.write("some-dev-project/production/worker-dev.yml")
        self.write("project/staging/test-prod.yml")
        self.write("project/staging/worker-dev.yml")
        self.write("project/production/worker.yml")
        prod = source.catalog(self.root, "production", cli.TemplateLoader)
        staging = source.catalog(self.root, "staging", cli.TemplateLoader)
        self.assertEqual({r["path"] for r in prod["templates"]},
                         {"some-dev-project/production/worker-dev.yml", "project/production/worker.yml"})
        self.assertEqual({r["path"] for r in staging["templates"]},
                         {"project/staging/test-prod.yml", "project/staging/worker-dev.yml"})
        self.assertEqual({r["project"] for r in staging["templates"]}, {"project"})
        with self.assertRaises(ReviewError):
            self.discover("production", "project/staging/test-prod.yml")

    def test_exact_filename_preferred_and_duplicates_ambiguous(self):
        self.write("a/production/demo-prod.yml")
        self.write("a/production/demo.yml")
        self.assertEqual(self.discover("production")["path"], "a/production/demo.yml")
        self.write("b/production/demo.yml")
        self.assertEqual(self.discover("production")["status"], "ambiguous")

    def test_catalog_independent_of_audit_and_source_inspection(self):
        s = self.session()
        self.write("another/production/pending.yml")
        self.write("another/staging/demo.yml")
        s.aws.call.side_effect = lambda service, operation, *args: (
            {"Account": "123456789012"} if service == "sts" else
            {"StackSummaries": [{"StackName":"demo", "StackId":"arn:aws:cloudformation:us-east-1:123456789012:stack/demo/a", "StackStatus":"CREATE_COMPLETE"},
                                {"StackName":"pending", "StackId":"arn:aws:cloudformation:us-east-1:123456789012:stack/pending/b", "StackStatus":"UPDATE_COMPLETE"}]})
        req = {"revision":s.revision}
        result = s.dispatch("source-catalog", req)
        self.assertEqual(result["account"], "123456789012")
        rows = {r["path"]:r for r in result["templates"]}
        self.assertEqual(rows["another/production/pending.yml"]["matches"], ["pending"])
        self.assertEqual(result["stacks"][0]["audit_key"], "0")
        self.assertIsNone(result["stacks"][1]["audit_key"])
        self.assertNotIn("another/staging/demo.yml", rows)
        data = s.dispatch("source-file", {**req,"path":"another/production/pending.yml"})
        self.assertEqual(data["template"], TEMPLATE)
        with self.assertRaises(ReviewError):
            s.dispatch("source-file", {**req,"path":"another/staging/demo.yml"})
        s.report = []
        self.assertEqual(len(s.dispatch("source-catalog", req)["templates"]), 2)

    def test_unknown_environment_no_catalog(self):
        s = self.session()
        s.aws.profile = "unknown"
        result = s.dispatch("source-catalog", {"revision": s.revision})
        self.assertEqual(result["status"], "environment_required")
        self.assertEqual(result["templates"], [])
        s.aws.call.assert_called_once_with("sts", "get-caller-identity")
