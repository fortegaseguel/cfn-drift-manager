import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from cfn_drift import cli, reconcile, local_source
from cfn_drift.review import ReviewError
from cfn_drift.reporting import metadata
from cfn_drift.web_review import ReviewSession

STACK = "arn:aws:cloudformation:us-east-1:123456789012:stack/demo-stack/id"
TEMPLATE = {"Resources":{"Queue":{"Type":"AWS::SQS::Queue","Properties":{"VisibilityTimeout":30,"DelaySeconds":0}}}}
DRIFT = {"LogicalResourceId":"Queue","ResourceType":"AWS::SQS::Queue","StackResourceDriftStatus":"MODIFIED",
         "ExpectedProperties":'{"VisibilityTimeout":30,"DelaySeconds":0}',"ActualProperties":'{"VisibilityTimeout":60,"DelaySeconds":5}',
         "PropertyDifferences":[{"PropertyPath":"/VisibilityTimeout","DifferenceType":"NOT_EQUAL"},{"PropertyPath":"/DelaySeconds","DifferenceType":"NOT_EQUAL"}]}
REPORT = [{"stack":STACK,"resources":[cli.drift_summary(DRIFT)]}]

class ReconcileTests(unittest.TestCase):
    def session(self,tmp):
        aws = Mock(profile="Dev",region="us-east-1")
        aws.list_profiles.return_value=["Dev"]
        s=ReviewSession(aws,copy.deepcopy(REPORT),metadata("Dev","us-east-1",STACK),tmp,cli,templates_dir=tmp)
        s.evidence[(STACK,"Queue")]=DRIFT
        s.snapshots[STACK]=(TEMPLATE,None,None)
        return s

    def test_normalized_matching(self):
        self.assertGreater(local_source.match_score(Path("staging/DEMO_stack.yml"),"demo-stack"),0)
        self.assertGreater(local_source.match_score(Path("dev/demostack.yml"),"demo-stack"),0)

    def test_scope_and_stage_from_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            s=self.session(tmp);req={"revision":s.revision,"key":"0:0"}
            self.assertEqual(s.scope([STACK,STACK]),[STACK])
            with patch.object(cli,"one_drift") as detect:
                rows=s.dispatch("reconcile-review",req)["rows"]
                self.assertEqual(len(rows),2)
                s.dispatch("reconcile-stage",{**req,"property":"VisibilityTimeout","direction":"actual"})
                s.dispatch("reconcile-stage",{**req,"property":"DelaySeconds","direction":"manual","manual":{"present":True,"value":10}})
                self.assertEqual(s.candidates()[STACK]["Resources"]["Queue"]["Properties"],{"VisibilityTimeout":60,"DelaySeconds":10})
                detect.assert_not_called()
            self.assertEqual(TEMPLATE["Resources"]["Queue"]["Properties"]["VisibilityTimeout"],30)

    def test_incomplete_drift_refuses_deploy(self):
        with tempfile.TemporaryDirectory() as tmp:
            s=self.session(tmp);req={"revision":s.revision,"key":"0:0"}
            s.dispatch("reconcile-stage",{**req,"property":"VisibilityTimeout","direction":"deployed"})
            s.dispatch("reconcile-approve",{**req,"stack":STACK,"logical":"Queue","property":"VisibilityTimeout","approved":True})
            with self.assertRaisesRegex(ReviewError,"Resolve and approve all"):
                s.dispatch("reconcile-deploy",req)
            s.aws.call.assert_not_called()

    def test_new_template_and_overwrite_backup(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            path=reconcile.create_local(root,"project/staging/demo.yml",TEMPLATE,"development",cli.TemplateLoader)
            with self.assertRaises(FileExistsError):
                reconcile.create_local(root,path,TEMPLATE,"development",cli.TemplateLoader)
            altered=copy.deepcopy(TEMPLATE);altered["Resources"]["Queue"]["Properties"]["VisibilityTimeout"]=60
            r=reconcile.replace_local(root,path,altered,TEMPLATE,cli.TemplateLoader)
            self.assertEqual(local_source.load_file(root,path,cli.TemplateLoader),altered)
            self.assertTrue((root/r["backup"]).exists())
            with self.assertRaises(ReviewError):
                reconcile.replace_local(root,path,TEMPLATE,TEMPLATE,cli.TemplateLoader)
            with self.assertRaises(ReviewError):
                reconcile.create_local(root,"../oops.yml",TEMPLATE,"development",cli.TemplateLoader)

    def test_change_set_drift_aware_and_previous_parameters(self):
        aws=Mock()
        def call(*args):
            self.assertIn("REVERT_DRIFT",args)
            self.assertEqual(json.loads(args[args.index("--parameters")+1]),[{"ParameterKey":"Env","UsePreviousValue":True}])
            self.assertEqual(json.loads(Path(args[args.index("--template-body")+1][7:]).read_text()),TEMPLATE)
            return {"Id":"preview"}
        aws.call.side_effect=call
        self.assertEqual(reconcile.prepare_change_set(aws,STACK,TEMPLATE,{"Parameters":[{"ParameterKey":"Env"}]}),"preview")

    def test_execute_requires_exact_preview_and_confirmation(self):
        with tempfile.TemporaryDirectory() as tmp:
            s=self.session(tmp);s.change_sets={STACK:"preview"};s.deploy_token="token"
            ready={"Status":"CREATE_COMPLETE","ExecutionStatus":"AVAILABLE","Changes":[],"StackId":STACK}
            s.deploy_context={"profile":"Dev","region":"us-east-1","account":"123456789012"}
            s.deploy_stack_ids={STACK:STACK}
            s.aws.call.side_effect=lambda *args: {"Account":"123456789012"} if args[:2]==("sts","get-caller-identity") else ready
            req={"revision":s.revision,"token":"token","confirmation":"DEPLOY"}
            with self.assertRaises(ReviewError):
                s.dispatch("reconcile-execute",req)
            s.dispatch("reconcile-preview",req)
            with self.assertRaises(ReviewError):
                s.dispatch("reconcile-execute",{**req,"confirmation":"wrong"})
            result=s.dispatch("reconcile-execute",req)
            self.assertEqual(result["results"][0]["status"],"EXECUTION_REQUESTED")
            self.assertEqual(s.aws.call.call_args.args[:2],("cloudformation","execute-change-set"))

    def test_independent_stack_approval_limits_deployment(self):
        other = STACK.replace("demo-stack/id","other-stack/id2")
        with tempfile.TemporaryDirectory() as tmp:
            s=self.session(tmp)
            s.report.append({"stack":other,"resources":[cli.drift_summary(DRIFT)]})
            s.evidence[(other,"Queue")]=DRIFT
            s.snapshots[other]=(TEMPLATE,None,None)
            req={"revision":s.revision}
            for key in ("0:0","1:0"):
                for prop in ("VisibilityTimeout","DelaySeconds"):
                    s.dispatch("reconcile-stage",{**req,"key":key,"property":prop,"direction":"deployed"})
            self.assertFalse(any(r["approved"] for r in s.pending()))
            with self.assertRaisesRegex(ReviewError,"Approve at least"):
                s.dispatch("reconcile-deploy",req)
            s.dispatch("reconcile-approve",{**req,"stack":STACK,"approved":True})
            self.assertEqual(set(s.approved_candidates()),{STACK})
            s.dispatch("reconcile-approve",{**req,"stack":other,"approved":True})
            s.dispatch("reconcile-approve",{**req,"stack":other,"approved":False})
            with patch("cfn_drift.web_review.load_original",return_value=TEMPLATE),patch.object(cli,"one_drift",return_value=DRIFT),patch.object(cli,"stack_info",return_value={"StackId":STACK}),patch.object(s,"source_identity",return_value=("123456789012","development")),patch.object(reconcile,"prepare_change_set",return_value="approved-change-set") as prepare:
                result=s.dispatch("reconcile-deploy",req)
                self.assertEqual(result["previews"],{STACK:"approved-change-set"})
                prepare.assert_called_once()
                self.assertEqual(prepare.call_args.args[1],STACK)
            self.assertEqual(len(s.pending()),4)
            self.assertFalse(any(r["approved"] for r in s.pending() if r["stack"]==other))

    def test_property_approval_and_edited_decision_invalidates_preview(self):
        with tempfile.TemporaryDirectory() as tmp:
            s=self.session(tmp);req={"revision":s.revision,"key":"0:0"}
            for prop in ("VisibilityTimeout","DelaySeconds"):
                s.dispatch("reconcile-stage",{**req,"property":prop,"direction":"actual"})
            s.dispatch("reconcile-approve",{**req,"stack":STACK,"logical":"Queue","property":"VisibilityTimeout","approved":True})
            self.assertEqual(s.approved_candidates()[STACK]["Resources"]["Queue"]["Properties"],{"VisibilityTimeout":60,"DelaySeconds":0})
            s.change_sets={STACK:"old-preview"}
            s.dispatch("reconcile-stage",{**req,"property":"VisibilityTimeout","direction":"deployed"})
            self.assertFalse(s.approved)
            self.assertFalse(s.change_sets)
            with self.assertRaisesRegex(ReviewError,"Approve at least"):
                s.approved_candidates()

    def test_approval_rejects_nonexistent_decision(self):
        with tempfile.TemporaryDirectory() as tmp:
            s=self.session(tmp)
            with self.assertRaisesRegex(ReviewError,"Decision not staged"):
                s.dispatch("reconcile-approve",{"revision":s.revision,"stack":STACK,"approved":True})

    def test_save_writes_only_approved_stack(self):
        other = STACK.replace("demo-stack/id","other-stack/id2")
        with tempfile.TemporaryDirectory() as tmp:
            s=self.session(tmp)
            s.report.append({"stack":other,"resources":[cli.drift_summary(DRIFT)]})
            s.evidence[(other,"Queue")]=DRIFT
            s.snapshots[other]=(TEMPLATE,None,None)
            req={"revision":s.revision}
            for key in ("0:0","1:0"):
                s.dispatch("reconcile-stage",{**req,"key":key,"property":"VisibilityTimeout","direction":"actual"})
            s.dispatch("reconcile-approve",{**req,"stack":STACK,"approved":True})
            with patch.object(s,"source_identity",return_value=("123456789012","development")):
                saved=s.dispatch("reconcile-save",{**req,"paths":{STACK:"project/staging/approved.yml",other:"project/staging/unapproved.yml"}})
            self.assertEqual(len(saved["saved"]),1)
            self.assertTrue((Path(tmp)/"project/staging/approved.yml").is_file())
            self.assertFalse((Path(tmp)/"project/staging/unapproved.yml").exists())

    def test_local_template_outputs_are_yaml_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            with self.assertRaisesRegex(ReviewError,"YAML"):
                reconcile.create_local(root,"staging/demo.json",TEMPLATE,"development",cli.TemplateLoader)
            self.assertFalse((root/"staging").exists())
            template=copy.deepcopy(TEMPLATE)
            template["Resources"]["Queue"]["Properties"]["QueueName"]={"Fn::Sub":"${AWS::StackName}-queue"}
            created=reconcile.create_local(root,"staging/demo.yaml",template,"development",cli.TemplateLoader)
            self.assertEqual(local_source.load_file(root,created,cli.TemplateLoader),template)
            self.assertIn("Fn::Sub:",(root/created).read_text())
            original=root/"staging/legacy.json"
            original.write_text(json.dumps(template))
            with self.assertRaisesRegex(ReviewError,"YAML"):
                reconcile.replace_local(root,"staging/legacy.json",template,template,cli.TemplateLoader)
            self.assertEqual(json.loads(original.read_text()),template)

    def test_tag_approval_saves_to_chosen_external_yaml(self):
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as dest:
            s=self.session(tmp);req={"revision":s.revision,"key":"0:0"}
            template=copy.deepcopy(TEMPLATE)
            tags=[{"Key":"environment","Value":"dev"}]
            template["Resources"]["Queue"]["Properties"]["Tags"]=tags
            drift=copy.deepcopy(DRIFT)
            drift["ExpectedProperties"]=json.dumps({"Tags":tags})
            drift["ActualProperties"]=json.dumps({"Tags":[{"Key":"environment","Value":"old"}]})
            drift["PropertyDifferences"]=[{"PropertyPath":"/Tags/0/Value","DifferenceType":"NOT_EQUAL"}]
            s.snapshots[STACK]=(template,None,None)
            s.evidence[(STACK,"Queue")]=drift
            s.report[0]["resources"]=[cli.drift_summary(drift)]
            final=[{"Key":"environment","Value":"staging"}]
            result=s.dispatch("reconcile-stage",{**req,"property":"Tags","direction":"manual","manual":{"present":True,"value":final},"approve":True})
            self.assertTrue(result["pending"][0]["approved"])
            self.assertEqual(len(s.dispatch("reconcile-pending",req)["stacks"]),1)
            targets={STACK:{"directory":dest,"filename":"chosen.yaml"}}
            result=s.dispatch("reconcile-save",{**req,"destinations":targets})
            path=Path(dest)/"chosen.yaml"
            self.assertEqual(result["saved"][0]["path"],str(path))
            self.assertEqual(local_source.load_file(Path(dest),"chosen.yaml",cli.TemplateLoader)["Resources"]["Queue"]["Properties"]["Tags"],final)
            with self.assertRaises(ReviewError):
                s.dispatch("reconcile-save",{**req,"destinations":targets})
            with self.assertRaises(ReviewError):
                s.dispatch("reconcile-save",{**req,"destinations":{STACK:{"directory":dest,"filename":"bad.json"}}})
            with patch("cfn_drift.web_review.load_original",return_value=template),patch.object(cli,"one_drift",return_value=drift),patch.object(cli,"stack_info",return_value={"StackId":STACK}),patch.object(s,"source_identity",return_value=("123456789012","development")),patch.object(reconcile,"prepare_change_set",return_value="preview") as prepare:
                result=s.dispatch("reconcile-deploy",req)
                self.assertEqual(result["context"],{"profile":"Dev","region":"us-east-1","account":"123456789012"})
                self.assertEqual(prepare.call_args.args[1],STACK)
                with patch.object(s,"source_identity",return_value=("999999999999","production")):
                    with self.assertRaisesRegex(ReviewError,"context changed"):
                        s.dispatch("reconcile-execute",{**req,"token":result["token"],"confirmation":"DEPLOY"})

    def test_deploy_refuses_stack_in_another_account(self):
        with tempfile.TemporaryDirectory() as tmp:
            s=self.session(tmp);req={"revision":s.revision,"key":"0:0"}
            for prop in ("VisibilityTimeout","DelaySeconds"):
                s.dispatch("reconcile-stage",{**req,"property":prop,"direction":"actual","approve":True})
            with patch.object(s,"source_identity",return_value=("999999999999","production")),patch.object(reconcile,"prepare_change_set") as prepare:
                with self.assertRaisesRegex(ReviewError,"account or region"):
                    s.dispatch("reconcile-deploy",req)
                prepare.assert_not_called()
