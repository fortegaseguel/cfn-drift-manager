import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from cfn_drift import cli
from cfn_drift.review import adopt_candidate, manual_resolution, ReviewError
from cfn_drift.reporting import metadata
from cfn_drift.web_review import ReviewSession


def tag(key, value):
    return {"Key": key, "Value": value}


def data(original, expected, actual):
    template = {"Parameters": {"Environment": {"Type": "String"}},
                "Resources": {"Queue": {"Type": "AWS::SQS::Queue", "Properties": {"Tags": original}}}}
    drift = {"ResourceType": "AWS::SQS::Queue", "StackResourceDriftStatus": "MODIFIED",
             "ExpectedProperties": json.dumps({"Tags": expected}),
             "ActualProperties": json.dumps({"Tags": actual}),
             "PropertyDifferences": [{"PropertyPath": "/Tags/0/Value", "DifferenceType": "NOT_EQUAL",
                                      "ExpectedValue": "old", "ActualValue": "new"}]}
    return drift, template


class TagReviewTests(unittest.TestCase):
    def test_order_inherited_unchanged_and_intrinsic_unchanged(self):
        source = [tag("service", "old"), tag("environment", {"Ref":"Environment"})]
        expected = [tag("environment","prod"), tag("service","old"), tag("project","example")]
        actual = [tag("project","example"), tag("service","new"), tag("environment","prod")]
        drift, template = data(source, expected, actual)
        candidate, changes = adopt_candidate(drift, template, "Queue", stack_tags=[tag("project","example")])
        self.assertEqual(candidate["Resources"]["Queue"]["Properties"]["Tags"],
                         [tag("service","new"), tag("environment",{"Ref":"Environment"})])
        self.assertEqual([c["tag"] for c in changes],["service"])
        self.assertEqual(template["Resources"]["Queue"]["Properties"]["Tags"],source)

    def test_new_tag_adopted_but_not_inherited_or_reserved(self):
        source = [tag("service","example")]
        drift, template = data(source, source, [tag("owner","team"),*source])
        candidate, changes = adopt_candidate(drift, template, "Queue")
        self.assertEqual(candidate["Resources"]["Queue"]["Properties"]["Tags"],source+[tag("owner","team")])
        self.assertEqual(changes[0]["action"],"add")
        with self.assertRaises(ReviewError):
            adopt_candidate(drift, template, "Queue", stack_tags=[tag("owner","team")])
        reserved, template = data(source, source, source+[tag("aws:managed","x")])
        with self.assertRaises(ReviewError):
            adopt_candidate(reserved, template, "Queue")

    def test_inherited_and_ref_have_explicit_guidance(self):
        source = [tag("environment",{"Ref":"Environment"}), tag("service","example")]
        expected = [tag("project","old"),tag("environment","prod"),tag("service","example")]
        actual = [tag("environment","stage"),tag("project","new"),tag("service","example")]
        drift, template = data(source,expected,actual)
        with self.assertRaises(ReviewError):
            adopt_candidate(drift,template,"Queue",stack_tags=[tag("project","old")])
        evidence = manual_resolution(drift,template,"Queue",{"Tags":[tag("project","old")]},"test","us-east-1","demo")
        changes = {x["tag"]:x for x in evidence["tag_changes"]}
        self.assertEqual(changes["environment"]["parameter"],"Environment")
        self.assertEqual(changes["environment"]["proposed_parameter_value"],"stage")
        self.assertEqual(changes["project"]["stack_tag"],"old")
        self.assertIn("Inherited stack tag",changes["project"]["reason"])
        self.assertEqual(evidence["kind"],"manual-review")

    def test_order_only_and_removed_tag_manual(self):
        source = [tag("a","1"),tag("b","2")]
        drift, template = data(source,source,list(reversed(source)))
        with self.assertRaisesRegex(ReviewError,"ordering"):
            adopt_candidate(drift,template,"Queue")
        drift, template = data(source,source,[tag("b","2")])
        with self.assertRaises(ReviewError):
            adopt_candidate(drift,template,"Queue")

    def test_manual_plan_save_and_no_aws_write(self):
        source = [tag("environment",{"Ref":"Environment"})]
        drift, template = data(source,[tag("environment","prod")],[tag("environment","stage")])
        report = [{"stack":"demo","resources":[{"logical_id":"Queue","type":"AWS::SQS::Queue","status":"MODIFIED","differences":[]}]}]
        with tempfile.TemporaryDirectory() as tmp:
            aws = Mock(profile="test",region="us-east-1")
            session = ReviewSession(aws,report,metadata("test","us-east-1","demo"),tmp,cli)
            req = {"key":"0:0","revision":session.revision}
            with patch.object(session,"fresh",return_value=(drift,template,template["Resources"]["Queue"])), patch.object(cli,"stack_info",return_value={"Tags":[]}), patch.object(cli,"apply_plan") as apply:
                with self.assertRaises(ReviewError):
                    session.dispatch("plan",{**req,"direction":"adopt"})
                plan = session.dispatch("plan",{**req,"direction":"manual"})
                self.assertEqual(plan["preview"]["tag_changes"][0]["parameter"],"Environment")
                self.assertFalse(list(Path(tmp).iterdir()))
                result = session.dispatch("apply",{**req,"plan":plan["id"],"confirmation":plan["confirmation"]})
                path = Path(result["result"]["path"])
                self.assertTrue(path.name.startswith("manual-review-"))
                self.assertEqual(path.stat().st_mode & 0o777,0o600)
                self.assertEqual(json.loads(path.read_text())["kind"],"manual-review")
                apply.assert_not_called()

    def test_manual_stale_state_rejected(self):
        source = [tag("env",{"Ref":"Environment"})]
        drift, template = data(source,[tag("env","prod")],[tag("env","stage")])
        changed=copy.deepcopy(drift)
        changed["ActualProperties"]=json.dumps({"Tags":[tag("env","different")]})
        report=[{"stack":"demo","resources":[{"logical_id":"Queue","type":"AWS::SQS::Queue","status":"MODIFIED","differences":[]}]}]
        with tempfile.TemporaryDirectory() as tmp:
            session=ReviewSession(Mock(profile="test",region="us-east-1"),report,metadata("test","us-east-1","demo"),tmp,cli)
            req={"key":"0:0","revision":session.revision}
            with patch.object(session,"fresh",side_effect=[(drift,template,template["Resources"]["Queue"]),(changed,template,template["Resources"]["Queue"])]),patch.object(cli,"stack_info",return_value={"Tags":[]}):
                plan=session.dispatch("plan",{**req,"direction":"manual"})
                with self.assertRaises(ReviewError):
                    session.dispatch("apply",{**req,"plan":plan["id"],"confirmation":plan["confirmation"]})
                self.assertFalse(list(Path(tmp).iterdir()))


if __name__ == "__main__":
    unittest.main()
