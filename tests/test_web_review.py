import copy
import json
import tempfile
import time
import threading
import sys
import subprocess
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from cfn_drift import cli
from cfn_drift.reporting import metadata, render_html
from cfn_drift.review import adopt_candidate, ReviewError, view
from cfn_drift.web_review import ReviewSession

DRIFT = {
    "ResourceType": "AWS::SQS::Queue", "StackResourceDriftStatus": "MODIFIED",
    "ExpectedProperties": '{"VisibilityTimeout":30}', "ActualProperties": '{"VisibilityTimeout":60}',
    "PropertyDifferences": [{"PropertyPath": "/VisibilityTimeout", "DifferenceType": "NOT_EQUAL",
                             "ExpectedValue": "30", "ActualValue": "60"}],
}
TEMPLATE = {"Resources": {"Queue": {"Type": "AWS::SQS::Queue", "Properties": {"VisibilityTimeout": 30}}}}
REPORT = [{"stack": "demo", "resources": [
    {"logical_id": "Queue", "type": "AWS::SQS::Queue", "status": "MODIFIED",
     "differences": [{"path": "/VisibilityTimeout", "kind": "NOT_EQUAL"}]},
    {"logical_id": "Other", "type": "AWS::SQS::Queue", "status": "IN_SYNC", "differences": []}
]}]


class ReviewTests(unittest.TestCase):
    def session(self, tmp):
        aws = Mock(profile="test", region="us-east-1")
        aws.list_profiles.return_value = ["Production", "Staging", "test"]
        return ReviewSession(aws, REPORT, metadata("test", "us-east-1", "demo"), tmp, cli)

    def test_links_and_static_redaction(self):
        html = render_html(REPORT, metadata("test", "us-east-1", "demo"))
        self.assertIn("Drifted / Modified", html)
        self.assertIn('href="#resource-0-0">1</a>', html)
        self.assertIn('id="resource-0-0"', html)
        self.assertNotIn("Review live differences", html)
        self.assertNotIn("ExpectedValue", html)
        more = copy.deepcopy(REPORT)
        more[0]["resources"].append(copy.deepcopy(more[0]["resources"][0]))
        self.assertIn('href="#group-0-modified">2</a>', render_html(more, metadata("test","us-east-1","demo")))

    def test_three_way(self):
        item = view(DRIFT, TEMPLATE["Resources"]["Queue"])["differences"][0]
        self.assertEqual((item["template"], item["expected"], item["actual"]), (30, "30", "60"))

    def test_literal_adopt(self):
        candidate, changes = adopt_candidate(DRIFT, TEMPLATE, "Queue")
        self.assertEqual(candidate["Resources"]["Queue"]["Properties"]["VisibilityTimeout"], 60)
        self.assertEqual(TEMPLATE["Resources"]["Queue"]["Properties"]["VisibilityTimeout"], 30)
        self.assertEqual(changes[0]["before"], 30)
        intrinsic = copy.deepcopy(TEMPLATE)
        intrinsic["Resources"]["Queue"]["Properties"]["VisibilityTimeout"] = {"Ref": "Timeout"}
        with self.assertRaises(ReviewError):
            adopt_candidate(DRIFT, intrinsic, "Queue")
        with self.assertRaises(ReviewError):
            adopt_candidate({**DRIFT, "StackResourceDriftStatus": "DELETED"}, TEMPLATE, "Queue")

    def test_confirm_and_save_candidate(self):
        with tempfile.TemporaryDirectory() as tmp:
            s = self.session(tmp)
            with patch.object(s, "fresh", return_value=(DRIFT,TEMPLATE,TEMPLATE["Resources"]["Queue"])):
                req = {"key": "0:0", "revision": s.revision}
                plan = s.dispatch("plan", {**req,"direction":"adopt"})
                self.assertEqual(list(Path(tmp).iterdir()), [])
                result = s.dispatch("apply", {**req,"plan":plan["id"],"confirmation":plan["confirmation"]})
                file = Path(result["result"]["path"])
                self.assertEqual(file.stat().st_mode & 0o777, 0o600)
                self.assertEqual(file.suffix,".yaml")
                self.assertEqual(cli.yaml.safe_load(file.read_text())["Resources"]["Queue"]["Properties"]["VisibilityTimeout"],60)
                with self.assertRaises(ReviewError):
                    s.dispatch("apply", {**req,"plan":plan["id"],"confirmation":plan["confirmation"]})

    def test_keep_no_write_without_confirmation(self):
        with tempfile.TemporaryDirectory() as tmp:
            s = self.session(tmp)
            req = {"key":"0:0","revision":s.revision}
            with patch.object(cli,"build_plan",return_value={"action":"tag"}), patch.object(cli,"apply_plan",return_value={"status":"IN_SYNC"}) as apply:
                plan = s.dispatch("plan",{**req,"direction":"keep"})
                apply.assert_not_called()
                with self.assertRaises(ReviewError):
                    s.dispatch("apply",{**req,"plan":plan["id"],"confirmation":"wrong"})
                apply.assert_not_called()
                plan = s.dispatch("plan",{**req,"direction":"keep"})
                s.dispatch("apply",{**req,"plan":plan["id"],"confirmation":plan["confirmation"]})
                apply.assert_called_once()

    def test_stale_revision_and_audit_job(self):
        with tempfile.TemporaryDirectory() as tmp:
            s = self.session(tmp)
            req = {"key":"0:0","revision":s.revision}
            page = s.page()
            for text in ("Run audit", "Plan &amp; Repair", "Verify resource", "Investigate deletion", "Review differences"):
                self.assertIn(text,page)
            with patch.object(cli,"audit",return_value=REPORT):
                s.dispatch("audit",{"stack":"demo","revision":s.revision})
                for _ in range(100):
                    if not s.running:
                        break
                    time.sleep(.01)
                self.assertFalse(s.running)
                self.assertIsNone(s.audit_error)
                self.assertTrue(Path(s.last_report).exists())
            with self.assertRaises(ReviewError):
                s.dispatch("review",req)
            self.assertNotEqual(s.revision,req["revision"])

    def test_no_unapproved_historical_query(self):
        with tempfile.TemporaryDirectory() as tmp:
            s = self.session(tmp)
            with patch.object(cli,"investigate") as investigate:
                with self.assertRaises(ReviewError):
                    s.dispatch("investigate",{"stack":"demo","logical":"Queue","log_group":"logs","since":"2026-01-01","revision":s.revision})
                investigate.assert_not_called()

    def test_profile_switch_clears_context_and_old_plans(self):
        with tempfile.TemporaryDirectory() as tmp:
            s = self.session(tmp)
            old_revision = s.revision
            req = {"key":"0:0","revision":old_revision}
            html = s.page()
            self.assertIn('id="aws-profile"', html)
            self.assertIn('value="Production"', html)
            self.assertIn('value="Staging"', html)
            self.assertIn('value="test" selected', html)
            with patch.object(cli,"build_plan",return_value={"action":"tag"}), patch.object(cli,"apply_plan") as apply:
                plan = s.dispatch("plan",{**req,"direction":"keep"})
                s.dispatch("profile",{"profile":"Production","revision":old_revision})
                self.assertEqual(s.aws.profile,"Production")
                self.assertEqual(s.aws.region,"us-east-1")
                self.assertEqual(s.report,[])
                self.assertEqual(s.plans,{})
                self.assertEqual(s.meta["profile"],"Production")
                for action in ("apply","verify","audit","investigate","profile"):
                    with self.subTest(action=action), self.assertRaises(ReviewError):
                        s.dispatch(action,{**req,"plan":plan["id"],"confirmation":plan["confirmation"]})
                apply.assert_not_called()

    def test_unknown_profile_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            s = self.session(tmp)
            with self.assertRaises(ReviewError):
                s.dispatch("profile",{"profile":"unknown","revision":s.revision})
            self.assertEqual(s.aws.profile,"test")

    def test_cancel_audit_keeps_prior_inventory_and_no_partial_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            s = self.session(tmp)
            started = threading.Event()
            def slow_audit(aws, *args):
                started.set()
                aws.pause(10)
                return REPORT
            req = {"revision":s.revision}
            with patch.object(cli,"audit",side_effect=slow_audit):
                s.dispatch("audit",{**req,"stack":"demo"})
                self.assertTrue(started.wait(2))
                with self.assertRaises(ReviewError):
                    s.dispatch("profile",{**req,"profile":"Production"})
                s.dispatch("cancel",req)
                for _ in range(100):
                    if not s.running:
                        break
                    time.sleep(.01)
                self.assertFalse(s.running)
                self.assertTrue(s.job_status()["cancelled"])
                self.assertEqual(s.report,REPORT)
                self.assertEqual(list(Path(tmp).iterdir()),[])
                self.assertIsNone(s.audit_error)
            s.dispatch("profile",{**req,"profile":"Staging"})
            self.assertEqual(s.aws.profile,"Staging")

    def test_cancel_running_cli_subprocess(self):
        event = threading.Event()
        aws = cli.AWS("test","us-east-1",cancel_event=event)
        timer = threading.Timer(.1,event.set)
        timer.start()
        try:
            start = time.monotonic()
            with self.assertRaises(cli.AuditCancelled):
                aws._run([sys.executable,"-c","import time; time.sleep(10)"])
            self.assertLess(time.monotonic()-start,4)
        finally:
            timer.cancel()

    def test_list_profiles_is_local(self):
        aws = cli.AWS("Production","us-east-1")
        with patch.object(cli.subprocess,"run",return_value=subprocess.CompletedProcess([],0,"Staging\nProduction\nStaging\n","")) as run:
            self.assertEqual(aws.list_profiles(),["Production","Staging"])
            self.assertEqual(run.call_args.args[0],["aws","configure","list-profiles","--no-cli-pager"])

    def test_console_layout_and_filter_markup(self):
        with tempfile.TemporaryDirectory() as tmp:
            s = self.session(tmp)
            html = s.page()
            for text in ('class="console-topbar"', 'id="console-sidebar"', 'id="toggle-sidebar"',
                         'class="workspace"', 'id="page-title"', 'id="stack-filter"',
                         'id="stack-status-filter"', 'data-stack-name="demo"', 'data-stack-status="DRIFTED"',
                         'id="findings-browser"', 'class="btn-primary" id="run-audit"'):
                self.assertIn(text, html)
            # The controls retain their IDs for the existing browser actions.
            self.assertEqual(html.count('id="aws-profile"'), 1)
            self.assertEqual(html.count('id="cancel-audit"'), 1)
            static = render_html(REPORT, metadata("test","us-east-1","demo"))
            self.assertNotIn('id="console-sidebar"', static)
            self.assertNotIn('id="stack-filter"', static)
            self.assertIn('href="#resource-0-0">1</a>', static)

    def test_spanish_console_and_findings(self):
        with tempfile.TemporaryDirectory() as tmp:
            s = self.session(tmp)
            html = s.page("es")
            for text in ('lang="es"', 'Ejecutar auditoría', 'Descargar PDF', 'Hallazgos por estado',
                         'Buscar hallazgos', 'Planificar y reparar', 'Verificar recurso',
                         'data-finding-group="modified"', 'data-finding-stack="0"', 'id="finding-next"',
                         'href="#resource-0-0"', 'AWS::SQS::Queue', '/VisibilityTimeout'):
                self.assertIn(text,html)
            self.assertIn('value="es" selected',html)
            english = s.page("en")
            self.assertIn("Download PDF", english)
            self.assertIn("Findings by status",english)

    def test_pdf_full_snapshot_in_both_languages(self):
        from cfn_drift.pdf_report import render_pdf
        from io import BytesIO
        report = copy.deepcopy(REPORT)
        report[0]["resources"][0]["differences"][0]["actual"] = "do-not-export-secret"
        for lang in ("en","es"):
            pdf=render_pdf(report,metadata("test","us-east-1","demo"),lang)
            self.assertTrue(pdf.startswith(b"%PDF"))
            self.assertTrue(pdf.rstrip().endswith(b"%%EOF"))
            try:
                from pypdf import PdfReader
            except ImportError:
                continue
            text = "\n".join(p.extract_text() for p in PdfReader(BytesIO(pdf)).pages)
            self.assertIn("Queue",text)
            self.assertIn("Other",text)
            self.assertIn("/VisibilityTimeout",text)
            self.assertNotIn("do-not-export-secret",text)
            self.assertIn("Inventario de recursos" if lang=="es" else "Resource inventory",text)


    def test_audit_stack_selector_for_active_profile(self):
        with tempfile.TemporaryDirectory() as tmp:
            s = self.session(tmp)
            rows = [
                {"StackName":"z-stack", "StackId":"arn:z", "StackStatus":"UPDATE_COMPLETE"},
                {"StackName":"a-stack", "StackId":"arn:a", "StackStatus":"CREATE_COMPLETE", "ParentId":"arn:p"},
                {"StackName":"deleted", "StackId":"arn:d", "StackStatus":"DELETE_COMPLETE"},
            ]
            s.aws.call.side_effect = [{"Account":"123456789012"}, {"StackSummaries":rows}]
            req = {"revision": s.revision}
            result = s.dispatch("list-audit-stacks", req)
            self.assertEqual([row["name"] for row in result["stacks"]], ["a-stack","z-stack"])
            self.assertTrue(result["stacks"][0]["nested"])
            self.assertEqual(result["profile"], "test")
            self.assertEqual(result["region"], "us-east-1")
            self.assertEqual(result["account"], "123456789012")
            self.assertEqual(result["environment"], "auto")
            self.assertEqual([call.args for call in s.aws.call.call_args_list],
                             [("sts","get-caller-identity"),("cloudformation","list-stacks")])
            with self.assertRaises(ReviewError):
                s.dispatch("list-audit-stacks", {"revision":"stale"})
            s.running = True
            with self.assertRaises(ReviewError):
                s.dispatch("list-audit-stacks", req)

    def test_native_picker_only_on_explicit_request(self):
        with tempfile.TemporaryDirectory() as tmp:
            s = self.session(tmp)
            req = {"revision":s.revision}
            picker = Mock()
            picker.poll.side_effect = [{"running":True}, {"running":False,"path":tmp}]
            with patch("cfn_drift.web_review.FolderPicker", return_value=picker) as factory:
                self.assertIn('id="choose-source-folder"', s.page())
                factory.assert_not_called()
                s.dispatch("folder-picker-start", {**req,"initial":tmp,"lang":"es"})
                self.assertEqual(s.dispatch("folder-picker-status",req), {"running":True})
                self.assertEqual(s.dispatch("folder-picker-status",req)["path"], tmp)
                self.assertIsNone(s.source_root)  # choosing is not linking
                self.assertIsNone(s.folder_picker)
                picker.close.assert_called_once()
                factory.assert_called_once_with(tmp,"es")


    def test_collapsible_audit_picker_markup(self):
        from cfn_drift.console_style import CONSOLE_CSS
        with tempfile.TemporaryDirectory() as tmp:
            page = self.session(tmp).page("es")
            # Search precedes the results disclosure; the audit action follows it.
            search = page.index('id="audit-stack-search"')
            results = page.index('id="audit-stack-results"')
            table = page.index('id="audit-stack"',results)
            run = page.index('id="run-audit"',table)
            self.assertLess(search,results)
            self.assertLess(results,table)
            self.assertLess(table,run)
            self.assertIn('<details id="audit-stack-results" class="audit-results-disclosure" open>',page)
            self.assertIn('id="audit-all-stacks"',page)
            self.assertIn('id="clear-audit-stacks"',page)
            self.assertIn('Resultados de stacks',page)
            self.assertIn('input[type="checkbox"]{appearance:auto;accent-color:var(--accent);width:16px',CONSOLE_CSS)
            self.assertIn('table-layout:fixed',CONSOLE_CSS)

    def test_diagnostic_inventory_and_multiple_verifications(self):
        with tempfile.TemporaryDirectory() as tmp:
            s=self.session(tmp)
            req={"revision":s.revision}
            rows=[{"LogicalResourceId":"Queue","ResourceType":"AWS::SQS::Queue","ResourceStatus":"CREATE_COMPLETE"},
                  {"LogicalResourceId":"Other","ResourceType":"AWS::SQS::Queue","ResourceStatus":"CREATE_COMPLETE"}]
            with patch.object(cli,"resources",return_value=rows):
                inventory=s.dispatch("diagnostic-inventory",{**req,"stack":"demo"})
            self.assertEqual(len(inventory["resources"]),2)
            aws=Mock()
            targets=[{"stack":"demo","logical":"Queue"},{"stack":"demo","logical":"Other"}]
            with patch.object(cli,"AWS",return_value=aws),patch.object(cli,"one_drift",side_effect=[DRIFT,cli.Failure("unsupported")]) as detect,patch("cfn_drift.web_review.load_original",return_value=TEMPLATE):
                s.dispatch("diagnostic-start",{**req,"mode":"verify","targets":targets})
                s.worker.join(2)
                result=s.dispatch("diagnostic-status",req)
            self.assertFalse(result["running"])
            self.assertEqual(len(result["results"]),2)
            self.assertEqual(result["results"][0]["status"],"MODIFIED")
            self.assertEqual(result["results"][0]["comparison"][0]["actual"]["value"],60)
            self.assertEqual(result["results"][1]["error"],"unsupported")
            self.assertEqual(detect.call_count,2)
            self.assertEqual(s.report,REPORT)

    def test_investigation_requires_supported_resource_and_cost_confirmation(self):
        with tempfile.TemporaryDirectory() as tmp:
            s=self.session(tmp);req={"revision":s.revision,"mode":"investigate"}
            s.diagnostic_resources[("demo","Queue")]={"stack":"demo","logical":"Queue","type":"AWS::SQS::Queue"}
            s.diagnostic_resources[("demo","Bucket")]={"stack":"demo","logical":"Bucket","type":"AWS::S3::Bucket"}
            with self.assertRaisesRegex(ReviewError,"SQS"):
                s.dispatch("diagnostic-start",{**req,"targets":[{"stack":"demo","logical":"Bucket"}]})
            with self.assertRaisesRegex(ReviewError,"charges"):
                s.dispatch("diagnostic-start",{**req,"targets":[{"stack":"demo","logical":"Queue"}],"log_group":"logs","since":"2026-01-01"})
            with self.assertRaisesRegex(ReviewError,"inventory"):
                s.dispatch("diagnostic-start",{**req,"targets":[{"stack":"demo","logical":"Unknown"}]})
            self.assertFalse(s.running)

    def test_diagnostic_cancellation_preserves_completed_results(self):
        with tempfile.TemporaryDirectory() as tmp:
            s=self.session(tmp);req={"revision":s.revision}
            rows=[{"stack":"demo","logical":v,"type":"AWS::SQS::Queue"} for v in ("Queue","Other")]
            s.diagnostic_resources.update({(r["stack"],r["logical"]):r for r in rows})
            started=threading.Event()
            def run(aws,stack,logical,*args):
                if logical=="Queue":
                    return {"events":[],"coverage":"test"}
                started.set()
                while not s.cancel_event.wait(0.01):
                    pass
                raise cli.AuditCancelled()
            with patch.object(cli,"AWS",return_value=Mock()),patch.object(cli,"investigate",side_effect=run):
                s.dispatch("diagnostic-start",{**req,"mode":"investigate","targets":rows})
                self.assertTrue(started.wait(1))
                s.dispatch("cancel",req)
                s.worker.join(2)
            result=s.dispatch("diagnostic-status",req)
            self.assertTrue(result["cancelled"])
            self.assertEqual(len(result["results"]),1)
            self.assertFalse(s.running)

    def test_diagnostic_shared_scope_and_result_containers(self):
        with tempfile.TemporaryDirectory() as tmp:
            page=self.session(tmp).page("es")
            for key in ("diagnostic-resources","diagnostic-search","diagnostic-resource-results","diagnostic-select-all","run-verify","run-investigate","verify-progress","investigate-progress"):
                self.assertIn('id="'+key+'"',page)
            self.assertNotIn('id="verify-stack"',page)
            self.assertNotIn('id="investigate-stack"',page)
            self.assertIn("Verificar recursos seleccionados",page)

    def test_global_source_change_preserves_audit_decisions_and_inventory(self):
        with tempfile.TemporaryDirectory() as tmp:
            s=self.session(tmp)
            s.source_root=Path(tmp)/"old";s.source_root.mkdir()
            new=Path(tmp)/"new";new.mkdir()
            folder=new/"staging";folder.mkdir()
            template=copy.deepcopy(TEMPLATE)
            template["Resources"]["Queue"]["Properties"]["VisibilityTimeout"]=70
            (folder/"demo.yaml").write_text(cli.yaml.safe_dump(template))
            s.evidence[("demo","Queue")]=DRIFT
            s.snapshots["demo"]=(TEMPLATE,None,None)
            s.staged[("demo","Queue","VisibilityTimeout")]={"present":True,"value":60}
            s.approved.add(("demo","Queue","VisibilityTimeout"))
            s.change_sets["demo"]="old"
            s.diagnostic_resources[("demo","Queue")]={"logical":"Queue"}
            s.diagnostic={"mode":"verify","results":[{"logical":"Queue"}]}
            before=s.revision
            with patch.object(s,"source_identity",return_value=("123456789012","development")),patch.object(cli,"one_drift") as detect:
                result=s.dispatch("source-config",{"revision":before,"root":str(new)})
                detect.assert_not_called()
            self.assertEqual(result["root"],str(new))
            self.assertNotEqual(result["revision"],before)
            self.assertEqual(s.report,REPORT)
            self.assertEqual(s.evidence[("demo","Queue")],DRIFT)
            self.assertEqual(s.snapshots["demo"],(TEMPLATE,template,"staging/demo.yaml"))
            self.assertEqual(s.staged[("demo","Queue","VisibilityTimeout")]["value"],60)
            self.assertFalse(s.approved)
            self.assertFalse(s.change_sets)
            self.assertIn(("demo","Queue"),s.diagnostic_resources)
            self.assertEqual(s.diagnostic["results"],[{"logical":"Queue"}])

    def test_link_same_directory_does_not_reset_approvals_or_revision(self):
        with tempfile.TemporaryDirectory() as tmp:
            s=self.session(tmp);s.source_root=Path(tmp)
            key=("demo","Queue","VisibilityTimeout")
            s.approved.add(key)
            old=s.revision
            result=s.dispatch("source-config",{"revision":old,"root":tmp})
            self.assertFalse(result["changed"])
            self.assertEqual(s.revision,old)
            self.assertIn(key,s.approved)

    def test_config_busy_is_non_destructive(self):
        with tempfile.TemporaryDirectory() as tmp:
            s=self.session(tmp);old=s.revision;s.running=True
            with self.assertRaises(ReviewError):
                s.dispatch("source-config",{"revision":old,"root":tmp})
            self.assertEqual(s.revision,old)
            self.assertTrue(s.running)
            self.assertEqual(s.report,REPORT)

    def test_global_settings_and_tool_help_markup(self):
        with tempfile.TemporaryDirectory() as tmp:
            s=self.session(tmp)
            page=s.page("es")
            self.assertIn('data-tab="settings"',page)
            self.assertIn('id="settings-menu"',page)
            self.assertIn('id="source-menu"',page)
            self.assertIn('Administrar carpeta en Configuración',page)
            self.assertIn('Cómo utilizar esta herramienta',page)
            for tab in ("home","audit","repair","verify","investigate","settings"):
                self.assertIn('data-tool-help="'+tab+'"',page)
            self.assertLess(page.index('id="audit-menu"'),page.index('id="source-menu"'))
            self.assertLess(page.index('id="settings-menu"'),page.index('id="source-root"'))


if __name__ == "__main__":
    unittest.main()
