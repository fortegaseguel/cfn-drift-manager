"""Staged property reconciliation, with explicit CloudFormation preview."""
import copy
import json
import os
import secrets
import tempfile
from pathlib import Path
import yaml
from .review import ReviewError, canonical, object_value, property_root, literal, adopt_tags, tag_index, load_original
from . import local_source as source


def props(template, logical):
    return (template or {}).get("Resources", {}).get(logical, {}).get("Properties", {})


def observed(drift, field):
    try:
        return object_value(drift.get(field))
    except (ValueError, TypeError, ReviewError):
        return None


def cell(mapping, name):
    return {"known": mapping is not None, "present": mapping is not None and name in mapping,
            "value": mapping.get(name) if mapping is not None else None}


def rows(drift, deployed, local, logical):
    before = props(deployed, logical)
    local_props = props(local, logical) if local is not None and logical in local.get("Resources", {}) else None
    actual, expected = observed(drift, "ActualProperties"), observed(drift, "ExpectedProperties")
    roots = {property_root(d["PropertyPath"]) for d in drift.get("PropertyDifferences", [])
             if d.get("PropertyPath", "").startswith("/") and d["PropertyPath"] != "/"}
    changes = set(roots)
    if local_props is not None:
        changes |= {k for k in set(before) | set(local_props) if canonical(cell(before,k)) != canonical(cell(local_props,k))}
    return [{"property": k, "drift": k in roots, "deployed": cell(before,k),
             "local": cell(local_props,k), "actual": cell(actual,k) if actual is not None and (k in actual or k in roots) else cell(None,k),
             "expected": cell(expected,k)} for k in sorted(changes)]


def pick(row, direction, manual=None):
    if direction == "manual":
        if not isinstance(manual, dict) or type(manual.get("present")) is not bool or (manual["present"] and "value" not in manual):
            raise ReviewError("Enter a JSON value or explicitly remove the property")
        result = {"present": manual["present"], "value": manual.get("value")}
    elif direction in ("local", "deployed", "actual"):
        result = row[direction]
        if not result["known"]:
            raise ReviewError("This source did not report the property")
        if direction == "actual":
            if row["property"] == "Tags" and all(row[k]["present"] for k in ("deployed","expected","actual")):
                try:
                    values,_ = adopt_tags(row["deployed"]["value"],row["expected"]["value"],row["actual"]["value"])
                    return {"present":True,"value":values}
                except ReviewError:
                    if canonical(tag_index(row["deployed"]["value"],"deployed")) == canonical(tag_index(row["expected"]["value"],"expected")) and literal(row["deployed"]["value"]):
                        if not any(k.startswith("aws:") for k in tag_index(row["actual"]["value"],"actual")):
                            return {"present":True,"value":copy.deepcopy(row["actual"]["value"])}
                    raise ReviewError("Resolved or inherited value: edit the final JSON manually to preserve template semantics")
            # CFN actual values are resolved; don't silently flatten expressions,
            # inherited tags or service defaults into source.
            if canonical(row["deployed"]["value"]) != canonical(row["expected"]["value"]) or not literal(row["deployed"]["value"]):
                raise ReviewError("Resolved or inherited value: edit the final JSON manually to preserve template semantics")
    else:
        raise ReviewError("Invalid reconciliation source")
    canonical(result)
    return {"present": result["present"], "value": copy.deepcopy(result["value"])}


def candidate(deployed, changes):
    result = copy.deepcopy(deployed)
    for logical, name, value in changes:
        resource = result["Resources"][logical]
        properties = resource.setdefault("Properties", {})
        if value["present"]:
            properties[name] = copy.deepcopy(value["value"])
        else:
            properties.pop(name, None)
    return result


YAML_EXTENSIONS = {".yaml", ".yml"}


def create_local(root, relative, template, env, loader):
    path = Path(relative) if isinstance(relative,str) else Path("/")
    if path.is_absolute() or ".." in path.parts or path.suffix.lower() not in YAML_EXTENSIONS:
        raise ReviewError("Choose a relative YAML path (.yaml or .yml) inside the linked directory")
    if source.env_score(path,env) is None:
        raise ReviewError("Selected template belongs to a different environment")
    for i in range(1,len(path.parts)):
        parent = root.joinpath(*path.parts[:i])
        if parent.is_symlink():
            raise ReviewError("Symlinks are not allowed")
        parent.mkdir(exist_ok=True)
    target = root / path
    if target.is_symlink():
        raise ReviewError("Symlinks are not allowed")
    body = yaml.safe_dump(template,sort_keys=False,allow_unicode=True)
    with os.fdopen(os.open(target,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),"w",encoding="utf-8") as stream:
        stream.write(body)
    return path.as_posix()


def prepare_change_set(aws, stack, template, info):
    if info.get("ParentId"):
        raise ReviewError("Nested stack deployments must be prepared through the parent stack")
    body = json.dumps(template,ensure_ascii=False)
    if len(body.encode()) > 51200:
        raise ReviewError("Template exceeds the inline CloudFormation limit; use your normal deployment workflow")
    params = [{"ParameterKey": p["ParameterKey"], "UsePreviousValue": True} for p in info.get("Parameters",[])]
    name = "cfn-drift-" + secrets.token_hex(8)
    with tempfile.NamedTemporaryFile(mode="w",encoding="utf-8",suffix=".json") as stream:
        stream.write(body); stream.flush()
        args = ["--stack-name",stack,"--change-set-name",name,"--change-set-type","UPDATE",
                "--deployment-mode","REVERT_DRIFT","--template-body","file://"+stream.name]
        if params:
            args.extend(["--parameters",json.dumps(params)])
        if info.get("Capabilities"):
            args.extend(["--capabilities",*info["Capabilities"]])
        return aws.call("cloudformation","create-change-set",*args)["Id"]

def replace_local(root, relative, template, baseline, loader):
    target = source.checked_file(root,relative)
    if target.suffix.lower() not in YAML_EXTENSIONS:
        raise ReviewError("Save a new YAML file instead of overwriting a JSON template")
    if canonical(source.load_file(root,relative,loader)) != canonical(baseline):
        raise ReviewError("Local template changed since audit; run a new audit")
    backup = target.with_name(target.name+".backup-"+secrets.token_hex(4))
    with os.fdopen(os.open(backup,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),"wb") as stream:
        stream.write(target.read_bytes())
    body = yaml.safe_dump(template,sort_keys=False,allow_unicode=True)
    with tempfile.NamedTemporaryFile(mode="w",encoding="utf-8",dir=target.parent,delete=False) as stream:
        name=stream.name
        stream.write(body)
    try:
        os.chmod(name,target.stat().st_mode & 0o777)
        os.replace(name,target)
    finally:
        if os.path.exists(name):
            os.unlink(name)
    return {"path":relative,"backup":backup.relative_to(root).as_posix()}


def save_external(path, template):
    """Write a user-selected new YAML destination without changing the linked root."""
    path = Path(path)
    if not path.is_absolute() or ".." in path.parts or path.suffix.lower() not in YAML_EXTENSIONS:
        raise ReviewError("Choose an absolute YAML path (.yaml or .yml)")
    if not path.parent.is_dir():
        raise ReviewError("Destination directory does not exist")
    if path.is_symlink() or path.exists():
        raise ReviewError("Destination exists; choose a new YAML filename")
    body = yaml.safe_dump(template,sort_keys=False,allow_unicode=True)
    with os.fdopen(os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),"w",encoding="utf-8") as stream:
        stream.write(body)
    return str(path)
