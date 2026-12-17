"""Conservative CloudFormation drift CLI; AWS CLI credentials are inherited."""
import argparse
import json
import os
import re
import subprocess
import sys
import time
from urllib.parse import urlparse

import yaml

from .display import show_audit
from .reporting import metadata, report_path, write_report
from .progress import AuditProgress

class Failure(Exception):
    pass

class AWSFailure(Failure):
    pass

class AuditCancelled(Exception):
    pass


class AWS:
    def __init__(self, profile, region, cancel_event=None):
        self.profile, self.region = profile, region
        self.cancel_event = cancel_event

    def list_profiles(self):
        # Local AWS CLI configuration only; no credential values or API calls.
        p = subprocess.run(["aws", "configure", "list-profiles", "--no-cli-pager"],
                           capture_output=True, text=True, env={**os.environ, "AWS_PAGER": ""},
                           timeout=10)
        if p.returncode:
            raise AWSFailure(p.stderr.strip() or "Could not list AWS profiles")
        return sorted(set(line.strip() for line in p.stdout.splitlines() if line.strip()), key=str.casefold)

    def check_cancelled(self):
        if self.cancel_event is not None and self.cancel_event.is_set():
            raise AuditCancelled("Audit cancelled locally")

    def _run(self, command):
        env = {**os.environ, "AWS_PAGER": ""}
        if self.cancel_event is None:
            return subprocess.run(command, capture_output=True, text=True, env=env)
        self.check_cancelled()
        # Only the read-only UI audit uses cancellable subprocesses.
        with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              text=True, env=env) as process:
            while True:
                if self.cancel_event.is_set():
                    process.terminate()
                    try:
                        process.communicate(timeout=2)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.communicate()
                    raise AuditCancelled("Audit cancelled locally")
                try:
                    stdout, stderr = process.communicate(timeout=.25)
                except subprocess.TimeoutExpired:
                    continue
                self.check_cancelled()
                return subprocess.CompletedProcess(command, process.returncode, stdout, stderr)

    def pause(self, seconds):
        if self.cancel_event is None:
            time.sleep(seconds)
        elif self.cancel_event.wait(seconds):
            self.check_cancelled()

    def call(self, service, operation, *args):
        command = ["aws", service, operation, "--region", self.region,
                   "--output", "json", "--no-cli-pager", *args]
        if self.profile:
            command += ["--profile", self.profile]
        p = self._run(command)
        if p.returncode:
            raise AWSFailure(p.stderr.strip() or "AWS CLI failed")
        return json.loads(p.stdout) if p.stdout.strip() else {}

def j(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True)

def emit(value):
    print(json.dumps(value, indent=2, ensure_ascii=False, default=str))

def stack_info(aws, stack):
    return aws.call("cloudformation", "describe-stacks", "--stack-name", stack)["Stacks"][0]

def resources(aws, stack):
    return aws.call("cloudformation", "list-stack-resources", "--stack-name", stack)["StackResourceSummaries"]

def one_drift(aws, stack, logical):
    return aws.call("cloudformation", "detect-stack-resource-drift", "--stack-name", stack,
                    "--logical-resource-id", logical)["StackResourceDrift"]

def wait_drift(aws, stack, timeout=600, progress=None):
    if progress:
        progress.stage("Starting drift detection", stack)
    started = aws.call("cloudformation", "detect-stack-drift", "--stack-name", stack)
    deadline = time.monotonic() + timeout
    if progress:
        progress.stage("Waiting for CloudFormation", stack)
    while True:
        result = aws.call("cloudformation", "describe-stack-drift-detection-status",
                          "--stack-drift-detection-id", started["StackDriftDetectionId"])
        status = result["DetectionStatus"]
        if status == "DETECTION_COMPLETE":
            break
        if status == "DETECTION_FAILED":
            raise Failure(result.get("DetectionStatusReason", status))
        if time.monotonic() >= deadline:
            raise Failure("Drift detection timed out")
        if getattr(aws, "cancel_event", None) is not None and hasattr(aws, "pause"):
            aws.pause(3)
        else:
            time.sleep(3)
    if progress:
        progress.stage("Fetching drift results", stack)
    return aws.call("cloudformation", "describe-stack-resource-drifts",
                    "--stack-name", stack)["StackResourceDrifts"]

def drift_summary(d):
    # Never export actual/expected property values, which may be sensitive.
    return {"logical_id": d["LogicalResourceId"], "type": d["ResourceType"],
            "status": d["StackResourceDriftStatus"],
            "differences": [{"path": p.get("PropertyPath"), "kind": p.get("DifferenceType")}
                            for p in d.get("PropertyDifferences", [])]}

def audit(aws, stack, visited, progress=None, capture=None):
    if stack in visited:
        return []
    visited.add(stack)
    entry = {"stack": stack, "resources": []}
    inventory = []
    errors = []
    if progress:
        progress.stage("Listing resources", stack)
    try:
        inventory = resources(aws, stack)
    except Failure as exc:
        errors.append("Resource inventory: " + str(exc))
    children = [r["PhysicalResourceId"] for r in inventory
                if r["ResourceType"] == "AWS::CloudFormation::Stack" and r.get("PhysicalResourceId")]
    if progress:
        progress.discover(children)
    found = {}
    try:
        raw = wait_drift(aws, stack, progress=progress)
        if capture is not None:
            capture.update({(stack, d["LogicalResourceId"]): d for d in raw})
        found = {d["LogicalResourceId"]: drift_summary(d) for d in raw}
    except Failure as exc:
        errors.append("Drift detection: " + str(exc))
    # Inventory resources even if CloudFormation omits them from drift detection.
    for r in inventory:
        logical = r["LogicalResourceId"]
        if logical not in found:
            found[logical] = {"logical_id": logical, "type": r["ResourceType"],
                              "status": "NOT_CHECKED", "differences": []}
        if r.get("PhysicalResourceId"):
            found[logical]["physical_id"] = r["PhysicalResourceId"]
    entry["resources"] = sorted(found.values(), key=lambda r: r["logical_id"])
    if errors:
        entry["error"] = "; ".join(errors)
    result = [entry]
    if progress:
        progress.complete(stack, error=bool(errors))
    for child in children:
        result += audit(aws, child, visited, progress, capture)
    return result


class TemplateLoader(yaml.SafeLoader):
    pass

def intrinsic(loader, suffix, node):
    if isinstance(node, yaml.ScalarNode):
        value = loader.construct_scalar(node)
    elif isinstance(node, yaml.SequenceNode):
        value = loader.construct_sequence(node, deep=True)
    else:
        value = loader.construct_mapping(node, deep=True)
    if suffix == "GetAtt" and isinstance(value, str) and "." in value:
        value = value.split(".", 1)
    return {suffix if suffix in ("Ref", "Condition") else "Fn::" + suffix: value}

TemplateLoader.add_multi_constructor("!", intrinsic)

def resolve(value, refs):
    if isinstance(value, list):
        return [resolve(v, refs) for v in value]
    if not isinstance(value, dict):
        return value
    if set(value) == {"Ref"}:
        if value["Ref"] not in refs:
            raise Failure("Unresolved Ref: " + str(value["Ref"]))
        return refs[value["Ref"]]
    if set(value) == {"Fn::Sub"}:
        spec = value["Fn::Sub"]
        local = dict(refs)
        if isinstance(spec, list):
            spec, overrides = spec
            local.update({k: resolve(v, refs) for k,v in overrides.items()})
        def substitute(m):
            name = m.group(1)
            if name.startswith("!"):
                return "${" + name[1:] + "}"
            if name not in local:
                raise Failure("Unresolved substitution: " + name)
            return str(local[name])
        return re.sub(r"\$\{([^}]+)\}", substitute, spec)
    if any(k == "Ref" or k.startswith("Fn::") for k in value):
        raise Failure("Unsupported intrinsic; manual review required")
    return {k: resolve(v, refs) for k,v in value.items()}

def attributes(aws, url):
    return aws.call("sqs", "get-queue-attributes", "--queue-url", url,
                    "--attribute-names", "All")["Attributes"]

def missing_queue(aws, url):
    try:
        attributes(aws, url)
    except AWSFailure as exc:
        if "NonExistentQueue" in str(exc) or "QueueDoesNotExist" in str(exc):
            return True
        raise
    return False

SQS_ATTRS = {"FifoQueue", "ContentBasedDeduplication", "VisibilityTimeout",
             "MessageRetentionPeriod", "ReceiveMessageWaitTimeSeconds", "DelaySeconds",
             "MaximumMessageSize", "DeduplicationScope", "FifoThroughputLimit",
             "SqsManagedSseEnabled", "KmsMasterKeyId", "KmsDataKeyReusePeriodSeconds",
             "RedriveAllowPolicy"}

def scalar(v):
    return str(v).lower() if isinstance(v, bool) else j(v) if isinstance(v, (dict,list)) else str(v)

def tag_map(tags):
    return {x["Key"]: str(x["Value"]) for x in tags if not x["Key"].startswith("aws:")}

def build_plan(aws, stack, logical):
    info = stack_info(aws, stack)
    if info["StackStatus"] not in {"CREATE_COMPLETE", "UPDATE_COMPLETE", "UPDATE_ROLLBACK_COMPLETE", "IMPORT_COMPLETE"}:
        raise Failure("Stack is not in a supported stable state")
    identity = aws.call("sts", "get-caller-identity")
    stack_id = info["StackId"]
    d = one_drift(aws, stack_id, logical)
    if d["ResourceType"] != "AWS::SQS::Queue":
        raise Failure("Only SQS remediation is implemented")
    url = d["PhysicalResourceId"]
    parsed = urlparse(url)
    parts = parsed.path.strip("/").split("/")
    if parsed.scheme != "https" or len(parts) != 2 or parts[0] != identity["Account"]:
        raise Failure("Unexpected physical resource URL or account")
    name = parts[1]
    base = {"account": identity["Account"], "region": aws.region, "stack": stack_id,
            "logical_id": logical, "url": url, "name": name}
    status = d["StackResourceDriftStatus"]
    if status == "IN_SYNC":
        return {**base, "action": "none"}
    if status == "MODIFIED":
        if not all(p.get("PropertyPath","").startswith("/Tags") for p in d.get("PropertyDifferences", [])):
            raise Failure("Only tag-only SQS modifications are supported")
        expected = tag_map(json.loads(d["ExpectedProperties"]).get("Tags", []))
        actual = aws.call("sqs", "list-queue-tags", "--queue-url", url).get("Tags", {})
        # Do not remove external tags or silently overwrite an unrelated configuration.
        if set(actual) - set(expected) - {k for k in actual if k.startswith("aws:")}:
            raise Failure("Unexpected external tags; manual review required")
        tags = {k:v for k,v in expected.items() if actual.get(k) != v}
        if not tags:
            raise Failure("No actionable tag difference")
        return {**base, "action": "tag", "tags": tags}
    if status != "DELETED":
        raise Failure("Unsupported drift state: " + status)
    if not missing_queue(aws, url):
        raise Failure("Resource already exists; re-audit before proceeding")
    refs = {p["ParameterKey"]: p["ParameterValue"] for p in info.get("Parameters", [])}
    arn_parts = stack_id.split(":")
    refs.update({"AWS::AccountId": identity["Account"], "AWS::Region": aws.region,
                 "AWS::StackName": info["StackName"], "AWS::StackId": stack_id,
                 "AWS::Partition": arn_parts[1]})
    body = aws.call("cloudformation", "get-template", "--stack-name", stack_id,
                    "--template-stage", "Processed")["TemplateBody"]
    template = yaml.load(body, Loader=TemplateLoader) if isinstance(body,str) else body
    resource = template["Resources"][logical]
    props = resolve(resource["Properties"], refs)
    if props.get("QueueName") != name:
        raise Failure("Physical queue name does not match template")
    unknown = set(props) - SQS_ATTRS - {"QueueName", "Tags"}
    if unknown:
        raise Failure("Unsupported SQS properties: " + ", ".join(sorted(unknown)))
    # Require an existing same-stack queue referencing this ARN as its DLQ.
    target = f"arn:{arn_parts[1]}:sqs:{aws.region}:{identity['Account']}:{name}"
    sources = []
    for r in resources(aws, stack_id):
        if r["ResourceType"] != "AWS::SQS::Queue" or r["LogicalResourceId"] == logical:
            continue
        source = r.get("PhysicalResourceId")
        if not source or missing_queue(aws, source):
            continue
        a = attributes(aws, source)
        if json.loads(a.get("RedrivePolicy", "{}")).get("deadLetterTargetArn") == target:
            sources.append(source)
    if not sources:
        raise Failure("No existing same-stack source queue points to this DLQ; refusing recreation")
    tags = tag_map(info.get("Tags", []))
    tags.update(tag_map(props.get("Tags", [])))
    return {**base, "action": "create_dlq", "attributes": {k: scalar(v) for k,v in props.items() if k in SQS_ATTRS},
            "tags": tags, "sources": sorted(sources)}

def apply_plan(aws, plan):
    if plan["action"] == "none":
        return {"status":"IN_SYNC"}
    fresh = build_plan(aws, plan["stack"], plan["logical_id"])
    if fresh != plan:
        raise Failure("State changed since planning; generate a new plan")
    if plan["action"] == "create_dlq":
        options = ["--queue-name", plan["name"], "--attributes", j(plan["attributes"])]
        if plan["tags"]:
            options += ["--tags", j(plan["tags"])]
        result = aws.call("sqs", "create-queue", *options)
        if result["QueueUrl"] != plan["url"]:
            raise Failure("Created queue URL differs from original; manual inspection required")
        time.sleep(2)
        actual = aws.call("sqs", "list-dead-letter-source-queues", "--queue-url", plan["url"])
        if not set(plan["sources"]) <= set(actual.get("queueUrls", [])):
            raise Failure("DLQ association verification failed; do not retry blindly")
    elif plan["action"] == "tag":
        aws.call("sqs", "tag-queue", "--queue-url", plan["url"], "--tags", j(plan["tags"]))
    else:
        raise Failure("Unknown plan")
    return drift_summary(one_drift(aws, plan["stack"], plan["logical_id"]))

def investigate(aws, stack, logical, log_group=None, since=None):
    item = next((r for r in resources(aws, stack) if r["LogicalResourceId"] == logical), None)
    if not item or item["ResourceType"] != "AWS::SQS::Queue":
        raise Failure("Investigation currently supports SQS queues only")
    url = item["PhysicalResourceId"]
    if log_group:
        from datetime import datetime, timezone
        try:
            start = int(datetime.fromisoformat(since).replace(tzinfo=timezone.utc).timestamp())
        except (ValueError, TypeError):
            raise Failure("--since must be a UTC ISO date (YYYY-MM-DD)")
        name = url.rsplit("/", 1)[-1]
        if not re.fullmatch(r"[A-Za-z0-9_.-]+", name):
            raise Failure("Unexpected SQS queue name")
        # JSON literal comparison prevents query injection.
        query = ("fields eventTime, eventID, userIdentity.arn, sourceIPAddress, userAgent, "
                 "errorCode, sessionCredentialFromConsole "
                 '| filter eventSource = "sqs.amazonaws.com" and eventName = "DeleteQueue" '
                 "| filter requestParameters.queueUrl = " + j(url) + " | sort eventTime desc | limit 100")
        qid = aws.call("logs", "start-query", "--log-group-name", log_group,
                       "--start-time", str(start), "--end-time", str(int(time.time())),
                       "--query-string", query)["queryId"]
        deadline = time.monotonic() + 900
        while True:
            result = aws.call("logs", "get-query-results", "--query-id", qid)
            if result["status"] == "Complete":
                return {"events": [{x["field"]:x["value"] for x in row if x["field"] != "@ptr"}
                                   for row in result.get("results", [])],
                        "coverage": "CloudWatch Logs Insights, subject to log retention and delivery",
                        "statistics": result.get("statistics")}
            if result["status"] not in ("Scheduled", "Running") or time.monotonic() >= deadline:
                raise Failure("CloudWatch query did not complete; query ID: " + qid)
            aws.pause(3) if hasattr(aws,"pause") else time.sleep(3)
    events = aws.call("cloudtrail", "lookup-events", "--lookup-attributes",
                      "AttributeKey=EventName,AttributeValue=DeleteQueue").get("Events", [])
    result = []
    for e in events:
        event = json.loads(e["CloudTrailEvent"])
        if event.get("requestParameters", {}).get("queueUrl") != url:
            continue
        result.append({k: event.get(k) for k in ("eventTime","eventID","eventName","sourceIPAddress","userAgent","errorCode","sessionCredentialFromConsole")}
                      | {"principal": event.get("userIdentity", {}).get("arn")})
    return {"events":result, "coverage":"CloudTrail Event History: latest 90 days; absence is not proof of no deletion"}

def parse(argv=None):
    parser = argparse.ArgumentParser(prog="cfn-drift")
    sub = parser.add_subparsers(dest="cmd", required=True)
    for name in ("audit","plan","repair","verify","investigate","ui"):
        p = sub.add_parser(name)
        p.add_argument("--profile")
        p.add_argument("--region", required=True)
        if name == "audit":
            g = p.add_mutually_exclusive_group(required=True)
            g.add_argument("--stack", metavar="NAME|ARN|all", help="Stack name, ARN, or all stacks")
            g.add_argument("--all", action="store_true", help="Alias for --stack all")
            p.add_argument("--format", choices=("auto", "table", "json"), default="auto",
                           help="Auto: table on terminals, JSON when piped")
            view = p.add_mutually_exclusive_group()
            view.add_argument("--interactive", action="store_true", help="Browse resources with keyboard")
            view.add_argument("--pager", action="store_true", help="Display report in less when available")
            p.add_argument("--drift-only", action="store_true", help="Hide IN_SYNC resources in terminal views")
            p.add_argument("--report", nargs="?", const="", metavar="FILE",
                           help="Export full audit to .html or .md (default: reports/timestamped HTML)")
            progress = p.add_mutually_exclusive_group()
            progress.add_argument("--progress", dest="progress", action="store_true", default=None,
                                  help="Show progress, even when stderr is redirected")
            progress.add_argument("--no-progress", dest="progress", action="store_false",
                                  help="Disable audit progress")
            p.add_argument("--serve", action="store_true", help="Open local interactive review server after audit")
            p.add_argument("--report-only", action="store_true",
                           help="Write the report without printing the terminal view or JSON")
        elif name == "ui":
            from .local_source import ENV_CHOICES
            p.add_argument("--report-dir", default="reports", help="Directory for local reports and proposals")
            p.add_argument("--templates-dir", help="Local root directory containing CloudFormation source templates")
            p.add_argument("--template-env", choices=ENV_CHOICES, default="auto", help="Default local environment selector")
            p.add_argument("--template-account", action="append", default=[], metavar="ACCOUNT=ENV", help="Map a 12-digit AWS account to production, staging, development or shared; repeatable")
        else:
            p.add_argument("--stack", required=True)
            p.add_argument("--resource", required=True, help="CloudFormation logical resource ID")
        if name == "investigate":
            p.add_argument("--log-group", help="Optional CloudTrail log group; incurs Logs Insights scan charges")
            p.add_argument("--since", help="UTC date for historical query")
        if name == "repair":
            p.add_argument("--apply", action="store_true", help="Allow writes after typed confirmation")
    args = parser.parse_args(argv)
    if args.cmd == "ui":
        from .local_source import ENV_CHOICES
        mappings = {}
        for mapping in args.template_account:
            account, separator, env = mapping.partition("=")
            if not separator or not re.fullmatch(r"\d{12}", account) or env not in ENV_CHOICES[1:]:
                parser.error("--template-account requires ACCOUNT=ENV")
            mappings[account] = env
        args.template_account = mappings
    if args.cmd == "audit" and args.stack == "all":
        args.stack = None
        args.all = True
    if args.cmd == "audit" and args.format == "json" and (args.interactive or args.pager or args.drift_only):
        parser.error("JSON output cannot be combined with terminal view options")
    if args.cmd == "audit" and args.serve and (args.report is None or (args.report and not args.report.lower().endswith(".html"))):
        parser.error("--serve requires an HTML --report")
    if args.cmd == "audit" and args.report_only:
        if args.report is None:
            parser.error("--report-only requires --report")
        if args.interactive or args.pager or args.drift_only or args.format != "auto":
            parser.error("--report-only cannot be combined with terminal or format options")
    return args

def main(argv=None):
    args = parse(argv)
    aws = AWS(args.profile, args.region)
    try:
        if args.cmd == "ui":
            from .web_review import serve
            from .review import ReviewError
            try:
                serve(aws, [], metadata(args.profile, args.region, "No audit yet"), args.report_dir, sys.modules[__name__], args.templates_dir, args.template_env, args.template_account)
            except ReviewError as exc:
                raise Failure(str(exc)) from exc
            return 0
        if args.cmd == "audit":
            path = report_path(args.report) if args.report is not None else None
            if path is not None and path.exists():
                raise Failure("Report already exists: " + str(path))
            saved = None
            with AuditProgress(sys.stderr, args.progress) as progress:
                if args.stack:
                    targets = [args.stack]
                else:
                    stacks = aws.call("cloudformation", "list-stacks").get("StackSummaries", [])
                    # Root stacks first, then nested stacks not reached through a parent.
                    targets = [s["StackId"] for s in sorted(stacks, key=lambda s: bool(s.get("ParentId")))
                               if s["StackStatus"] != "DELETE_COMPLETE"]
                progress.discover(targets)
                visited = set()
                report = [entry for stack in targets for entry in audit(aws, stack, visited, progress)]
                if path is not None:
                    progress.stage("Writing report")
                    meta = metadata(args.profile, args.region, args.stack or "All non-deleted stacks in selected region")
                    saved = write_report(path, report, meta)
            if saved is not None:
                print(f"Audit report written: {saved}", file=sys.stderr)
            if not args.report_only:
                if args.format == "json" or (args.format == "auto" and not sys.stdout.isatty()
                                              and not (args.interactive or args.pager or args.drift_only)):
                    emit(report)
                else:
                    show_audit(report, args)
            if args.serve:
                from .web_review import serve
                serve(aws, report, meta, path.parent, sys.modules[__name__])
            return 2 if not report or any("error" in e or not e.get("resources") or
                any(r["status"] != "IN_SYNC" for r in e.get("resources", [])) for e in report) else 0
        if args.cmd == "verify":
            result = drift_summary(one_drift(aws, args.stack, args.resource))
            emit(result)
            return 0 if result["status"] == "IN_SYNC" else 2
        if args.cmd == "investigate":
            emit(investigate(aws,args.stack,args.resource,args.log_group,args.since))
            return 0
        plan = build_plan(aws,args.stack,args.resource)
        emit(plan)
        if args.cmd == "repair" and args.apply and plan["action"] != "none":
            if not sys.stdin.isatty():
                raise Failure("Interactive terminal required for approval")
            token = f"{plan['account']}/{plan['region']}/{plan['name']}"
            if input("Type "+token+" to apply: ") != token:
                raise Failure("Approval not granted")
            result = apply_plan(aws,plan)
            emit(result)
            return 0 if result["status"] == "IN_SYNC" else 2
        return 0
    except KeyboardInterrupt:
        print("Cancelled locally.", file=sys.stderr)
        return 130
    except (Failure, KeyError, ValueError, OSError, yaml.YAMLError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

if __name__ == "__main__":
    raise SystemExit(main())
