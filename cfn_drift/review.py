"""Read-only review and conservative local template adoption."""
import copy
import json
from pathlib import Path
from datetime import datetime, timezone
import os
import yaml


class ReviewError(Exception):
    pass


def object_value(value):
    if isinstance(value, str):
        value = json.loads(value)
    if not isinstance(value, dict):
        raise ReviewError("Expected an object from CloudFormation")
    return value


def property_root(path):
    if not isinstance(path, str) or not path.startswith("/") or path == "/":
        raise ReviewError("Unsupported property path")
    return path.split("/")[1].replace("~1", "/").replace("~0", "~")


def load_original(aws, stack, loader):
    body = aws.call("cloudformation", "get-template", "--stack-name", stack,
                    "--template-stage", "Original")["TemplateBody"]
    template = yaml.load(body, Loader=loader) if isinstance(body, str) else body
    if not isinstance(template, dict):
        raise ReviewError("Original template is not an object")
    return template


def snapshot(aws, stack, logical, loader, detect):
    drift = detect(aws, stack, logical)
    template = load_original(aws, stack, loader)
    resource = template.get("Resources", {}).get(logical)
    return drift, template, resource


def view(drift, resource):
    props = resource.get("Properties", {}) if isinstance(resource, dict) else {}
    differences = []
    for d in drift.get("PropertyDifferences", []):
        try:
            root = property_root(d.get("PropertyPath"))
        except ReviewError:
            root = None
        differences.append({
            "path": d.get("PropertyPath"), "kind": d.get("DifferenceType"),
            "expected": d.get("ExpectedValue"), "actual": d.get("ActualValue"),
            "template_property": root,
            "template_present": root is not None and root in props,
            "template": props.get(root) if root else None,
        })
    return {"status": drift["StackResourceDriftStatus"], "type": drift["ResourceType"],
            "differences": differences, "original_resource": resource}


def literal(value):
    if isinstance(value, dict):
        return all(k != "Ref" and k != "Condition" and not k.startswith("Fn::")
                   and literal(v) for k, v in value.items())
    if isinstance(value, list):
        return all(literal(v) for v in value)
    return not (isinstance(value, str) and "{{resolve:" in value)


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False)


def adopt_candidate(drift, template, logical):
    """Never flatten intrinsics, inherited tags, transforms, or delete resources."""
    if drift["StackResourceDriftStatus"] != "MODIFIED":
        raise ReviewError("Only modified resources can be adopted; resource deletion requires manual review")
    if "Transform" in template:
        raise ReviewError("Templates with transforms require manual review")
    resource = template.get("Resources", {}).get(logical)
    if not isinstance(resource, dict) or resource.get("Type") != drift["ResourceType"]:
        raise ReviewError("Original template resource does not match the audited resource")
    props = resource.get("Properties", {})
    expected = object_value(drift.get("ExpectedProperties"))
    actual = object_value(drift.get("ActualProperties"))
    roots = sorted({property_root(d.get("PropertyPath")) for d in drift.get("PropertyDifferences", [])})
    if not roots:
        raise ReviewError("No actionable property differences")
    candidate = copy.deepcopy(template)
    changes = []
    for root in roots:
        if root not in props or root not in expected or root not in actual:
            raise ReviewError(f"{root}: property is not present in template, expected and actual; manual review required")
        old, new = props[root], actual[root]
        if not literal(old) or not literal(new) or canonical(old) != canonical(expected[root]):
            raise ReviewError(f"{root}: template is not the exact literal expected value (intrinsic, inherited value, or ordering); manual review required")
        if type(old) is not type(new):
            raise ReviewError(f"{root}: property type changed; manual review required")
        if canonical(old) == canonical(new):
            raise ReviewError(f"{root}: no actionable literal change")
        candidate["Resources"][logical]["Properties"][root] = new
        changes.append({"path": "/" + root, "before": old, "after": new})
    return candidate, changes


def save_candidate(template, logical, directory):
    # Only a new proposal; never edit the original template or deploy it.
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    path = Path(directory) / f"template-proposal-{logical}-{stamp}.json"
    data = json.dumps(template, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(data)
    return str(path.resolve())
