"""Standalone human-readable audit reports (no network dependencies)."""
from collections import Counter
from datetime import datetime, timezone
from html import escape
from pathlib import Path
import re
from .display import clean
from .i18n import tr, language, static_markup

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
.group{margin:14px 0;scroll-margin-top:16px}.group h4{margin:10px 0;color:#324d68}
details.resource{border:1px solid #dbe3ea;border-radius:6px;margin:7px 0;padding:10px 12px;scroll-margin-top:12px}
details.resource summary{cursor:pointer;display:flex;justify-content:space-between;gap:12px;align-items:center}
details.resource summary small{display:block;color:#526478;font-weight:400}.index summary{cursor:pointer;font-weight:600}
.resource:target,.group:target,.index:target{outline:3px solid #c3d8ed}.metric a{text-decoration:none}
button{font:inherit;cursor:pointer;background:#fff;color:#153657;border:1px solid #9cb2c5;border-radius:5px;padding:7px 12px;margin:8px 8px 4px 0}
button:hover{background:#eaf0f6}button:disabled{opacity:.55;cursor:wait}
.review-panel pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#f4f7fa;padding:10px;font-size:12px}
.diffgrid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:6px}.diffgrid pre{margin:0}.diffgrid .before{background:#fce7e6}.diffgrid .after{background:#e4f3eb}.diffpath{font-weight:700;margin-top:14px}
input{font:inherit;padding:8px;border:1px solid #9cb2c5;border-radius:5px;max-width:100%}
.profile-switch{display:flex;align-items:center;gap:12px;flex-wrap:wrap;margin-top:16px}.profile-switch label{font-weight:600;color:#324d68}.profile-switch select{font:inherit;border:1px solid #9cb2c5;background:white;color:#153657;padding:8px 12px;border-radius:5px;max-width:100%}progress{width:100%;height:14px;accent-color:#31587a}.result{white-space:pre-wrap;overflow-wrap:anywhere;background:#f4f7fa;padding:10px}nav a{margin:0 8px;font-weight:600}nav a[aria-current="page"]{color:#153657;text-decoration:none;border-bottom:2px solid #153657;padding-bottom:4px}section label{display:inline-block;margin:5px 12px 5px 0}
@media(max-width:720px){.diffgrid{grid-template-columns:1fr}}
footer{border-top:1px solid #cad7e3;margin-top:25px;padding-top:10px;color:#526478;font-size:12px}
@media(max-width:680px){main{padding:18px 12px}.card{padding:12px}h1{font-size:24px}th,td{padding:7px}.metrics{grid-template-columns:repeat(2,1fr)}}
@page{size:A4 landscape;margin:14mm}@media print{:root{background:white;font-size:11px}main{padding:0;max-width:none}.card{padding:8px;border:0;border-radius:0}.metrics{gap:5px;grid-template-columns:repeat(5,1fr)}.metric{padding:8px}.metric strong{font-size:20px}h1{font-size:24px}h2{font-size:18px;margin-top:18px}h3{break-after:avoid}table{font-size:10px}th,td{padding:6px}thead{display:table-header-group}tr{break-inside:avoid}a{color:inherit;text-decoration:none}.table-wrap{overflow:visible}print-color-adjust:exact}
"""

NAV_SCRIPT = """
function openTarget(){
  const item=document.getElementById(location.hash.slice(1));
  if(!item)return;
  if(item.tagName==='DETAILS')item.open=true;
  let parent=item.parentElement;
  while(parent){if(parent.tagName==='DETAILS')parent.open=true;parent=parent.parentElement;}
  item.scrollIntoView({block:'start'});
}
window.addEventListener('hashchange',openTarget);
window.addEventListener('DOMContentLoaded',openTarget);
let printClosed=[];
window.addEventListener('beforeprint',()=>{printClosed=[...document.querySelectorAll('details:not([open])')];printClosed.forEach(d=>d.open=true);});
window.addEventListener('afterprint',()=>{printClosed.forEach(d=>d.open=false);printClosed=[];});
"""


def group_key(resource):
    return {"IN_SYNC": "in_sync", "MODIFIED": "modified", "DELETED": "deleted"}.get(resource["status"], "other")


GROUPS = (("in_sync", "In sync"), ("modified", "Drifted / Modified"),
          ("deleted", "Deleted"), ("other", "Other"))


def group_target(index, key, resources):
    matches = [j for j, r in enumerate(resources) if group_key(r) == key]
    return f"resource-{index}-{matches[0]}" if len(matches) == 1 else f"group-{index}-{key}"


def count_link(value, target):
    return f'<a href="#{target}">{value}</a>' if value else "0"


def render_findings(report, lang):
    t = lambda value: html_escape(tr(lang, value))
    out = ['<div class="card table-card findings-grid" id="findings-browser">']
    c = inventory(report)
    out.append('<div class="finding-tabs">')
    # Keep the old metric hash links: these buttons select their associated status.
    for key, label in (("all", "All resources"),) + GROUPS + (("errors", "Stack errors"),):
        number = c["total"] + c["stack_errors"] if key == "all" else c["stack_errors"] if key == "errors" else c[key]
        out.append(f'<button type="button" data-finding-tab="{key}" id="index-{key}" aria-pressed="{"true" if key == "modified" else "false"}">{t(label)} <span>{number}</span></button>')
    out.append('</div><div class="table-controls">'
               f'<input id="finding-search" type="search" aria-label="{t("Search findings")}" placeholder="{t("Stack, resource, type or property…")}">'
               f'<select id="finding-stack" aria-label="{t("Filter by stack")}"><option value="">{t("All stacks")}</option>')
    for i, entry in enumerate(report):
        out.append(f'<option value="{i}">{html_escape(stack_name(entry["stack"]))}</option>')
    out.append(f'</select><button id="finding-clear" type="button">{t("Clear filters")}</button>'
               '<span class="table-count" id="finding-count" aria-live="polite"></span></div>')
    out.append(static_markup(lang,'<div class="table-wrap"><table><thead><tr><th>Stack</th><th>Resource</th><th>Resource type</th><th>Status</th><th>Differences</th></tr></thead><tbody>'))
    for i, entry in enumerate(report):
        name = html_escape(stack_name(entry["stack"]))
        if entry.get("error"):
            out.append(f'<tr data-finding-row data-finding-group="errors" data-finding-stack="{i}"><td>{name}</td>'
                       f'<td><a href="#stack-{i}">{t("Audit error")}</a></td><td>—</td><td>{badge("AUDIT_ERROR")}</td><td>{html_escape(entry["error"])}</td></tr>')
        for j, resource in enumerate(entry.get("resources", [])):
            differences = resource.get("differences", [])
            paths = "; ".join(f'{d.get("kind", "")}: {d.get("path", "")}' for d in differences)
            rid = html_escape(resource["logical_id"])
            physical = html_escape(resource.get("physical_id", ""))
            out.append(f'<tr data-finding-row data-finding-group="{group_key(resource)}" data-finding-stack="{i}" '
                       f'data-finding-physical="{physical}"><td>{name}</td><td><a href="#resource-{i}-{j}">{rid}</a></td>'
                       f'<td>{html_escape(resource["type"])}</td><td>{badge(resource["status"])}</td>'
                       f'<td><span class="finding-path">{html_escape(paths) or "—"}</span></td></tr>')
    out.append(f'<tr id="finding-empty" hidden><td colspan="5">{t("No matching findings.")}</td></tr></tbody></table></div>'
               f'<div class="finding-pagination"><button id="finding-prev" type="button">{t("Previous")}</button>'
               f'<span id="finding-page"></span><button id="finding-next" type="button">{t("Next")}</button></div></div>')
    return "".join(out)


def render_html(report, meta, live=False, lang="en"):
    lang = language(lang)
    t = lambda value: html_escape(tr(lang, value))
    c = inventory(report)
    has_source = any("local_source" in entry for entry in report)
    out = [f'<!doctype html><html lang="{lang}"><head><meta charset="utf-8">',
           '<meta name="viewport" content="width=device-width,initial-scale=1">',
           f'<title>{t("CloudFormation drift audit")}</title><style>', CSS, '</style></head><body><main>',
           f'<header><h1>{t("CloudFormation drift audit")}</h1><div class="meta">']
    for label,key in (("Profile","profile"),("Region","region"),("Scope","scope"),("Generated (UTC)","generated_at")):
        out.append(f'<span><b>{t(label)}:</b> {t(meta[key]) if key == "scope" and meta[key] in ("No audit yet", "All non-deleted stacks in selected region") else html_escape(meta[key])}</span>')
    out.append(f'</div></header><h2>{t("Executive summary")}</h2><div class="metrics">')
    metrics = (("Stacks",c["stacks"],""),("Resources",c["total"],""),
               ("In sync",c["in_sync"],"ok"),("Drifted / Modified",c["modified"],"warn"),
               ("Deleted",c["deleted"],"bad"),("Not verified / other",c["other"],""),
               ("Stack errors",c["stack_errors"],"bad"))
    metric_targets = {"Stacks": "overview", "Resources": "resource-inventory", "In sync": "index-in_sync",
                      "Drifted / Modified": "index-modified", "Deleted": "index-deleted",
                      "Not verified / other": "index-other", "Stack errors": "index-errors"}
    for label,value,style in metrics:
        out.append(f'<div class="metric {style}"><small>{t(label)}</small><strong>'
                   f'{count_link(value, metric_targets[label])}</strong></div>')
    out.append('</div>')
    out.append(f'<p class="audit-summary"><b>{t("Stack results")}:</b> '
               + (f'{c["stacks_synced"]} sincronizados · {c["stacks_drifted"]} con drift · {c["stacks_review"]} requieren revisión · {c["stack_errors"]} errores de auditoría.'
                  if lang == "es" else f'{c["stacks_synced"]} synchronized · {c["stacks_drifted"]} drifted · {c["stacks_review"]} require review · {c["stack_errors"]} audit errors.') + '</p>')
    if not report:
        msg = "Run an audit to populate this inventory." if live and meta.get("scope") == "No audit yet" else "No stacks were returned. No compliance conclusion can be made."
        out.append(f'<p class="muted">{t(msg)}</p>')
    out.append('<p class="muted">'+t(NOTICE)+'</p>')
    out.append(f'<h2 id="overview">{t("Stack overview")}</h2>')
    if live:
        out.append(static_markup(lang, '<div class="card table-card"><div class="table-controls">'
                   '<input id="stack-filter" type="search" aria-label="Search stacks" placeholder="Search stacks…">'
                   '<select id="stack-status-filter" aria-label="Filter by stack status">'
                   '<option value="">All statuses</option><option value="DRIFTED">Drifted</option>'
                   '<option value="IN_SYNC">In sync</option><option value="REVIEW">Review</option>'
                   '<option value="AUDIT_ERROR">Audit error</option></select>'
                   f'<span class="table-count" id="stack-filter-count">{len(report)} stacks</span></div><div class="table-wrap">'))
    else:
        out.append('<div class="card table-wrap">')
    out.append(static_markup(lang, '<table><thead><tr><th>Stack</th><th>Status</th>'
               '<th class="num">Resources</th><th class="num">In sync</th><th class="num">Drifted / Modified</th>'
               '<th class="num">Deleted</th><th class="num">Other</th>' +
               ('<th>Local comparison</th>' if has_source else '') + '</tr></thead><tbody>'))
    for i,entry in enumerate(report):
        s=counts(entry.get("resources",[]))
        attrs = (f' data-stack-row data-stack-name="{html_escape(stack_name(entry["stack"]))}"'
                 f' data-stack-status="{stack_status(entry)}"' if live else "")
        out.append(f'<tr{attrs}><td><a href="#stack-{i}">{html_escape(stack_name(entry["stack"]))}</a></td><td>{badge(stack_status(entry))}</td>'
                   + f'<td class="num">{count_link(s["total"], f"stack-{i}")}</td>'
                   + ''.join(f'<td class="num">{count_link(s[k], group_target(i, k, entry.get("resources", [])))}</td>'
                             for k, _ in GROUPS)
                   + (f'<td><a href="#source-{i}">{t("Local changes")}: {entry["local_source"]["changed_resources"]} · {t("Template section changes")}: {len(entry["local_source"]["section_paths"])}</a></td>'
                      if entry.get("local_source", {}).get("status") == "matched" else
                      f'<td><a href="#source-{i}">{t(entry.get("local_source", {}).get("status", "not_configured"))}</a></td>'
                      if has_source else "") + '</tr>')
    out.append('</tbody></table></div>' + ('</div>' if live else ''))
    local_summary = meta.get("local_source")
    if local_summary:
        out.append(f'<section class="card"><h3>{t("Local template reconciliation")}</h3>'
                   f'<p>{t(local_summary["status"])} · {local_summary.get("template_count", 0)} {t("Templates scanned")}</p>')
        for key, label in (("unmatched_templates", "Local templates without a stack-name match"),
                           ("unresolved_templates", "Other or unresolved local candidates")):
            if key in local_summary:
                out.append(f'<details><summary>{t(label)} ({len(local_summary[key])})</summary><ul>'
                           + "".join(f'<li><code>{html_escape(path)}</code></li>' for path in local_summary[key])
                           + '</ul></details>')
        out.append('</section>')
    out.append(f'<h2>{t("Findings by status")}</h2>')
    if live:
        out.append(render_findings(report, lang))
    else:
        for key, label in GROUPS + (("errors", "Stack errors"),):
            out.append(f'<details class="card index" id="index-{key}"><summary>{t(label)}</summary><ul>')
            for i, entry in enumerate(report):
                n = int(bool(entry.get("error"))) if key == "errors" else counts(entry.get("resources", []))[key]
                target = f"stack-{i}" if key == "errors" else group_target(i, key, entry.get("resources", []))
                if n:
                    out.append(f'<li><a href="#{target}">{html_escape(stack_name(entry["stack"]))} ({n})</a></li>')
            out.append('</ul></details>')
    out.append(f'<h2 id="resource-inventory">{t("Resource inventory")}</h2>')
    for i,entry in enumerate(report):
        out.append(f'<section class="card" id="stack-{i}"><h3>{html_escape(stack_name(entry["stack"]))} '
                   f'{badge(stack_status(entry))}</h3>')
        if stack_name(entry["stack"])!=entry["stack"]:
            out.append(f'<p class="muted"><code>{html_escape(entry["stack"])}</code></p>')
        if entry.get("error"):
            out.append(f'<p class="error">{t("Audit error")}: {html_escape(entry["error"])}</p>')
        local = entry.get("local_source")
        if local:
            out.append(f'<details id="source-{i}" class="group source-snapshot"><summary>{t("Local template reconciliation")} · {t(local["status"])}</summary>')
            if local.get("path"):
                out.append(f'<p><code>{html_escape(local["path"])}</code></p>')
            if local.get("match_reason") == "resource_identity":
                out.append(f'<p>{t("Matched by unique resource identity")}</p>')
            if local["status"] == "matched":
                indexes = {r["logical_id"]: j for j, r in enumerate(entry.get("resources", []))}
                out.append(f'<div class="table-wrap"><table><thead><tr><th>{t("Logical ID")}</th><th>{t("Local comparison")}</th><th>{t("AWS drift status")}</th><th>{t("Changed template paths")}</th></tr></thead><tbody>')
                for row in local.get("resources", []):
                    logical = html_escape(row["logical_id"])
                    j = indexes.get(row["logical_id"])
                    label = f'<a href="#resource-{i}-{j}">{logical}</a>' if j is not None else logical
                    out.append(f'<tr><td>{label}</td><td>{t(row["status"])}</td><td>{html_escape(row["aws_status"])}</td><td>{html_escape("; ".join(row["paths"])) or "—"}</td></tr>')
                out.append('</tbody></table></div>')
                if local.get("section_paths"):
                    out.append(f'<p>{t("Template section changes")}: {html_escape("; ".join(local["section_paths"]))}</p>')
            elif local.get("candidates"):
                out.append('<ul>' + "".join(f'<li>{html_escape(path)}</li>' for path in local["candidates"]) + '</ul>')
            out.append('</details>')
        if live:
            out.append(f'<button type="button" class="source-stack" data-source-stack="{i}">{t("Compare local and deployed templates")}</button>'
                       '<div class="review-panel" aria-live="polite"></div>')
        resources = entry.get("resources", [])
        for key, label in GROUPS:
            members = [(j, r) for j, r in enumerate(resources) if group_key(r) == key]
            if not members:
                continue
            out.append(f'<div class="group" id="group-{i}-{key}"><h4>{t(label)} ({len(members)})</h4>')
            for j, r in members:
                rid = f"resource-{i}-{j}"
                out.append(f'<details class="resource" id="{rid}" data-status="{html_escape(r["status"])}"><summary>'
                           f'<span><code>{html_escape(r["logical_id"])}</code> '
                           f'<small>{html_escape(r["type"])}</small></span>{badge(r["status"])}</summary>')
                if r.get("physical_id"):
                    out.append(f'<p class="muted"><code>{html_escape(r["physical_id"])}</code></p>')
                diffs = r.get("differences", [])
                if diffs:
                    out.append('<ul class="diff">' + ''.join(
                        f'<li><b>{html_escape(d.get("kind",""))}</b> <code>{html_escape(d.get("path",""))}</code></li>'
                        for d in diffs) + '</ul>')
                else:
                    out.append(f'<p class="muted">{t("No property differences reported.")}</p>')
                if live:
                    out.append(f'<button type="button" class="review" data-resource="{i}:{j}">{t("Review live differences")}</button>'
                               '<div class="review-panel" aria-live="polite"></div>')
                out.append(f'<p><a href="#overview">{t("Back to stack overview")}</a></p></details>')
            out.append('</div>')
        if not resources:
            out.append(f'<p>{t("No resources inventoried.")}</p>')
        out.append('</section>')
    out.append(f'<footer>{t("Generated locally by CFN Drift Manager · Audit snapshot. Live reviews recheck AWS before any action.")}</footer></main>')
    if not live:
        out.append('<script>' + NAV_SCRIPT + '</script>')
    out.append('</body></html>')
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
                      ("Drifted / Modified","modified"),("Deleted","deleted"),("Not verified / other","other"),
                      ("Stack errors","stack_errors")):
        out.append(f"| {label} | {c[key]} |")
    out += ["",f"Stack results: {c['stacks_synced']} synchronized; {c['stacks_drifted']} drifted; "
            f"{c['stacks_review']} require review; {c['stack_errors']} audit errors.","",NOTICE,"",
            "## Stack overview","","| Stack | Status | Resources | In sync | Drifted / Modified | Deleted | Other |",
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
        local = entry.get("local_source")
        if local:
            out += [f"Local comparison: {md(local['status'])} — {md(local.get('path',''))}", ""]
            if local["status"] == "matched":
                out += ["| Logical ID | Local comparison | AWS drift status | Changed template paths |", "|---|---|---|---|"]
                for row in local["resources"]:
                    out.append(f"| {md(row['logical_id'])} | {md(row['status'])} | {md(row['aws_status'])} | {md('; '.join(row['paths']))} |")
                out += ["", "Template section changes: " + md("; ".join(local["section_paths"])), ""]
        out += ["| Logical resource ID | Physical resource ID | Resource type | Drift status | Reported differences |",
                "|---|---|---|---|---|"]
        for r in entry.get("resources",[]):
            diff="; ".join(f"{md(d.get('kind',''))}: {md(d.get('path',''))}" for d in r.get("differences",[])) or "—"
            out.append(f"| {md(r['logical_id'])} | {md(r.get('physical_id') or '—')} | {md(r['type'])} | {md(r['status'])} | {diff} |")
        if not entry.get("resources"):
            out.append("| No resources inventoried | — | — | — | — |")
    if meta.get("local_source"):
        for key,label in (("unmatched_templates","Local templates without a stack-name match"),("unresolved_templates","Other or unresolved local candidates")):
            if key in meta["local_source"]:
                out += ["",f"## {label}",""] + ["- " + md(path) for path in meta["local_source"][key]]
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
