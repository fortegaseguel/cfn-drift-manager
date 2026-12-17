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
            with self.assertRaisesRegex(ReviewError,"Resolve all"):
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
            ready={"Status":"CREATE_COMPLETE","ExecutionStatus":"AVAILABLE","Changes":[]}
            s.aws.call.return_value=ready
            req={"revision":s.revision,"token":"token","confirmation":"DEPLOY"}
            with self.assertRaises(ReviewError):
                s.dispatch("reconcile-execute",req)
            s.dispatch("reconcile-preview",req)
            with self.assertRaises(ReviewError):
                s.dispatch("reconcile-execute",{**req,"confirmation":"wrong"})
            result=s.dispatch("reconcile-execute",req)
            self.assertEqual(result["results"][0]["status"],"EXECUTION_REQUESTED")
            self.assertEqual(s.aws.call.call_args.args[:2],("cloudformation","execute-change-set"))
