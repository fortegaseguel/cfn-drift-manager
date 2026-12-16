"""Standalone human-readable audit reports (no network dependencies)."""
from collections import Counter
from datetime import datetime, timezone
from html import escape
from pathlib import Path
import re
from .display import clean

NOTICE = ("CloudFormation checks explicitly declared properties for supported resources. "
          "IN_SYNC does not guarantee application health or absence of undeclared differences. "
          "Unknown, unchecked and unsupported resources require review. Property values are "
          "intentionally omitted; the inventory includes reported property paths and change kinds.")

def metadata(profile, region, scope, generated_at=None):
    timestamp = generated_at or datetime.now(timezone.utc)
    return {"profile": profile or "Default credential chain", "region": region,
            "scope": scope, "generated_at": timestamp.isoformat(timespec="seconds")}

def counts(resources):
    c = Counter(r["status"] for r in resources)
    return {"total": len(resources), "in_sync": c["IN_SYNC"], "modified": c["MODIFIED"],
            "deleted": c["DELETED"], "other": sum(n for k,n in c.items() if k not in
                                                 ("IN_SYNC","MODIFIED","DELETED"))}

def stack_status(entry):
    if entry.get("error"):
        return "AUDIT_ERROR"
    c = counts(entry.get("resources", []))
    if c["modified"] or c["deleted"]:
        return "DRIFTED"
    if not c["total"] or c["other"]:
        return "REVIEW"
    return "IN_SYNC"

def inventory(report):
    resources = [r for entry in report for r in entry.get("resources", [])]
    c = counts(resources)
    c.update({"stacks": len(report), "stack_errors": sum(bool(e.get("error")) for e in report),
              "stacks_drifted": sum(stack_status(e) == "DRIFTED" for e in report),
              "stacks_review": sum(stack_status(e) == "REVIEW" for e in report),
              "stacks_synced": sum(stack_status(e) == "IN_SYNC" for e in report)})
    return c

def stack_name(value):
    parts = str(value).split(":stack/",1)
    return parts[1].split("/",1)[0] if len(parts)==2 else str(value)

def html_escape(value):
    return escape(clean(value), quote=True)

def badge(status):
    styles = {"IN_SYNC":"ok","MODIFIED":"warn","DRIFTED":"warn","DELETED":"bad",
              "AUDIT_ERROR":"bad","REVIEW":"other"}
    return f'<span class="badge {styles.get(status,"other")}">{html_escape(status)}</span>'

CSS = """
:root{color-scheme:light;font-family:system-ui,-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;color:#172330;background:#f4f7fa;font-size:15px}
*{box-sizing:border-box}body{margin:0}main{max-width:1280px;margin:auto;padding:32px 36px 48px}
header{border-bottom:2px solid #153657;padding-bottom:22px}h1{font-size:30px;margin:0 0 8px;letter-spacing:-.8px;color:#153657}
h2{font-size:22px;color:#153657;margin:32px 0 14px}h3{font-size:18px;color:#203c57;margin:0 0 10px}p{line-height:1.6;margin:8px 0}
.meta{display:flex;flex-wrap:wrap;gap:12px 24px;font-size:13px;color:#526478}.meta b{color:#203c57}
.metrics{display:grid;grid-template-columns:repeat(auto-fit,minmax(140px,1fr));gap:12px;margin:18px 0}
.metric{border:1px solid #dbe3ea;border-top:3px solid #31587a;background:#fff;padding:15px 16px;border-radius:6px}
.metric small{display:block;color:#536578;font-weight:600}.metric strong{font-size:28px;display:block;margin-top:5px}
.metric.ok{border-top-color:#208154}.metric.warn{border-top-color:#ae7900}.metric.bad{border-top-color:#b33c3a}
.card{background:#fff;border:1px solid #dbe3ea;border-radius:6px;padding:20px;margin:18px 0}
.table-wrap{overflow-x:auto}table{border-collapse:collapse;width:100%;font-size:13px;line-height:1.55;text-align:left}
th{background:#eaf0f6;color:#324d68;padding:10px;border-bottom:1px solid #cad7e3;font-size:12px}
td{padding:10px;vertical-align:top;border-bottom:1px solid #e5ebf0;overflow-wrap:anywhere}tr:last-child td{border-bottom:0}
td.num,th.num{text-align:right;font-variant-numeric:tabular-nums}.badge{font-size:11px;font-weight:700;display:inline-block;white-space:nowrap;padding:3px 6px;border-radius:4px;background:#edf0f4;color:#44566a}
.badge.ok{background:#e4f3eb;color:#16643e}.badge.warn{background:#fff1cd;color:#855900}.badge.bad{background:#fce7e6;color:#a12825}
a{color:#155c8e;text-decoration:underline;text-underline-offset:2px}code{font-family:ui-monospace,monospace;font-size:12px;overflow-wrap:anywhere}
ul.diff{margin:0;padding-left:18px}ul.diff li{margin:0 0 3px}.muted{color:#596b7d;font-size:13px}.error{border-left:4px solid #b33c3a;padding:8px 12px;background:#fff0ef;overflow-wrap:anywhere}
footer{border-top:1px solid #cad7e3;margin-top:25px;padding-top:10px;color:#526478;font-size:12px}
@media(max-width:680px){main{padding:18px 12px}.card{padding:12px}h1{font-size:24px}th,td{padding:7px}.metrics{grid-template-columns:repeat(2,1fr)}}
@page{size:A4 landscape;margin:14mm}@media print{:root{background:white;font-size:11px}main{padding:0;max-width:none}.card{padding:8px;border:0;border-radius:0}.metrics{gap:5px;grid-template-columns:repeat(5,1fr)}.metric{padding:8px}.metric strong{font-size:20px}h1{font-size:24px}h2{font-size:18px;margin-top:18px}h3{break-after:avoid}table{font-size:10px}th,td{padding:6px}thead{display:table-header-group}tr{break-inside:avoid}a{color:inherit;text-decoration:none}.table-wrap{overflow:visible}print-color-adjust:exact}
"""

def render_html(report, meta):
    c = inventory(report)
    out = ['<!doctype html><html lang="en"><head><meta charset="utf-8">',
           '<meta name="viewport" content="width=device-width,initial-scale=1">',
           '<title>CloudFormation drift audit</title><style>', CSS, '</style></head><body><main>',
           '<header><h1>CloudFormation drift audit</h1><div class="meta">']
    for label,key in (("Profile","profile"),("Region","region"),("Scope","scope"),("Generated (UTC)","generated_at")):
        out.append(f'<span><b>{label}:</b> {html_escape(meta[key])}</span>')
    out.append('</div></header><h2>Executive summary</h2><div class="metrics">')
    metrics = (("Stacks",c["stacks"],""),("Resources",c["total"],""),
               ("In sync",c["in_sync"],"ok"),("Modified",c["modified"],"warn"),
               ("Deleted",c["deleted"],"bad"),("Not verified / other",c["other"],""),
               ("Stack errors",c["stack_errors"],"bad"))
    for label,value,style in metrics:
        out.append(f'<div class="metric {style}"><small>{label}</small><strong>{value}</strong></div>')
    out.append('</div>')
    out.append(f'<p><b>Stack results:</b> {c["stacks_synced"]} synchronized · {c["stacks_drifted"]} drifted · '
               f'{c["stacks_review"]} require review · {c["stack_errors"]} audit errors.</p>')
    if not report:
        out.append('<p class="error">No stacks were returned. No compliance conclusion can be made.</p>')
    out.append('<p class="muted">'+html_escape(NOTICE)+'</p>')
    out.append('<h2>Stack overview</h2><div class="card table-wrap"><table><thead><tr><th>Stack</th><th>Status</th>'
               '<th class="num">Resources</th><th class="num">In sync</th><th class="num">Modified</th>'
               '<th class="num">Deleted</th><th class="num">Other</th></tr></thead><tbody>')
    for i,entry in enumerate(report):
        s=counts(entry.get("resources",[]))
        out.append(f'<tr><td><a href="#stack-{i}">{html_escape(stack_name(entry["stack"]))}</a></td><td>{badge(stack_status(entry))}</td>'
                   + ''.join(f'<td class="num">{s[k]}</td>' for k in ("total","in_sync","modified","deleted","other"))+'</tr>')
    out.append('</tbody></table></div><h2>Resource inventory</h2>')
    for i,entry in enumerate(report):
        out.append(f'<section class="card" id="stack-{i}"><h3>{html_escape(stack_name(entry["stack"]))} '
                   f'{badge(stack_status(entry))}</h3>')
        if stack_name(entry["stack"])!=entry["stack"]:
            out.append(f'<p class="muted"><code>{html_escape(entry["stack"])}</code></p>')
        if entry.get("error"):
            out.append(f'<p class="error">Audit error: {html_escape(entry["error"])}</p>')
        out.append('<div class="table-wrap"><table><thead><tr><th>Resource identifiers</th><th>Resource type</th>'
                   '<th>Drift status</th><th>Reported differences</th></tr></thead><tbody>')
        for r in entry.get("resources",[]):
            diffs=r.get("differences",[])
            detail=('<ul class="diff">'+''.join(f'<li><b>{html_escape(d.get("kind",""))}</b> '
                    f'<code>{html_escape(d.get("path",""))}</code></li>' for d in diffs)+'</ul>') if diffs else '—'
            physical = (f'<div class="muted"><code>{html_escape(r["physical_id"])}</code></div>'
                        if r.get("physical_id") else "")
            out.append(f'<tr><td><code>{html_escape(r["logical_id"])}</code>{physical}</td><td>{html_escape(r["type"])}</td>'
                       f'<td>{badge(r["status"])}</td><td>{detail}</td></tr>')
        if not entry.get("resources"):
            out.append('<tr><td colspan="4">No resources inventoried.</td></tr>')
        out.append('</tbody></table></div></section>')
    out.append('<footer>Generated locally by CFN Drift Manager · Read-only audit report · No resource configuration changes applied.</footer></main></body></html>')
    return "\n".join(out)

def md(value):
    # Keep identifiers literal, including Markdown/HTML metacharacters.
    return re.sub(r'([\\`*_{}\[\]()#+.!|<>])',r'\\\1',clean(value))

def render_markdown(report, meta):
    c=inventory(report)
    out=["# CloudFormation drift audit","",f"- **Profile:** {md(meta['profile'])}",
         f"- **Region:** {md(meta['region'])}",f"- **Scope:** {md(meta['scope'])}",
         f"- **Generated (UTC):** {md(meta['generated_at'])}","","## Executive summary","",
         "| Metric | Count |","|---|---:|"]
    for label,key in (("Stacks","stacks"),("Resources","total"),("In sync","in_sync"),
                      ("Modified","modified"),("Deleted","deleted"),("Not verified / other","other"),
                      ("Stack errors","stack_errors")):
        out.append(f"| {label} | {c[key]} |")
    out += ["",f"Stack results: {c['stacks_synced']} synchronized; {c['stacks_drifted']} drifted; "
            f"{c['stacks_review']} require review; {c['stack_errors']} audit errors.","",NOTICE,"",
            "## Stack overview","","| Stack | Status | Resources | In sync | Modified | Deleted | Other |",
            "|---|---|---:|---:|---:|---:|---:|"]
    if not report:
        out.append("| No stacks returned | REVIEW | 0 | 0 | 0 | 0 | 0 |")
    for entry in report:
        s=counts(entry.get("resources",[]))
        out.append(f"| {md(stack_name(entry['stack']))} | {stack_status(entry)} | "
                   + " | ".join(str(s[k]) for k in ("total","in_sync","modified","deleted","other"))+" |")
    out += ["","## Resource inventory"]
    for entry in report:
        out += ["",f"### {md(stack_name(entry['stack']))} — {stack_status(entry)}",""]
        if stack_name(entry["stack"])!=entry["stack"]:
            out += [f"Stack ID: {md(entry['stack'])}",""]
        if entry.get("error"):
            out += [f"**Audit error:** {md(entry['error'])}",""]
        out += ["| Logical resource ID | Physical resource ID | Resource type | Drift status | Reported differences |",
                "|---|---|---|---|---|"]
        for r in entry.get("resources",[]):
            diff="; ".join(f"{md(d.get('kind',''))}: {md(d.get('path',''))}" for d in r.get("differences",[])) or "—"
            out.append(f"| {md(r['logical_id'])} | {md(r.get('physical_id') or '—')} | {md(r['type'])} | {md(r['status'])} | {diff} |")
        if not entry.get("resources"):
            out.append("| No resources inventoried | — | — | — | — |")
    out += ["","Generated locally by CFN Drift Manager. Read-only audit report.",""]
    return "\n".join(out)

def report_path(request):
    if not request:
        stamp=datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        return Path("reports") / f"drift-audit-{stamp}.html"
    path=Path(request).expanduser()
    if path.suffix.lower() not in (".html",".md"):
        raise ValueError("Report filename must end in .html or .md")
    return path

def write_report(path, report, meta):
    path=Path(path)
    renderer=render_markdown if path.suffix.lower()==".md" else render_html
    data=renderer(report,meta)
    path.parent.mkdir(parents=True,exist_ok=True)
    # Refuse overwrite and use private local file permissions where supported.
    import os
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(fd,"w",encoding="utf-8") as f:
        f.write(data)
    return path.resolve()
