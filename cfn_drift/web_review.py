"""Local-only, explicit-confirmation review server. No remote listener."""
from http.server import BaseHTTPRequestHandler, HTTPServer
import hmac
import io
import threading
import json
import re
import secrets
import sys
import subprocess
import time
from urllib.parse import urlsplit, parse_qs
from pathlib import Path

from .reporting import render_html, NAV_SCRIPT, metadata, write_report, report_path, html_escape
from .progress import AuditProgress
from .console_style import CONSOLE_CSS
from .i18n import ES, tr, language, static_markup
from .review import ReviewError, snapshot, view, adopt_candidate, save_candidate, canonical, manual_resolution, property_root

SCRIPT = """
const t=(text,params={})=>(translations[text]||text).replace(/\\{(\\w+)\\}/g,(m,k)=>params[k]??m);
const token=document.querySelector('meta[name="review-token"]').content;
const revision=document.querySelector('meta[name="review-revision"]').content;
const el=(tag,text,cls)=>{const n=document.createElement(tag);if(text!==undefined)n.textContent=text;if(cls)n.className=cls;return n;};
const fmt=v=>v===null||v===undefined?('('+t('not reported')+')'):typeof v==='string'?v:JSON.stringify(v,null,2);
async function api(action,key,extra={}){
  const response=await fetch('/api/'+action,{method:'POST',headers:{'Content-Type':'application/json','X-Review-Token':token},body:JSON.stringify({key,revision,...extra})});
  const result=await response.json();
  if(!response.ok)throw Error(t(result.error||'Request failed'));
  return result;
}
function diff(panel, label, before, after){
  panel.append(el('div',label,'diffpath'));
  const grid=el('div',undefined,'diffgrid');
  grid.append(el('pre',('− '+t('Stack expected')+'\\n')+fmt(before),'before'),el('pre',('+ '+t('AWS actual')+'\\n')+fmt(after),'after'));
  panel.append(grid);
}
function actionButton(label, fn){
  const b=el('button',label);b.type='button';b.addEventListener('click',fn);return b;
}
async function review(button){
  const key=button.dataset.resource,panel=button.nextElementSibling;
  button.disabled=true;panel.replaceChildren(el('p',t('Refreshing resource from AWS…')));
  try{
    const data=await api('review',key);
    panel.replaceChildren(el('p',(t('Live status')+': ')+data.status+' · '+data.type));
    for(const d of data.differences){
      diff(panel,d.kind+' · '+d.path,d.expected,d.actual);
      if(d.template_present){
        const source=el('details');source.append(el('summary',(t('Original template')+' · ')+d.template_property),el('pre',fmt(d.template)));panel.append(source);
      }
    }
    if(!data.differences.length)panel.append(el('p',t('No property differences returned by the current detection.')));
    if(data.original_resource){
      const source=el('details');source.append(el('summary',t('Original deployed resource definition')),el('pre',fmt(data.original_resource)));panel.append(source);
    }
    if(['MODIFIED','DELETED'].includes(data.status)){
      const actions=el('div'),preview=el('div');
      actions.append(actionButton(t('Keep template · plan AWS repair'),()=>prepare('keep',key,preview)),
                     actionButton(t('Keep AWS reality · propose template'),()=>prepare('adopt',key,preview)),
                     actionButton(t('Manual review · save evidence'),()=>prepare('manual',key,preview)));
      panel.append(actions,preview);
    }
  }catch(e){panel.replaceChildren(el('p',e.message,'error'));}
  finally{button.disabled=false;}
}
async function prepare(direction,key,panel){
  panel.replaceChildren(el('p',t('Preparing fresh plan…')));
  try{
    const p=await api('plan',key,{direction});
    panel.replaceChildren(el('h4',t(p.title)),el('p',t(p.note)),el('pre',fmt(p.preview)));
    const input=el('input');input.placeholder=p.confirmation;input.setAttribute('aria-label',t('Type confirmation'));
    const confirm=actionButton(direction==='keep'?t('Apply to AWS'):direction==='manual'?t('Save review bundle'):t('Save candidate template'),async()=>{
      if(input.value!==p.confirmation)return;
      confirm.disabled=true;
      try{
        const result=await api('apply',key,{plan:p.id,confirmation:input.value});
        panel.replaceChildren(el('p',t(result.message)),el('pre',fmt(result.result)));
      }catch(e){panel.replaceChildren(el('p',e.message+(' — '+t('Prepare a new plan before retrying.')),'error'));}
    });
    confirm.classList.add(direction==='keep'?'btn-danger':'btn-primary');
    confirm.disabled=true;input.addEventListener('input',()=>confirm.disabled=input.value!==p.confirmation);
    panel.append(el('p',t('Type {confirmation} to confirm:',{confirmation:p.confirmation})),input,confirm);
  }catch(e){
    panel.replaceChildren(el('p',e.message,'error'));
    if(direction!=='manual'){
      panel.append(el('p',t('Automatic action is blocked. Prepare a manual review with evidence and suggested corrections.')),
                   actionButton(t('Open manual review'),()=>prepare('manual',key,panel)));
    }
  }
}
document.querySelectorAll('button.review').forEach(b=>b.addEventListener('click',()=>review(b)));
function maybeReview(item){
  if(!item||!['MODIFIED','DELETED'].includes(item.dataset.status))return;
  const b=item.querySelector('button.review');
  if(b&&!b.disabled&&!b.nextElementSibling.hasChildNodes())review(b);
}
window.addEventListener('hashchange',()=>maybeReview(document.getElementById(location.hash.slice(1))));
document.querySelectorAll('details.resource > summary').forEach(s=>s.addEventListener('click',()=>{if(!s.parentElement.open)maybeReview(s.parentElement);}));
const tabLinks=[...document.querySelectorAll('nav [data-tab]')];
function selectTab(tab){
  for(const link of tabLinks){if(link.dataset.tab===tab)link.setAttribute('aria-current','page');else link.removeAttribute('aria-current');}
  document.getElementById('audit-menu').hidden=tab!=='audit';
  document.getElementById('verify-menu').hidden=tab!=='verify';
  document.getElementById('investigate-menu').hidden=tab!=='investigate';
  document.getElementById('audit-results').hidden=!['audit','repair'].includes(tab);
  document.getElementById('page-title').textContent=t({audit:'Audit stacks',repair:'Plan & Repair',verify:'Verify resource',investigate:'Investigate deletion'}[tab]);
}
function tabFromHash(){
  const hash=location.hash;
  if(hash==='#verify-menu')return 'verify';
  if(hash==='#investigate-menu')return 'investigate';
  if(hash==='#overview'||hash.startsWith('#resource-')||hash.startsWith('#stack-')||hash.startsWith('#group-'))return 'repair';
  return 'audit';
}
tabLinks.forEach(link=>link.addEventListener('click',()=>selectTab(link.dataset.tab)));
window.addEventListener('popstate',()=>{selectTab(tabFromHash());openTarget();});
const hash=location.hash;
selectTab(tabFromHash());
const menuToggle=document.getElementById('toggle-sidebar');
menuToggle.addEventListener('click',()=>{
  const hidden=document.body.classList.toggle('sidebar-collapsed');
  menuToggle.setAttribute('aria-expanded',String(!hidden));
});
const stackFilter=document.getElementById('stack-filter'), statusFilter=document.getElementById('stack-status-filter');
const stackRows=[...document.querySelectorAll('[data-stack-row]')];
function filterStacks(){
  const q=stackFilter.value.trim().toLowerCase(), status=statusFilter.value;
  let visible=0;
  for(const row of stackRows){
    const matches=row.dataset.stackName.toLowerCase().includes(q)&&(!status||row.dataset.stackStatus===status);
    row.hidden=!matches;
    if(matches)visible++;
  }
  document.getElementById('stack-filter-count').textContent=t('Showing {shown} of {total}',{shown:visible,total:stackRows.length});
}
stackFilter.addEventListener('input',filterStacks);statusFilter.addEventListener('change',filterStacks);
const findRows=[...document.querySelectorAll('[data-finding-row]')], findTabs=[...document.querySelectorAll('[data-finding-tab]')];
const findSearch=document.getElementById('finding-search'), findStack=document.getElementById('finding-stack');
const findPrev=document.getElementById('finding-prev'),findNext=document.getElementById('finding-next');
let findingStatus=findRows.some(r=>r.dataset.findingGroup==='modified')?'modified':findRows.some(r=>r.dataset.findingGroup==='deleted')?'deleted':'all',findingPage=0;
const pageSize=25;
function filterFindings(reset=true){
  if(reset)findingPage=0;
  const query=findSearch.value.trim().toLowerCase(), stack=findStack.value;
  const matched=findRows.filter(r=>(findingStatus==='all'||r.dataset.findingGroup===findingStatus)
    &&(!stack||r.dataset.findingStack===stack)
    &&(r.textContent+' '+(r.dataset.findingPhysical||'')).toLowerCase().includes(query));
  const pages=Math.max(1,Math.ceil(matched.length/pageSize));
  findingPage=Math.min(findingPage,pages-1);
  const shown=new Set(matched.slice(findingPage*pageSize,(findingPage+1)*pageSize));
  for(const row of findRows)row.hidden=!shown.has(row);
  for(const tab of findTabs)tab.setAttribute('aria-pressed',String(tab.dataset.findingTab===findingStatus));
  document.getElementById('finding-empty').hidden=matched.length!==0;
  document.getElementById('finding-count').textContent=t('Showing {shown} of {total}',{shown:shown.size,total:matched.length});
  document.getElementById('finding-page').textContent=t('Page {page} of {pages}',{page:findingPage+1,pages});
  findPrev.disabled=findingPage===0;findNext.disabled=findingPage+1>=pages;
}
function selectFinding(status){findingStatus=status;filterFindings();}
findTabs.forEach(b=>b.addEventListener('click',()=>selectFinding(b.dataset.findingTab)));
findSearch.addEventListener('input',()=>filterFindings());findStack.addEventListener('change',()=>filterFindings());
findPrev.addEventListener('click',()=>{findingPage--;filterFindings(false);});
findNext.addEventListener('click',()=>{findingPage++;filterFindings(false);});
document.getElementById('finding-clear').addEventListener('click',()=>{findSearch.value='';findStack.value='';selectFinding('all');});
function findingHash(){
  const target=document.getElementById(location.hash.slice(1));
  if(target&&target.dataset.findingTab){findSearch.value='';findStack.value='';selectFinding(target.dataset.findingTab);}
}
window.addEventListener('hashchange',findingHash);
findingHash();filterFindings();
document.getElementById('ui-language').addEventListener('change',event=>{
  const url=new URL(location.href);url.searchParams.set('lang',event.target.value);location.assign(url.href);
});
const pdfButton=document.getElementById('download-pdf'),pdfStatus=document.getElementById('pdf-status');
pdfButton.addEventListener('click',async()=>{
  pdfButton.disabled=true;pdfStatus.textContent=t('Downloading PDF…');
  try{
    const res=await fetch('/api/pdf',{method:'POST',headers:{'Content-Type':'application/json','X-Review-Token':token},
      body:JSON.stringify({revision,lang:document.documentElement.lang})});
    if(!res.ok){const error=await res.json();throw Error(error.error||t('Request failed'));}
    const objectURL=URL.createObjectURL(await res.blob());
    const a=el('a');a.href=objectURL;
    a.download=(res.headers.get('Content-Disposition')||'').match(/filename="([^"]+)"/)?.[1]||'drift-audit.pdf';
    document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(objectURL),1000);
    pdfStatus.textContent=t('PDF downloaded.');
  }catch(e){pdfStatus.textContent=e.message;}finally{pdfButton.disabled=false;}
});
maybeReview(document.getElementById(hash.slice(1)));
const auditButton=document.getElementById('run-audit'), auditStatus=document.getElementById('audit-status'), auditBar=document.getElementById('audit-bar');
const profileSelect=document.getElementById('aws-profile'), profileStatus=document.getElementById('profile-status');
const cancelButton=document.getElementById('cancel-audit');
const originalProfile=profileSelect.value;
profileSelect.addEventListener('change',async()=>{
  const chosen=profileSelect.value;
  if(!window.confirm(t('Switch AWS profile? The current audit view and pending plans will be cleared.'))){
    profileSelect.value=originalProfile;return;
  }
  profileSelect.disabled=true;
  try{
    await api('profile',null,{profile:chosen||null});
    location.replace(location.pathname+location.search);
  }catch(e){profileStatus.textContent=e.message;profileSelect.value=originalProfile;profileSelect.disabled=false;}
});
cancelButton.addEventListener('click',async()=>{
  cancelButton.disabled=true;
  try{await api('cancel',null);auditStatus.textContent=t('Cancelling audit…');}
  catch(e){auditStatus.textContent=e.message;cancelButton.disabled=false;}
});
const delay=ms=>new Promise(resolve=>setTimeout(resolve,ms));
async function watchAudit(){
  auditButton.disabled=true;profileSelect.disabled=true;cancelButton.hidden=false;
  try{
    while(true){
      const s=await api('status',null);
      auditStatus.textContent=s.phase&&s.running?s.message.replace(s.phase,t(s.phase)):t(s.message);
      auditBar.hidden=false;if(s.total){auditBar.max=s.total;auditBar.value=s.completed;}else{auditBar.removeAttribute('value');}
      cancelButton.disabled=Boolean(s.cancelling||s.finalizing);
      if(!s.running){
        cancelButton.hidden=true;
        if(s.cancelled){auditStatus.textContent=s.phase&&s.running?s.message.replace(s.phase,t(s.phase)):t(s.message);profileSelect.disabled=false;auditButton.disabled=false;return;}
        if(s.error)throw Error(s.error);
        location.reload();return;
      }
      await delay(1000);
    }
  }catch(e){auditStatus.textContent=e.message;auditButton.disabled=false;profileSelect.disabled=false;cancelButton.hidden=true;}
}
auditButton.addEventListener('click',async()=>{
  auditButton.disabled=true;profileSelect.disabled=true;
  try{
    await api('audit',null,{stack:document.getElementById('audit-stack').value.trim()});
    await watchAudit();
  }catch(e){auditStatus.textContent=e.message;auditButton.disabled=false;profileSelect.disabled=false;}
});
if(document.body.dataset.running==='true')watchAudit();
for(const action of ['verify','investigate']){
  const button=document.getElementById('run-'+action), output=document.getElementById(action+'-result');
  button.addEventListener('click',async()=>{
    button.disabled=true;output.textContent=t('Working…');
    try{
      const extra={stack:document.getElementById(action+'-stack').value.trim(),logical:document.getElementById(action+'-resource').value.trim()};
      if(action==='investigate'){
        extra.log_group=document.getElementById('log-group').value.trim();
        extra.since=document.getElementById('since').value;extra.accept_cost=document.getElementById('accept-cost').checked;
        if(extra.log_group&&!document.getElementById('accept-cost').checked)throw Error(t('Confirm possible Logs Insights charges first.'));
      }
      output.textContent=fmt(await api(action,null,extra));
    }catch(e){output.textContent=e.message;}finally{button.disabled=false;}
  });
}
"""


class ReviewSession:
    def __init__(self, aws, report, meta, directory, cli):
        self.aws, self.report, self.meta, self.directory, self.cli = aws, report, meta, directory, cli
        self.token = secrets.token_urlsafe(32)
        self.nonce = secrets.token_urlsafe(24)
        self.plans = {}
        self.revision = secrets.token_urlsafe(12)
        self.running = False
        self.audit_error = None
        self.last_report = None
        self.progress = None
        self.job_lock = threading.Lock()
        self.cancel_event = threading.Event()
        self.cancelled = False
        self.finalizing = False
        self.worker = None

    def profile_options(self):
        try:
            profiles = self.aws.list_profiles()
            if not isinstance(profiles, list):
                raise ReviewError("Could not list AWS profiles")
            return profiles, None
        except (OSError, subprocess.SubprocessError, self.cli.Failure, ReviewError) as exc:
            return [], str(exc)

    def switch_profile(self, profile):
        profiles, error = self.profile_options()
        if profile is not None and (not isinstance(profile, str) or profile not in profiles):
            raise ReviewError(error or "Profile is not in local AWS CLI configuration")
        if profile != self.aws.profile:
            self.aws = self.cli.AWS(profile, self.aws.region)
            self.plans.clear()
            self.report = []
            self.meta = metadata(profile, self.aws.region, "No audit yet")
            self.last_report = self.progress = self.audit_error = None
            self.cancelled = False
            self.revision = secrets.token_urlsafe(12)
        return {"profile": profile, "region": self.aws.region}

    @staticmethod
    def validate_stack(stack):
        if not isinstance(stack, str) or not re.fullmatch(r"(?:[A-Za-z][A-Za-z0-9-]*|arn:[A-Za-z0-9:_/-]+)", stack) or len(stack) > 1024:
            raise ReviewError("Enter a valid stack name or ARN")
        return stack

    def audit_job(self, stack):
        self.progress = AuditProgress(io.StringIO(), False)
        try:
            audit_aws = self.cli.AWS(self.aws.profile, self.aws.region, cancel_event=self.cancel_event)
            audit_aws.check_cancelled()
            progress = self.progress
            if stack == "all":
                stacks = audit_aws.call("cloudformation", "list-stacks").get("StackSummaries", [])
                targets = [s["StackId"] for s in sorted(stacks, key=lambda s: bool(s.get("ParentId")))
                           if s["StackStatus"] != "DELETE_COMPLETE"]
            else:
                targets = [stack]
            progress.discover(targets)
            visited = set()
            report = []
            for target in targets:
                audit_aws.check_cancelled()
                report.extend(self.cli.audit(audit_aws, target, visited, progress))
            with self.job_lock:
                audit_aws.check_cancelled()
                self.finalizing = True
            progress.stage("Writing report")
            meta = metadata(self.aws.profile, self.aws.region, stack if stack != "all" else "All non-deleted stacks in selected region")
            path = Path(self.directory) / report_path("").name
            saved = write_report(path, report, meta)
            self.report, self.meta, self.last_report = report, meta, str(saved)
            self.revision = secrets.token_urlsafe(12)
        except self.cli.AuditCancelled:
            self.cancelled = True
        except Exception as exc:
            self.audit_error = str(exc)
        finally:
            with self.job_lock:
                self.finalizing = False
                self.running = False

    def job_status(self):
        progress = self.progress
        message = "Discovering stacks"
        total = completed = 0
        phase = "Discovering stacks"
        if progress:
            with progress.lock:
                message = progress._line()
                total, completed = len(progress.known), len(progress.completed)
                phase = progress.phase
        if self.running and self.cancel_event.is_set():
            message = "Cancelling audit locally…"
        if not self.running:
            message = ("Audit cancelled. No incomplete report saved. AWS detections already started may continue."
                       if self.cancelled else self.audit_error or self.last_report or "Ready")
        return {"running": self.running, "message": message, "error": self.audit_error,
                "total": total, "completed": completed, "cancelled": self.cancelled, "phase": phase,
                "cancelling": self.running and self.cancel_event.is_set(), "finalizing": self.finalizing}


    def resource(self, key):
        if not isinstance(key, str) or not re.fullmatch(r"\d{1,6}:\d{1,6}", key):
            raise ReviewError("Invalid resource")
        i, j = map(int, key.split(":"))
        try:
            entry = self.report[i]
            resource = entry["resources"][j]
        except (KeyError, IndexError):
            raise ReviewError("Resource not in this audit")
        return entry["stack"], resource["logical_id"]

    def fresh(self, key):
        stack, logical = self.resource(key)
        return snapshot(self.aws, stack, logical, self.cli.TemplateLoader, self.cli.one_drift)

    def prepare(self, key, direction):
        stack, logical = self.resource(key)
        if direction == "keep":
            plan = self.cli.build_plan(self.aws, stack, logical)
            if plan["action"] == "none":
                raise ReviewError("Resource already in sync")
            return plan, plan, "Restore AWS to template", "Only supported SQS adapters can apply changes. State is rechecked before writing.", f"APPLY {logical}"
        if direction == "adopt":
            drift, template, _ = self.fresh(key)
            tag_changes = any(property_root(d.get("PropertyPath")) == "Tags" for d in drift.get("PropertyDifferences", []))
            stack_tags = self.cli.stack_info(self.aws, stack).get("Tags", []) if tag_changes else None
            candidate, changes = adopt_candidate(drift, template, logical, stack_tags=stack_tags)
            # Fingerprint includes both original and proposed template to detect any change.
            payload = {"original": template, "candidate": candidate, "changes": changes}
            return payload, changes, "Adopt AWS reality", "Saves a NEW JSON template candidate locally. Does not deploy or edit your source repository.", f"SAVE {logical}"
        if direction == "manual":
            drift, template, _ = self.fresh(key)
            context_error = None
            try:
                info = self.cli.stack_info(self.aws, stack)
            except self.cli.Failure as exc:
                info, context_error = {}, str(exc)
            evidence = manual_resolution(drift, template, logical, info, self.aws.profile, self.aws.region, stack)
            if context_error:
                evidence["stack_context_error"] = context_error
                evidence["guidance"] += " Stack context was unavailable; inherited tags could not be verified."
            return evidence, evidence, "Manual review", "Saves evidence and suggested corrections locally. No AWS changes or template deployment.", f"REVIEW {logical}"
        raise ReviewError("Invalid action")

    def dispatch(self, action, data):
        if action == "status":
            return self.job_status()
        if data.get("revision") != self.revision:
            raise ReviewError("Audit or AWS profile changed; reload the page before continuing")
        if action == "cancel":
            with self.job_lock:
                if not self.running:
                    raise ReviewError("No active audit")
                if self.finalizing:
                    raise ReviewError("Audit is completing its report; wait for it to finish")
                self.cancel_event.set()
            return {"cancelling": True}
        if self.running:
            raise ReviewError("Audit is running; wait or cancel before starting another action")
        if action == "profile":
            return self.switch_profile(data.get("profile"))
        if action == "audit":
            stack = self.validate_stack(data.get("stack"))
            self.plans.clear()
            self.cancel_event = threading.Event()
            self.cancelled = self.finalizing = False
            self.running, self.audit_error, self.progress = True, None, None
            self.worker = threading.Thread(target=self.audit_job, args=(stack,), daemon=True)
            self.worker.start()
            return {"running": True}
        if action in ("verify", "investigate"):
            stack = self.validate_stack(data.get("stack"))
            logical = data.get("logical")
            if not isinstance(logical, str) or not re.fullmatch(r"[A-Za-z0-9]{1,255}", logical):
                raise ReviewError("Enter a valid logical resource ID")
            if action == "verify":
                return self.cli.drift_summary(self.cli.one_drift(self.aws, stack, logical))
            group, since = data.get("log_group"), data.get("since")
            if group and data.get("accept_cost") is not True:
                raise ReviewError("Confirm possible Logs Insights charges")
            if group and (not isinstance(group, str) or not re.fullmatch(r"[A-Za-z0-9_./#-]{1,512}", group)
                          or not isinstance(since, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", since)):
                raise ReviewError("Enter a valid log group and UTC start date")
            return self.cli.investigate(self.aws, stack, logical, group or None, since or None)
        key = data.get("key")
        self.resource(key)
        if action == "review":
            drift, _, resource = self.fresh(key)
            return view(drift, resource)
        if action == "plan":
            direction = data.get("direction")
            payload, preview, title, note, confirmation = self.prepare(key, direction)
            # Only one outstanding plan per session; a new preview invalidates the previous one.
            self.plans.clear()
            identifier = secrets.token_urlsafe(24)
            self.plans[identifier] = (key, direction, payload, confirmation, time.monotonic())
            return {"id": identifier, "preview": preview, "title": title, "note": note, "confirmation": confirmation}
        if action == "apply":
            plan_id = data.get("plan")
            if not isinstance(plan_id, str):
                raise ReviewError("Invalid plan")
            saved = self.plans.pop(plan_id, None)
            if not saved:
                raise ReviewError("Plan expired or already used; prepare a new plan")
            saved_key, direction, payload, confirmation, created = saved
            if saved_key != key or data.get("confirmation") != confirmation or time.monotonic()-created > 300:
                raise ReviewError("Confirmation mismatch or plan expired")
            if direction == "keep":
                result = self.cli.apply_plan(self.aws, payload)
                return {"message": "Repair attempted; verification result below.", "result": result}
            fresh, _, _, _, _ = self.prepare(key, direction)
            if canonical(fresh) != canonical(payload):
                raise ReviewError("State changed since preview; prepare a new plan")
            _, logical = self.resource(key)
            if not re.fullmatch(r"[A-Za-z0-9]+", logical):
                raise ReviewError("Invalid logical resource ID")
            if direction == "manual":
                path = save_candidate(payload, logical, self.directory, kind="manual-review")
                return {"message":"Manual review saved locally. Use the recommendations in your deployment workflow.", "result":{"path":path}}
            path = save_candidate(payload["candidate"], logical, self.directory)
            return {"message": "Candidate saved locally. Review and deploy through your normal CloudFormation workflow.", "result": {"path": path}}
        raise ReviewError("Unknown action")

    def page(self, lang="en"):
        lang = language(lang)
        t = lambda text: html_escape(tr(lang, text))
        html = render_html(self.report, self.meta, live=True, lang=lang)
        html = html.replace("</head>", f'<meta name="review-token" content="{self.token}">'
                            f'<meta name="review-revision" content="{self.revision}"></head>', 1)
        profiles, error = self.profile_options()
        options = ['<option value=""' + (' selected' if self.aws.profile is None else '') + f'>{t("Default credential chain")}</option>']
        if self.aws.profile and self.aws.profile not in profiles:
            profiles = [self.aws.profile] + profiles
        for profile in profiles:
            # HTML attribute and text are escaped independently.
            selected = " selected" if profile == self.aws.profile else ""
            options.append(f'<option value="{html_escape(profile)}"{selected}>{html_escape(profile)}</option>')
        disabled = " disabled" if self.running else ""
        selector = (f'<div class="profile-switch"><label for="aws-profile">{t("AWS profile")}</label>'
                    f'<select id="aws-profile"{disabled}>{"".join(options)}</select>'
                    f'<span class="muted region-pill">{t("Region")}: {html_escape(self.aws.region)}</span>'
                    f'<span id="profile-status" class="muted" aria-live="polite">{html_escape(error or "")}</span>'
                    f'<label for="ui-language">{t("Language")}</label><select id="ui-language" aria-label="{t("Language")}">'
                    f'<option value="en"{" selected" if lang=="en" else ""}>English</option><option value="es"{" selected" if lang=="es" else ""}>Español</option></select>'
                    f'<button type="button" id="cancel-audit" hidden>{t("Cancel audit")}</button></div>')
        topbar = ('<header class="console-topbar"><div class="console-brand">'
                  '<button id="toggle-sidebar" class="menu-toggle" type="button" aria-label="Toggle navigation" '
                  'aria-controls="console-sidebar" aria-expanded="true">☰</button>'
                  '<span>CFN Drift Manager</span></div>' + selector + '</header>')
        topbar = topbar.replace('aria-label="Toggle navigation"', f'aria-label="{t("Toggle navigation")}"')
        sidebar = """
<aside class="sidebar" id="console-sidebar">
<div class="side-title">CloudFormation drift</div>
<nav class="side-nav" aria-label="Console navigation">
<a data-tab="audit" href="#audit-menu" aria-current="page">Audit</a>
<a data-tab="repair" href="#overview">Plan &amp; Repair</a>
<a data-tab="verify" href="#verify-menu">Verify</a>
<a data-tab="investigate" href="#investigate-menu">Investigate</a>
</nav>
<hr class="sidebar-separator">
<div class="side-context"><strong>Local session</strong>Reports and template proposals stay on this machine.</div>
</aside>
"""
        menu = """
<section class="card control-panel" id="audit-menu">
<div class="panel-heading"><h2>Audit configuration</h2></div>
<div class="panel-body">
<div class="field-row"><label class="field"><span>Stack name, ARN or all</span><input id="audit-stack" value="all"></label>
<div class="field-actions"><button type="button" class="btn-primary" id="run-audit">Run audit</button></div></div>
<progress id="audit-bar" aria-label="Audit progress" hidden></progress>
<p id="audit-status" class="audit-feedback" aria-live="polite"></p>
</div></section>
<section class="card control-panel" id="verify-menu" hidden>
<div class="panel-heading"><h2>Verify resource</h2></div>
<div class="panel-body"><div class="field-row">
<label class="field"><span>Stack</span><input id="verify-stack" placeholder="Stack name or ARN"></label>
<label class="field"><span>Logical ID</span><input id="verify-resource" placeholder="Resource logical ID"></label>
<div class="field-actions"><button type="button" class="btn-primary" id="run-verify">Verify</button></div>
</div><pre id="verify-result" class="result"></pre></div></section>
<section class="card control-panel" id="investigate-menu" hidden>
<div class="panel-heading"><h2>Investigate deletion</h2></div>
<div class="panel-body">
<p class="muted">SQS only. CloudTrail Event History covers the last 90 days. Historical Logs Insights queries may incur charges.</p>
<div class="field-row"><label class="field"><span>Stack</span><input id="investigate-stack" placeholder="Stack name or ARN"></label>
<label class="field"><span>Logical ID</span><input id="investigate-resource" placeholder="Resource logical ID"></label></div>
<div class="field-row" style="margin-top:14px">
<label class="field"><span>CloudWatch log group (optional)</span><input id="log-group"></label>
<label class="field"><span>UTC date</span><input id="since" type="date"></label></div>
<label class="field-check"><input type="checkbox" id="accept-cost"> Accept possible Logs Insights charges</label>
<div class="field-actions"><button type="button" class="btn-primary" id="run-investigate">Investigate</button></div>
<pre id="investigate-result" class="result"></pre></div></section>
"""
        sidebar, menu = static_markup(lang, sidebar), static_markup(lang, menu)
        snapshot = '<div class="snapshot-strip">' + ''.join(
            f'<span><b>{t(label)}:</b> {t(self.meta[key]) if key == "scope" and self.meta[key] in ("No audit yet","All non-deleted stacks in selected region") else html_escape(self.meta[key])}</span>'
            for label, key in (("Scope", "scope"), ("Profile", "profile"), ("Region", "region"), ("Generated (UTC)", "generated_at"))
        ) + '</div>'
        if self.last_report:
            snapshot += f'<p class="muted">{t("Latest report")}: <code>{html_escape(self.last_report)}</code></p>'
        pdf_disabled = " disabled" if self.meta.get("scope") == "No audit yet" or self.running else ""
        snapshot += (f'<div class="report-actions"><button id="download-pdf" type="button"{pdf_disabled}>{t("Download PDF")}</button>'
                     '<span id="pdf-status" aria-live="polite"></span></div>')
        # Keep the report renderer independent; replace only its document shell in live mode.
        head, _, body = html.partition("<body><main>")
        _, _, report_body = body.partition("</header>")
        report_body, _, _ = report_body.partition("</main>")
        head = head.replace("</head>", "<style>"+CONSOLE_CSS+"</style></head>", 1)
        return (head + f'<body class="console" data-running="{str(self.running).lower()}">'
                + topbar + '<div class="console-shell">' + sidebar
                + f'<main class="workspace"><h1 class="page-title" id="page-title">{t("Audit stacks")}</h1>'
                + menu + '<div id="audit-results">' + snapshot + report_body
                + '</div></main></div>'
                + f'<script nonce="{self.nonce}">{NAV_SCRIPT}\nconst translations={json.dumps(ES if lang=="es" else {},ensure_ascii=False)};\n{SCRIPT}</script></body></html>')


def serve(aws, report, meta, directory, cli):
    session = ReviewSession(aws, report, meta, Path(directory), cli)

    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            super().setup()
            self.connection.settimeout(15)

        def log_message(self, *_):
            pass

        def reply(self, code, data, kind="application/json"):
            body = (json.dumps(data, ensure_ascii=False, default=str) if kind == "application/json" else data).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", kind + "; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy", f"default-src 'none'; script-src 'nonce-{session.nonce}'; style-src 'unsafe-inline'; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.headers.get("Host") != host or urlsplit(self.path).path != "/":
                self.reply(404, {"error": "Not found"})
                return
            self.reply(200, session.page(language(parse_qs(urlsplit(self.path).query).get("lang", ["en"])[0])), "text/html")

        def do_POST(self):
            if (self.headers.get("Host") != host or self.headers.get("Origin") != "http://" + host
                or not hmac.compare_digest(self.headers.get("X-Review-Token", ""), session.token)):
                self.reply(403, {"error": "Invalid local review session"})
                return
            if self.path not in ("/api/review", "/api/plan", "/api/apply", "/api/audit", "/api/status", "/api/verify", "/api/investigate", "/api/profile", "/api/cancel", "/api/pdf"):
                self.reply(404, {"error": "Not found"})
                return
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 16384 or self.headers.get("Content-Type") != "application/json":
                    raise ReviewError("Invalid request")
                data = json.loads(self.rfile.read(size))
                if not isinstance(data, dict):
                    raise ReviewError("Invalid request")
                if self.path == "/api/pdf":
                    if data.get("revision") != session.revision or session.running or session.meta.get("scope") == "No audit yet":
                        raise ReviewError("Complete an audit and reload the page before downloading")
                    from .pdf_report import render_pdf
                    pdf = render_pdf(session.report, session.meta, language(data.get("lang")))
                    self.send_response(200)
                    self.send_header("Content-Type", "application/pdf")
                    stamp = re.sub(r"[^0-9T]", "", session.meta["generated_at"].split("+")[0])[:15]
                    self.send_header("Content-Disposition", f'attachment; filename="drift-audit-{stamp}.pdf"')
                    self.send_header("Content-Length", str(len(pdf)))
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("X-Content-Type-Options", "nosniff")
                    self.end_headers()
                    self.wfile.write(pdf)
                    return
                result = session.dispatch(self.path.split("/")[-1], data)
                self.reply(200, result)
            except (ReviewError, cli.Failure, ValueError, KeyError, TypeError, OSError) as exc:
                self.reply(400, {"error": str(exc)})
            except Exception:
                self.reply(500, {"error": "Unexpected review error; no automatic retry"})

    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        host = f"127.0.0.1:{server.server_port}"
        print(f"Interactive audit: http://{host}/ (Ctrl+C to stop)", file=sys.stderr, flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            session.cancel_event.set()
            if session.worker is not None:
                session.worker.join(timeout=4)
            print("Review server stopped.", file=sys.stderr)
