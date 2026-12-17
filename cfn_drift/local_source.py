"""Local CloudFormation source discovery and conservative three-way proposals."""
import copy
import os
import re
from pathlib import Path

import yaml

from .review import ReviewError, canonical, property_root, tag_index, literal

ENVIRONMENTS = {"production": {"prod", "production"}, "development": {"dev", "development"},
                "staging": {"stg", "stage", "staging"}}
ENV_CHOICES = ("auto", "production", "development", "staging", "shared")
SKIP = {".git", ".venv", "venv", "node_modules", "__pycache__", ".terraform", "reports"}
EXTENSIONS = {".yaml", ".yml", ".json"}
LIMIT = 10000
MAX_BYTES = 2 * 1024 * 1024


def tokens(value):
    return re.findall(r"[a-z0-9]+", value.lower())


def environments(value):
    words = set(tokens(value))
    return {name for name, aliases in ENVIRONMENTS.items() if words & aliases}


def infer_environment(profile):
    found = environments(profile or "")
    return next(iter(found)) if len(found) == 1 else "auto"


def root_path(value):
    if not isinstance(value, str) or not value.strip():
        raise ReviewError("Enter a local template directory")
    root = Path(value).expanduser().resolve()
    if not root.is_dir():
        raise ReviewError("Local template directory does not exist")
    return root


def stack_name(stack):
    return stack.split("/")[1] if stack.startswith("arn:") else stack


def checked_file(root, relative):
    if not isinstance(relative, str) or not relative or Path(relative).is_absolute():
        raise ReviewError("Select a relative template path")
    path = root / relative
    if ".." in Path(relative).parts or any((root.joinpath(*Path(relative).parts[:i])).is_symlink()
                                            for i in range(1, len(Path(relative).parts) + 1)):
        raise ReviewError("Template path must stay inside the linked directory without symlinks")
    if not path.resolve().is_relative_to(root) or not path.is_file() or path.suffix.lower() not in EXTENSIONS:
        raise ReviewError("Template file does not exist or is outside the linked directory")
    return path


def load_file(root, relative, loader):
    path = checked_file(root, relative)
    with path.open("rb") as stream:
        raw = stream.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ReviewError("Local template exceeds the review size limit")
    try:
        template = yaml.load(raw, Loader=loader)
        if not isinstance(template, dict) or not isinstance(template.get("Resources"), dict):
            raise ReviewError("File is not a CloudFormation template with Resources")
        canonical(template)
    except (yaml.YAMLError, ValueError, TypeError, RecursionError, UnicodeError) as exc:
        raise ReviewError("Local template cannot be parsed as a CloudFormation object") from exc
    return template


def path_environments(relative):
    """Explicit environment directory names override project and filename tokens."""
    directory_envs = {name for part in relative.parts[:-1] for name, aliases in ENVIRONMENTS.items()
                      if part.casefold() in aliases}
    if directory_envs:
        return directory_envs
    return environments(str(relative.with_suffix("")))


def project_name(relative):
    for i, part in enumerate(relative.parts[:-1]):
        if any(part.casefold() in aliases for aliases in ENVIRONMENTS.values()):
            return "/".join(relative.parts[:i]) or "."
    return relative.parts[0] if len(relative.parts) > 1 else "."


def env_score(relative, env):
    found = path_environments(relative)
    if env == "auto":
        return None  # unknown account: require an explicit environment
    if not found:
        return 1
    if env == "shared" or "production" in found and len(found) > 1:
        return None
    if env == "production":
        return 3 if found == {"production"} else None
    if "production" in found:
        return None
    return 3 if env in found else 2


def match_score(relative, stack):
    target = tokens(stack_name(stack))
    if not target:
        return 0
    aliases = set().union(*ENVIRONMENTS.values())
    stripped = [w for w in target if w not in aliases]
    for i, part in enumerate(reversed(relative.with_suffix("").parts)):
        words = tokens(part)
        if words == target or "".join(words) == "".join(target):
            return 4 if i == 0 else 2
        if stripped and "".join(w for w in words if w not in aliases) == "".join(stripped):
            return 3 if i == 0 else 1
    return 0


def discover(root, stack, env, loader, selected=None):
    if env == "auto":
        return {"status": "environment_required", "candidates": []}
    if selected:
        path = checked_file(root, selected)
        if env_score(path.relative_to(root), env) is None:
            raise ReviewError("Selected template belongs to a different environment")
        return {"status": "matched", "path": selected, "candidates": [selected],
                "template": load_file(root, selected, loader), "manual": True}
    ranked = []
    scanned = 0
    for directory, dirs, files in os.walk(root, followlinks=False):
        dirs[:] = sorted(d for d in dirs if d not in SKIP and not d.startswith(".") and not (Path(directory)/d).is_symlink())
        for name in sorted(files):
            path = Path(directory)/name
            scanned += 1
            if scanned > LIMIT:
                return {"status": "scan_limit", "candidates": []}
            if path.is_symlink() or path.suffix.lower() not in EXTENSIONS:
                continue
            relative = path.relative_to(root)
            env_rank, match = env_score(relative, env), match_score(relative, stack)
            if env_rank is None or not match:
                continue
            if len(ranked) >= 200:
                return {"status": "scan_limit", "candidates": []}
            try:
                load_file(root, relative.as_posix(), loader)
            except (ReviewError, OSError):
                continue
            ranked.append(((env_rank, match), relative.as_posix()))
    if not ranked:
        return {"status": "not_found", "candidates": []}
    ranked.sort(key=lambda item: (-item[0][0], -item[0][1], item[1]))
    paths = [p for _, p in ranked]
    if len(ranked) > 1 and ranked[0][0] == ranked[1][0]:
        return {"status": "ambiguous", "candidates": paths}
    chosen = paths[0]
    return {"status": "matched", "path": chosen, "candidates": paths,
            "template": load_file(root, chosen, loader), "manual": False}


def catalog(root, env, loader, max_templates=1000, check_cancelled=None):
    """Enumerate compatible CloudFormation files without requiring a stack match."""
    if env == "auto":
        return {"status": "environment_required", "templates": [], "excluded": 0, "unreadable": 0}
    rows, scanned, excluded, unreadable = [], 0, 0, 0
    limited = False
    for directory, dirs, files in os.walk(root, followlinks=False):
        if check_cancelled:
            check_cancelled()
        dirs[:] = sorted(d for d in dirs if d not in SKIP and not d.startswith(".") and not (Path(directory)/d).is_symlink())
        scanned += 1  # also bound directories, including empty trees
        if scanned > LIMIT:
            limited = True
            break
        for name in sorted(files):
            if check_cancelled:
                check_cancelled()
            scanned += 1
            if scanned > LIMIT or len(rows) >= max_templates:
                limited = True
                break
            path = Path(directory)/name
            if path.is_symlink() or path.suffix.lower() not in EXTENSIONS:
                continue
            relative = path.relative_to(root)
            rank = env_score(relative, env)
            if rank is None:
                excluded += 1
                continue
            try:
                template = load_file(root, relative.as_posix(), loader)
            except (ReviewError, OSError):
                unreadable += 1
                continue
            rows.append({"path": relative.as_posix(), "project": project_name(relative),
                         "environments": sorted(path_environments(relative)) or ["shared"],
                         "resource_count": len(template["Resources"]), "rank": rank})
        if limited:
            break
    rows.sort(key=lambda row: (row["project"], -row["rank"], row["path"]))
    for row in rows:
        row.pop("rank")
    return {"status": "scan_limit" if limited else "listed", "templates": rows,
            "excluded": excluded, "unreadable": unreadable}


def match_catalog(root, stack, env, loader, listing, selected=None):
    """Resolve names against one complete catalog for a batch audit."""
    if selected:
        return discover(root, stack, env, loader, selected)
    if listing["status"] != "listed":
        return {"status": listing["status"], "candidates": []}
    ranked = []
    for row in listing["templates"]:
        path = Path(row["path"])
        rank, match = env_score(path, env), match_score(path, stack)
        if rank is not None and match:
            ranked.append(((rank, match), row["path"]))
    ranked.sort(key=lambda item: (-item[0][0], -item[0][1], item[1]))
    if not ranked:
        return {"status": "not_found", "candidates": []}
    paths = [path for _, path in ranked]
    if len(ranked) > 1 and ranked[0][0] == ranked[1][0]:
        return {"status": "ambiguous", "candidates": paths}
    chosen = paths[0]
    return {"status": "matched", "path": chosen, "candidates": paths,
            "template": load_file(root, chosen, loader), "manual": False}


def resolve_ambiguous(root, stack, env, loader, linked, deployed):
    """When names tie, use a unique exact set of resource logical IDs and types.

    No fuzzy similarity is used and duplicate identity sets remain ambiguous;
    editing a property's value does not prevent a legitimate match.
    """
    if linked["status"] != "ambiguous":
        return linked
    def identity(template):
        resources = template.get("Resources", {})
        if not resources or not all(isinstance(value, dict) and isinstance(value.get("Type"), str)
                                    for value in resources.values()):
            return None
        return {(logical, value["Type"]) for logical, value in resources.items()}
    expected = identity(deployed)
    if expected is None:
        return linked
    ranked = [((env_score(Path(path), env), match_score(Path(path), stack)), path)
              for path in linked.get("candidates", [])]
    ranked = [(rank, path) for rank, path in ranked if rank[0] is not None and rank[1]]
    if not ranked:
        return linked
    best = max(rank for rank, _ in ranked)
    matches = []
    for rank, path in ranked:
        if rank != best:
            continue
        try:
            template = load_file(root, path, loader)
        except (ReviewError, OSError):
            return linked  # incomplete evidence is not a unique match
        if identity(template) == expected:
            matches.append((path, template))
    if len(matches) != 1:
        return linked
    path, template = matches[0]
    return {**linked, "status": "matched", "path": path, "template": template,
            "manual": False, "match_reason": "resource_identity"}


def reconciliation_snapshot(deployed, local, aws_resources):
    """Report identifiers and changed paths only, not template or AWS property values."""
    statuses = {row["logical_id"]: row["status"] for row in aws_resources}
    rows = [{"logical_id": row["logical_id"], "status": row["status"],
             "aws_status": statuses.get(row["logical_id"], "NOT_AUDITED"),
             "paths": [item["path"] for item in row["differences"]]}
            for row in inventory(deployed, local)]
    present = {row["logical_id"] for row in rows}
    rows.extend({"logical_id": logical, "status": "AWS_ONLY", "aws_status": aws_status, "paths": []}
                for logical, aws_status in statuses.items() if logical not in present)
    rows.sort(key=lambda row: row["logical_id"])
    sections = differences({k:v for k,v in deployed.items() if k != "Resources"},
                           {k:v for k,v in local.items() if k != "Resources"})
    return {"resources": rows, "changed_resources": sum(row["status"] not in ("MATCH", "AWS_ONLY") for row in rows),
            "section_paths": [item["path"] for item in sections]}


def differences(before, after):
    """Structural changes, retaining missing vs explicit null."""
    if not isinstance(before, dict) or not isinstance(after, dict):
        return [] if canonical(before) == canonical(after) else [
            {"path": "/", "before_present": before is not None, "after_present": after is not None,
             "before": before, "after": after}]
    result = []
    def walk(a, b, path):
        for key in sorted(set(a) | set(b)):
            pointer = path + "/" + key.replace("~", "~0").replace("/", "~1")
            if key in a and key in b and isinstance(a[key], dict) and isinstance(b[key], dict):
                walk(a[key], b[key], pointer)
            elif key not in a or key not in b or canonical(a[key]) != canonical(b[key]):
                result.append({"path": pointer, "before_present": key in a, "after_present": key in b,
                               "before": a.get(key), "after": b.get(key)})
    walk(before, after, "")
    return result


def inventory(deployed, local):
    a, b = deployed.get("Resources", {}), local.get("Resources", {})
    rows = []
    for logical in sorted(set(a) | set(b)):
        state = ("LOCAL_ONLY" if logical not in a else "DEPLOYED_ONLY" if logical not in b
                 else "MATCH" if canonical(a[logical]) == canonical(b[logical]) else "CHANGED")
        rows.append({"logical_id": logical, "status": state,
                     "differences": differences(a.get(logical), b.get(logical))})
    return rows


def merge_adoption(local, deployed, adopted, logical, changes, replace_conflicts=False):
    """Three-way merge only adopted property roots. Never replace unrelated pending work."""
    if "Transform" in local or "Transform" in deployed:
        raise ReviewError("Templates with transforms require manual review")
    base = deployed["Resources"][logical]
    draft = local["Resources"].get(logical)
    if not isinstance(draft, dict) or draft.get("Type") != base.get("Type"):
        raise ReviewError("Local resource is missing or has a different type; manual review required")
    candidate = copy.deepcopy(local)
    target = candidate["Resources"][logical].setdefault("Properties", {})
    for root in sorted({property_root(item["path"]) for item in changes}):
        before = base["Properties"][root]
        after = adopted["Resources"][logical]["Properties"][root]
        if root == "Tags" and all(isinstance(v, list) for v in (target.get(root), before, after)):
            local_tags = tag_index(target[root], "local")
            base_tags = tag_index(before, "deployed")
            adopted_tags = tag_index(after, "adopted")
            for change in (item for item in changes if item.get("tag") is not None and item["path"] == "/Tags"):
                tag = change["tag"]
                if tag in local_tags and tag in adopted_tags and canonical(local_tags[tag]) == canonical(adopted_tags[tag]):
                    continue
                unchanged = (tag in local_tags) == (tag in base_tags) and canonical(local_tags.get(tag)) == canonical(base_tags.get(tag))
                if not unchanged and not (replace_conflicts and (tag not in local_tags or literal(local_tags[tag]))):
                    raise ReviewError(f"Tags/{tag}: local and AWS both changed this tag; manual review required")
                entries = target[root]
                new = copy.deepcopy(adopted_tags[tag])
                if tag in local_tags:
                    next(item for item in entries if item["Key"] == tag)["Value"] = new
                else:
                    entries.append({"Key": tag, "Value": new})
            continue
        if root not in target or canonical(target[root]) not in (canonical(before), canonical(after)):
            if not (replace_conflicts and (root not in target or literal(target[root]))):
                raise ReviewError(f"{root}: local and AWS both changed this property; manual review required")
        target[root] = copy.deepcopy(after)
    return candidate
