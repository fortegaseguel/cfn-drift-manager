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


def tag_index(value, source):
    """Map tags by key, not array position. Ambiguous keys are not safe to edit."""
    if not isinstance(value, list):
        raise ReviewError(f"Tags: {source} is not a Key/Value tag list")
    result = {}
    for item in value:
        if not isinstance(item, dict) or set(item) != {"Key", "Value"} or not isinstance(item["Key"], str) or not literal(item["Key"]):
            raise ReviewError(f"Tags: {source} contains an intrinsic or unsupported key")
        key = item["Key"]
        if key in result:
            raise ReviewError(f"Tags: duplicate key in {source}: {key}")
        result[key] = item["Value"]
    return result


def tag_review(original, expected, actual, stack_tags=None, parameter_keys=()):
    """Classify each real difference while preserving source expressions and inherited tags."""
    declared = tag_index(original, "template")
    before = tag_index(expected, "expected")
    after = tag_index(actual, "actual")
    inherited = tag_index(stack_tags or [], "stack tags")
    changes = []
    for key in sorted(set(before) | set(after)):
        old, new = before.get(key), after.get(key)
        if key in before and key in after and canonical(old) == canonical(new):
            continue
        source = declared.get(key)
        item = {"tag": key, "template_present": key in declared, "template": source,
                "expected_present": key in before, "expected": old,
                "actual_present": key in after, "actual": new}
        if key.startswith("aws:"):
            item.update(action="manual", reason="AWS-managed tag; do not modify it.")
        elif key in inherited and key not in declared:
            item.update(action="manual", reason="Inherited stack tag; review stack-level tags in the deployment configuration. Changes can affect multiple resources.",
                        stack_tag=inherited[key])
        elif key not in declared and key in before:
            item.update(action="manual", reason="Expected tag is not declared on this resource; inspect stack tags, parameters or transforms.")
        elif key in declared and isinstance(source, dict) and set(source) == {"Ref"} and isinstance(source["Ref"], str):
            parameter = source["Ref"]
            item.update(action="manual", reason="Value uses Ref; preserve the expression and review its input.",
                        reference=parameter)
            if parameter in parameter_keys:
                item.update(parameter=parameter, proposed_parameter_value=new if key in after else None,
                            reason="Tag uses a template parameter. Review its deployed value and consumers before updating the parameter in your deployment configuration.")
        elif key in declared and (not literal(source) or key not in before or canonical(source) != canonical(old)):
            item.update(action="manual", reason="Template tag value does not match the literal expected value; review its expression or deployment inputs.")
        elif key not in after:
            item.update(action="manual", reason="Tag is absent in AWS; review stack inheritance before removing the template declaration.")
        elif not isinstance(new, str) or not literal(new):
            item.update(action="manual", reason="Actual tag value is not a supported literal string.")
        elif key not in declared and key not in before:
            item.update(action="add", reason="Add the new resource-level literal tag to the candidate.")
        else:
            item.update(action="update", reason="Update only this literal tag, preserving all other declarations.")
        changes.append(item)
    return changes


def adopt_tags(original, expected, actual, stack_tags=None, parameter_keys=()):
    changes = tag_review(original, expected, actual, stack_tags, parameter_keys)
    if not changes:
        raise ReviewError("Tags: values match by key; only ordering differs or no actionable differences exist")
    blocked = [x["tag"] for x in changes if x["action"] == "manual"]
    if blocked:
        raise ReviewError("Tags: manual resolution required for " + ", ".join(blocked)
                          + "; open Manual review for per-tag suggestions")
    candidate = copy.deepcopy(original)
    positions = {tag["Key"]: i for i, tag in enumerate(candidate)}
    for change in changes:
        key = change["tag"]
        if change["action"] == "add":
            candidate.append({"Key": key, "Value": change["actual"]})
        else:
            candidate[positions[key]]["Value"] = change["actual"]
    return candidate, changes


def manual_resolution(drift, template, logical, info, profile, region, stack):
    """Produce a review-only evidence bundle, not an executable template or change set."""
    resource = template.get("Resources", {}).get(logical)
    evidence = view(drift, resource)
    result = {"kind": "manual-review", "stack": stack, "logical_id": logical,
              "profile": profile, "region": region, "resource": evidence,
              "guidance": "Review the proposed corrections in the original source repository or deployer. No AWS changes are made.",
              "recommendations": []}
    try:
        _, changes = adopt_candidate(drift, template, logical, stack_tags=info.get("Tags", []))
        result["recommendations"].append({"action": "candidate_available", "changes": changes})
    except (ReviewError, ValueError, TypeError, KeyError) as exc:
        result["automatic_candidate_blocker"] = str(exc)
    props = resource.get("Properties", {}) if isinstance(resource, dict) else {}
    try:
        expected = object_value(drift.get("ExpectedProperties"))
        actual = object_value(drift.get("ActualProperties"))
        roots = {property_root(d.get("PropertyPath")) for d in drift.get("PropertyDifferences", [])}
        params = template.get("Parameters", {})
        if "Tags" in roots and isinstance(expected.get("Tags"), list) and isinstance(actual.get("Tags"), list):
            try:
                result["tag_changes"] = tag_review(props.get("Tags", []), expected["Tags"], actual["Tags"],
                                                     info.get("Tags", []), params)
                if not result["tag_changes"]:
                    result["recommendations"].append({"property": "Tags", "action": "no_value_change",
                                                      "reason": "Expected and actual tags match by key; inspect ordering and refresh drift detection."})
            except ReviewError as exc:
                result["recommendations"].append({"property": "Tags", "action": "manual", "reason": str(exc)})
        for root in sorted(roots - {"Tags"}):
            value = props.get(root)
            suggestion = {"property": root, "action": "manual", "template": value,
                          "expected": expected.get(root), "actual": actual.get(root),
                          "reason": "Inspect the original property and deployment inputs; do not flatten an intrinsic."}
            if isinstance(value, dict) and set(value) == {"Ref"} and isinstance(value["Ref"], str) and value["Ref"] in params:
                suggestion.update(parameter=value["Ref"], proposed_parameter_value=actual.get(root),
                                  reason="Review the parameter and all its consumers before changing its deployed value.")
            result["recommendations"].append(suggestion)
    except (ReviewError, ValueError, TypeError, KeyError):
        result["recommendations"].append({"action":"manual","reason":"Expected or actual property object is unavailable; use the reported differences and original resource."})
    if drift["StackResourceDriftStatus"] == "DELETED":
        result["recommendations"].append({"action":"manual","reason":"Resource is deleted. Review dependencies and recovery or removal through the deployment workflow."})
    return result


def adopt_candidate(drift, template, logical, stack_tags=None):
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
        if root == "Tags" and isinstance(old, list):
            updated, tag_changes = adopt_tags(old, expected[root], new, stack_tags, template.get("Parameters", {}))
            candidate["Resources"][logical]["Properties"][root] = updated
            changes.extend({"path": "/Tags", **item} for item in tag_changes)
            continue
        if not literal(old) or not literal(new) or canonical(old) != canonical(expected[root]):
            raise ReviewError(f"{root}: template is not the exact literal expected value (intrinsic, inherited value, or ordering); manual review required")
        if type(old) is not type(new):
            raise ReviewError(f"{root}: property type changed; manual review required")
        if canonical(old) == canonical(new):
            raise ReviewError(f"{root}: no actionable literal change")
        candidate["Resources"][logical]["Properties"][root] = new
        changes.append({"path": "/" + root, "before": old, "after": new})
    return candidate, changes


def save_candidate(template, logical, directory, kind="template-proposal"):
    # Only a new proposal or review bundle; never edit the original template or deploy it.
    if kind not in ("template-proposal", "manual-review"):
        raise ReviewError("Unsupported artifact type")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    suffix = "yaml" if kind == "template-proposal" else "json"
    path = Path(directory) / f"{kind}-{logical}-{stamp}.{suffix}"
    data = yaml.safe_dump(template,sort_keys=False,allow_unicode=True) if kind == "template-proposal" else json.dumps(template, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(data)
    return str(path.resolve())
