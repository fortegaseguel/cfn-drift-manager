import json
import unittest
from unittest.mock import patch
from cfn_drift.cli import AWSFailure, Failure, resolve, build_plan, apply_plan, drift_summary, parse

ACCOUNT = "123456789012"
STACK = "arn:aws:cloudformation:us-east-1:123456789012:stack/demo/id"
URL = "https://sqs.us-east-1.amazonaws.com/123456789012/example-dlq.fifo"
SOURCE = "https://sqs.us-east-1.amazonaws.com/123456789012/example.fifo"
ARN = "arn:aws:sqs:us-east-1:123456789012:example-dlq.fifo"

class Fake:
    region = "us-east-1"
    def __init__(self, source=True, bad=False):
        self.source, self.bad = source, bad
        self.calls = []
        self.created = False
    def call(self, service, op, *args):
        self.calls.append((service,op,args))
        if op == "describe-stacks":
            return {"Stacks":[{"StackStatus":"CREATE_COMPLETE","StackId":STACK,
                               "StackName":"demo","Tags":[{"Key":"env","Value":"test"}]}]}
        if op == "get-caller-identity":
            return {"Account":ACCOUNT}
        if op == "detect-stack-resource-drift":
            return {"StackResourceDrift":{"ResourceType":"AWS::SQS::Queue",
                    "LogicalResourceId":"DLQ","PhysicalResourceId":URL,
                    "StackResourceDriftStatus":"IN_SYNC" if self.created else "DELETED"}}
        if op == "get-template":
            return {"TemplateBody":{"Resources":{"DLQ":{"Properties":{
                "QueueName":{"Fn::Sub":"example-dlq.fifo"},"FifoQueue":True,
                "Tags":[{"Key":"service","Value":"demo"}]}}}}}
        if op == "list-stack-resources":
            return {"StackResourceSummaries":[{"ResourceType":"AWS::SQS::Queue",
                    "LogicalResourceId":"Source","PhysicalResourceId":SOURCE}] if self.source else []}
        if op == "get-queue-attributes":
            if URL in args and not self.created:
                raise AWSFailure("AccessDenied" if self.bad else "AWS.SimpleQueueService.NonExistentQueue")
            return {"Attributes":{"RedrivePolicy":json.dumps({"deadLetterTargetArn":ARN,"maxReceiveCount":3})}}
        if op == "create-queue":
            self.created=True
            return {"QueueUrl":URL}
        if op == "list-dead-letter-source-queues":
            return {"queueUrls":[SOURCE]}
        raise AssertionError(op)

class Tests(unittest.TestCase):
    def test_resolve(self):
        self.assertEqual(resolve({"Fn::Sub":"${Env}-queue"},{"Env":"test"}),"test-queue")
        with self.assertRaises(Failure):
            resolve({"Fn::GetAtt":["Other","Arn"]},{})
    def test_plan_no_writes(self):
        aws=Fake()
        plan=build_plan(aws,STACK,"DLQ")
        self.assertEqual(plan["action"],"create_dlq")
        self.assertEqual(plan["attributes"],{"FifoQueue":"true"})
        self.assertEqual(plan["tags"],{"env":"test","service":"demo"})
        self.assertNotIn("create-queue",[c[1] for c in aws.calls])
    def test_apply_and_verify(self):
        aws=Fake()
        plan=build_plan(aws,STACK,"DLQ")
        with patch("cfn_drift.cli.time.sleep"):
            self.assertEqual(apply_plan(aws,plan)["status"],"IN_SYNC")
        self.assertEqual(sum(c[1]=="create-queue" for c in aws.calls),1)
    def test_no_source_refuses(self):
        with self.assertRaises(Failure):
            build_plan(Fake(source=False),STACK,"DLQ")
    def test_access_denied_refuses(self):
        with self.assertRaises(AWSFailure):
            build_plan(Fake(bad=True),STACK,"DLQ")
    def test_changed_plan_refuses(self):
        aws=Fake()
        plan=build_plan(aws,STACK,"DLQ")
        plan["tags"]["env"]="other"
        with self.assertRaises(Failure):
            apply_plan(aws,plan)
        self.assertFalse(aws.created)
    def test_audit_redacts_values(self):
        summary=drift_summary({"ResourceType":"AWS::SQS::Queue","LogicalResourceId":"DLQ",
            "StackResourceDriftStatus":"MODIFIED","ExpectedProperties":"secret",
            "PropertyDifferences":[{"PropertyPath":"/Tags","ActualValue":"secret"}]})
        self.assertNotIn("secret",json.dumps(summary))
    def test_repair_default_preview(self):
        self.assertFalse(parse(["repair","--region","us-east-1","--stack","demo","--resource","DLQ"]).apply)

if __name__ == "__main__":
    unittest.main()
