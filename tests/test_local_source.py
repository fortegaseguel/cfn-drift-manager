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
            saved = cli.yaml.safe_load(Path(result["result"]["path"]).read_text())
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
            self.assertEqual(cli.yaml.safe_load(Path(result["result"]["path"]).read_text())["Resources"]["Queue"]["Properties"]["VisibilityTimeout"],60)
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

    def test_active_profile_controls_link_and_inventory_without_stack(self):
        s = self.session()
        s.aws.list_profiles.return_value = ["Production", "Dev"]
        s.report = []
        self.write("project/staging/new.yml")
        self.write("project/production/new.yml")
        old_revision = s.revision
        dev = Mock(profile="Dev", region="us-east-1")
        dev.call.side_effect = lambda service, operation, *args: (
            {"Account":"987654321098"} if service == "sts" else {"StackSummaries":[]})
        dev.list_profiles.return_value = ["Production", "Dev"]
        with patch.object(cli, "AWS", return_value=dev):
            s.dispatch("profile", {"revision":old_revision, "profile":"Dev"})
        self.assertEqual(s.source_root, self.root)
        ctx = s.dispatch("list-audit-stacks", {"revision":s.revision})
        self.assertEqual((ctx["account"],ctx["environment"]), ("987654321098","development"))
        self.assertEqual(ctx["stacks"], [])
        self.assertNotIn('id="source-env"', s.page())
        self.assertIn('id="active-account"', s.page())
        # Old UI payload cannot override the selected profile's environment.
        s.dispatch("source-config", {"revision":s.revision,"root":str(self.root),"environment":"production"})
        self.assertEqual(s.account_env, {})
        catalog = s.dispatch("source-catalog", {"revision":s.revision})
        self.assertEqual([r["path"] for r in catalog["templates"]], ["project/staging/new.yml"])

    def test_connected_account_can_use_manual_stack_when_list_denied(self):
        s = self.session()
        s.aws.call.side_effect = [{"Account":"123456789012"}, cli.Failure("AccessDenied")]
        data = s.dispatch("list-audit-stacks", {"revision":s.revision})
        self.assertEqual(data["account"], "123456789012")
        self.assertEqual(data["stack_list_error"], "AccessDenied")
        self.assertEqual(data["stacks"], [])

    def test_batch_audit_automatically_reconciles_all_stacks_once(self):
        import io
        from cfn_drift.progress import AuditProgress
        from cfn_drift.reporting import render_html, render_markdown
        from cfn_drift.pdf_report import render_pdf
        s = self.session()
        local = copy.deepcopy(TEMPLATE)
        local["Resources"]["Queue"]["Properties"]["VisibilityTimeout"] = 90
        local["Resources"]["LocalOnly"] = {"Type":"AWS::SQS::Queue","Properties":{"PrivateValue":"LOCAL_SECRET_DO_NOT_EXPORT"}}
        self.write("project/production/pending.yml", local)
        self.write("project/production/unassociated.yml")
        self.write("project/staging/other.yml")
        report = [{"stack":"demo","resources":[{"logical_id":"Queue","status":"MODIFIED","type":"AWS::SQS::Queue"}]},
                  {"stack":"pending","resources":[{"logical_id":"Queue","status":"IN_SYNC","type":"AWS::SQS::Queue"},
                                                 {"logical_id":"Generated","status":"NOT_CHECKED","type":"AWS::SQS::Queue"}]},
                  {"stack":"no-local","resources":[]}]
        aws = Mock(profile="Production",region="us-east-1")
        aws.call.return_value = {"Account":"123456789012"}
        progress = AuditProgress(io.StringIO(),False)
        with patch.object(source,"catalog",wraps=source.catalog) as scan, \
                patch("cfn_drift.web_review.load_original",return_value=TEMPLATE) as load:
            summary = s.compare_audit_sources(report,aws,progress,all_stacks=True)
            scan.assert_called_once()
            self.assertEqual(load.call_count,2)
        self.assertEqual(summary["unmatched_templates"],["project/production/unassociated.yml"])
        self.assertEqual(report[0]["local_source"]["resources"][0]["aws_status"],"MODIFIED")
        self.assertEqual(report[1]["local_source"]["changed_resources"],2)
        rows = {row["logical_id"]:row for row in report[1]["local_source"]["resources"]}
        self.assertEqual(rows["Queue"]["status"],"CHANGED")
        self.assertEqual(rows["Queue"]["aws_status"],"IN_SYNC")
        self.assertEqual(rows["LocalOnly"]["status"],"LOCAL_ONLY")
        self.assertEqual(rows["Generated"]["status"],"AWS_ONLY")
        self.assertEqual(report[2]["local_source"]["status"],"not_found")
        meta = metadata("Production","us-east-1","all")
        meta["local_source"] = summary
        html = render_html(report,meta,live=True)
        markdown = render_markdown(report,meta)
        for content in (html, markdown.replace("\\.", ".")):
            self.assertIn("project/production/pending.yml",content)
            self.assertIn("project/production/unassociated.yml",content)
            self.assertNotIn("LOCAL_SECRET_DO_NOT_EXPORT",content)
        self.assertIn('href="#source-1"',html)
        self.assertTrue(render_pdf(report,meta).startswith(b"%PDF"))

    def test_single_stack_audit_matches_local_without_binding(self):
        import io
        from cfn_drift.progress import AuditProgress
        s = self.session()
        self.write("another/production/unassociated.yml")
        s.aws.check_cancelled.return_value = None
        report = copy.deepcopy(s.report)
        with patch("cfn_drift.web_review.load_original",return_value=TEMPLATE):
            result = s.compare_audit_sources(report,s.aws,AuditProgress(io.StringIO(),False))
        self.assertEqual(report[0]["local_source"]["path"],"prod/demo.yml")
        self.assertNotIn("unmatched_templates",result)
        self.assertEqual(s.bindings,{})

    def test_batch_does_not_guess_between_identical_names(self):
        import io
        from cfn_drift.progress import AuditProgress
        s = self.session()
        self.write("second/production/demo.yml")
        with patch("cfn_drift.web_review.load_original",return_value=TEMPLATE) as load:
            summary = s.compare_audit_sources(s.report,s.aws,AuditProgress(io.StringIO(),False),True)
            load.assert_called_once()
        self.assertEqual(s.report[0]["local_source"]["status"],"ambiguous")
        self.assertEqual(set(summary["unresolved_templates"]),{"prod/demo.yml","second/production/demo.yml"})

    def test_audit_job_saves_integrated_comparison(self):
        s = self.session()
        aws = Mock(profile="Production", region="us-east-1")
        aws.call.return_value = {"Account":"123456789012"}
        with patch.object(cli,"AWS",return_value=aws), patch.object(cli,"audit",return_value=copy.deepcopy(s.report)), \
                patch("cfn_drift.web_review.load_original",return_value=TEMPLATE):
            s.audit_job("demo")
        self.assertIsNone(s.audit_error)
        self.assertEqual(s.report[0]["local_source"]["status"],"matched")
        self.assertIn("prod/demo.yml",Path(s.last_report).read_text())

    def test_duplicate_names_can_match_by_unique_logical_ids_and_types(self):
        import io
        from cfn_drift.progress import AuditProgress
        s = self.session()
        self.write("second/production/demo.yml", {"Resources":{"Unrelated":{"Type":"AWS::SQS::Queue"}}})
        local = copy.deepcopy(TEMPLATE)
        local["Resources"]["Queue"]["Properties"]["VisibilityTimeout"] = 90
        self.write("prod/demo.yml",local)
        with patch("cfn_drift.web_review.load_original",return_value=TEMPLATE):
            s.compare_audit_sources(s.report,s.aws,AuditProgress(io.StringIO(),False),True)
            live = s.source_for("demo")
        result = s.report[0]["local_source"]
        self.assertEqual(result["path"],"prod/demo.yml")
        self.assertEqual(result["match_reason"],"resource_identity")
        self.assertEqual(result["changed_resources"],1)
        self.assertEqual(live["path"],result["path"])
