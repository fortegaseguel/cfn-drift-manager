"""Local-only, explicit-confirmation review server. No remote listener."""
from http.server import BaseHTTPRequestHandler, HTTPServer
import copy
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
from .review import ReviewError, snapshot, view, adopt_candidate, save_candidate, canonical, manual_resolution, property_root, load_original, object_value

from . import local_source as source
from . import reconcile
from . import settings
from .folder_picker import FolderPicker

SCRIPT = """
const t=(text,params={})=>(translations[text]||text).replace(/\\{(\\w+)\\}/g,(m,k)=>params[k]??m);
const token=document.querySelector('meta[name="review-token"]').content;
let revision=document.querySelector('meta[name="review-revision"]').content;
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
function sourceDiff(panel,changes){
  for(const d of changes){
    panel.append(el('div',d.path,'diffpath'));
    const grid=el('div',undefined,'diffgrid');
    grid.append(el('pre','− '+t('Deployed template')+'\\n'+(d.before_present?fmt(d.before):t('Absent')),'before'),
                el('pre','+ '+t('Local template')+'\\n'+(d.after_present?fmt(d.after):t('Absent')),'after'));
    panel.append(grid);
  }
}
function sourceStatus(panel, data){
  panel.append(el('p',t('Local source')+': '+t(data.status)+(data.path?' · '+data.path:'')+
    (data.account?' · '+data.account+' / '+t(data.environment):'')));
  if(data.match_reason==='resource_identity')panel.append(el('p',t('Matched by unique resource identity'),'muted'));
  if(data.error)panel.append(el('p',data.error,'error'));
}
function threeWay(panel,data){
  const local=data.local_source;
  sourceStatus(panel,local);
  if(local.status!=='matched')return;
  const grid=el('div',undefined,'threeway-grid');
  for(const [name,value,extra] of [
    ['Local template',local.local_resource,null],
    ['Deployed template',data.original_resource,local.expected_properties],
    ['AWS actual',local.actual_properties,null]]){
    const col=el('div',undefined,'threeway-col');
    col.append(el('h4',t(name)),el('pre',fmt(value)));
    if(extra!==null&&extra!==undefined){
      const details=el('details');details.append(el('summary',t('Resolved stack expectations')),el('pre',fmt(extra)));col.append(details);
    }
    grid.append(col);
  }
  panel.append(grid,el('h4',t('Local vs deployed changes')));
  if(local.differences.length)sourceDiff(panel,local.differences);
  else panel.append(el('p',t('Local and deployed resource definitions match.')));
}
async function stackSource(button, path=null){
  const key=button.dataset.sourceStack,panel=button.nextElementSibling;
  button.disabled=true;panel.replaceChildren(el('p',t('Searching local templates…')));
  try{
    const data=await api(path===null?'source-stack':'source-bind',key,path===null?{}:{path});
    panel.replaceChildren();sourceStatus(panel,data);
    if(data.status!=='matched'){
      const controls=el('div',undefined,'field-row');
      const select=el('select'),manual=el('input');
      select.setAttribute('aria-label',t('Matching templates'));manual.placeholder=t('Relative template path');
      if(data.candidates.length){
        for(const candidate of data.candidates){
          const o=el('option',candidate);o.value=candidate;select.append(o);
        }
        controls.append(select,actionButton(t('Bind selected template'),()=>stackSource(button,select.value)));
      }
      if(!['not_configured','environment_required'].includes(data.status)){
        controls.append(manual,actionButton(t('Bind path'),()=>{if(manual.value.trim())stackSource(button,manual.value.trim());}));
      }
      panel.append(controls);return;
    }
    const summary=el('p',data.inventory.length+' '+t('Resources')+' · '+data.inventory.filter(r=>!['MATCH','AWS_ONLY'].includes(r.status)).length+' '+t('Local changes'));
    panel.append(summary);
    const search=el('input');search.placeholder=t('Search logical ID or status');
    const changed=el('input');changed.type='checkbox';changed.checked=true;
    const label=el('label',t('Show only differences and unverified resources'));label.prepend(changed);
    panel.append(search,label);
    const rows=el('div');panel.append(rows);
    function paint(){
      rows.replaceChildren();
      for(const row of data.inventory){
        if(changed.checked&&row.status==='MATCH'&&row.aws_status==='IN_SYNC')continue;
        if(![row.logical_id,row.status,row.aws_status].join(' ').toLowerCase().includes(search.value.toLowerCase()))continue;
        const item=el('details');item.append(el('summary',row.logical_id+' · '+t(row.status)+' · AWS '+row.aws_status));
        if(row.resource_key){
          const a=el('a',t('Review live differences'));a.href='#resource-'+row.resource_key.replace(':','-');item.append(a);
        }
        sourceDiff(item,row.differences);rows.append(item);
      }
    }
    search.addEventListener('input',paint);changed.addEventListener('change',paint);paint();
    if(data.template_sections.length){
      const sections=el('details');sections.append(el('summary',t('Other template sections')));sourceDiff(sections,data.template_sections);panel.append(sections);
    }
  }catch(e){panel.replaceChildren(el('p',e.message,'error'));}
  finally{button.disabled=false;}
}
function actionButton(label, fn){
  const b=el('button',label);b.type='button';b.addEventListener('click',fn);return b;
}
async function review(button){
  const key=button.dataset.resource,panel=button.nextElementSibling;
  button.disabled=true;panel.replaceChildren(el('p',t('Loading audit snapshot…')));
  try{
    const data=await api('reconcile-review',key);
    panel.replaceChildren(el('p',data.status+' · '+data.logical));
    if(!data.rows.length)panel.append(el('p',t('No editable property differences in this audit.')));
    for(const row of data.rows){
      const section=el('div',undefined,'reconcile-property');
      section.append(el('h4',row.property+(row.drift?' · Drift':'')));
      const grid=el('div',undefined,'threeway-grid');
      const editor=el('textarea');editor.rows=4;
      const absent=el('input');absent.type='checkbox';
      const absentLabel=el('label',t('Remove property'));absentLabel.prepend(absent);
      const feedback=el('p',row.staged?t(row.approved?'Approved — ready to save or deploy':'Staged'):'','muted');
      const setEditor=cell=>{editor.value=JSON.stringify(cell.value,null,2);absent.checked=!cell.present;};
      setEditor(row.staged||row.deployed);
      async function stage(direction){
        try{
          let extra={property:row.property,direction,approve:direction!=='remove'};
          if(direction==='manual')extra.manual={present:!absent.checked,value:absent.checked?null:JSON.parse(editor.value)};
          const result=await api('reconcile-stage',key,extra);
          const decision=result.pending.find(r=>r.stack===data.stack&&r.logical===data.logical&&r.property===row.property);
          setEditor(decision?decision.value:row.deployed);
          feedback.textContent=direction==='remove'?t('Decision removed'):t('Approved — ready to save or deploy');
          document.getElementById('batch-feedback').replaceChildren();
          await pending();
        }catch(e){feedback.textContent=e.message;}
      }
      for(const [dir,label] of [['local','Local template'],['deployed','Deployed template'],['actual','AWS actual']]){
        const cell=row[dir],col=el('div',undefined,'threeway-col');
        col.append(el('h4',t(label)),el('pre',!cell.known?t('not reported'):cell.present?JSON.stringify(cell.value,null,2):t('Absent')));
        const b=actionButton(t('Select and approve'),()=>stage(dir));b.disabled=!cell.known;col.append(b);
        if(dir==='deployed'&&row.expected.known&&JSON.stringify(row.expected.value)!==JSON.stringify(cell.value))col.append(el('p',t('Resolved stack expectations')),el('pre',fmt(row.expected.value)));
        grid.append(col);
      }
      if(row.property==='Tags'){
        const table=el('table');const h=el('tr');for(const v of ['Key','Local template','Deployed template','AWS actual'])h.append(el('th',t(v)));table.append(h);
        const indexes=['local','deployed','actual'].map(k=>Array.isArray(row[k].value)?new Map(row[k].value.filter(v=>typeof v.Key==='string').map(v=>[v.Key,v.Value])):new Map());
        for(const k of [...new Set(indexes.flatMap(m=>[...m.keys()]))].sort()){
          const tr=el('tr');tr.append(el('td',k));for(const m of indexes)tr.append(el('td',m.has(k)?fmt(m.get(k)):'—'));table.append(tr);
        }
        section.append(table);
      }
      section.append(grid,el('label',t('Final value (JSON)')),editor,absentLabel,
        actionButton(t('Approve edited value'),()=>stage('manual')),actionButton(t('Remove decision'),()=>stage('remove')),feedback);
      panel.append(section);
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
      if(direction==='adopt'&&e.message.includes('local and AWS both changed')){
        panel.append(actionButton(t('Use AWS values for conflicting local literals'),()=>prepare('adopt_override',key,panel)));
      }
    }
  }
}
document.querySelectorAll('button.review').forEach(b=>b.addEventListener('click',()=>review(b)));
document.querySelectorAll('button.source-stack').forEach(b=>b.addEventListener('click',()=>stackSource(b)));
const sourceConfig=document.getElementById('save-source');

const catalogPanel=document.getElementById('source-catalog');
let linkedRoot=document.getElementById('source-root').value,sourceBusy=false;
const configStatus=document.getElementById('source-status');
let scopeGeneration=0,scopeTimer;
async function browseTemplates(){
  const generation=++scopeGeneration, stack=auditTarget();
  catalogPanel.replaceChildren();
  if(!linkedRoot){catalogPanel.append(el('p',t('Link a template directory in Settings.'),'muted'));return;}
  if(!stack){catalogPanel.append(el('p',t('Select stacks to see their local templates.'),'muted'));return;}
  if(auditLocked){catalogPanel.append(el('p',t('Template actions are paused while an operation runs.'),'muted'));return;}
  catalogPanel.append(el('p',t('Matching selected stacks…')));
  try{
    const data=await api('source-scope',null,{stack});
    if(generation!==scopeGeneration)return;
    catalogPanel.replaceChildren();
    for(const row of data.rows){
      const item=el('div',undefined,'scoped-template');
      item.append(el('strong',row.name),el('p',t(row.status)+(row.path?' · '+row.path:'')));
      if(row.error)item.append(el('p',row.error,'error'));
      if(row.status==='matched'){
        item.append(actionButton(t('Review template'),async()=>{
          try{const d=await api('source-file',null,{path:row.path});const pre=el('pre',fmt(d.template));item.append(pre);}
          catch(e){item.append(el('p',e.message,'error'));}
        }));
      }else if(row.status==='not_found'||row.status==='ambiguous'){
        const path=el('input');path.placeholder=t(row.status==='not_found'?'Relative YAML path (.yaml or .yml)':'Relative template path');
        if(row.status==='not_found')path.value=row.name+'.yaml';
        if(row.candidates?.length){
          const select=el('select');
          for(const candidate of row.candidates){const option=el('option',candidate);option.value=candidate;select.append(option);}
          path.value=select.value;select.addEventListener('change',()=>path.value=select.value);item.append(select);
        }
        item.append(path,actionButton(t(row.status==='not_found'?'Create local template':'Bind selected template'),async()=>{
          try{await api(row.status==='not_found'?'source-create':'source-scope-bind',null,{stack:row.stack,path:path.value});
            await browseTemplates();await pending();document.getElementById('source-status').textContent=t('Local template linked. Existing AWS audit is unchanged.');}
          catch(e){item.append(el('p',e.message,'error'));}
        }));
      }
      catalogPanel.append(item);
    }
    if(data.unmatched?.length){
      const extras=el('details');extras.append(el('summary',t('Local templates without a matching stack')+' ('+data.unmatched.length+')'));
      for(const path of data.unmatched)extras.append(actionButton(path,async()=>{try{const d=await api('source-file',null,{path});extras.append(el('pre',fmt(d.template)));}catch(e){extras.append(el('p',e.message,'error'));}}));
      catalogPanel.append(extras);
    }
  }catch(e){if(generation===scopeGeneration)catalogPanel.replaceChildren(el('p',e.message,'error'));}
  updateSourceControls();
}
function scheduleSources(){++scopeGeneration;clearTimeout(scopeTimer);if(!document.getElementById('source-menu').hidden)scopeTimer=setTimeout(browseTemplates,250);}
function updateSourceControls(){
  const locked=auditLocked||sourceBusy;
  sourceConfig.disabled=locked;document.getElementById('choose-source-folder').disabled=locked;document.getElementById('source-root').disabled=locked;
  catalogPanel.querySelectorAll('button,input,select').forEach(control=>control.disabled=locked);
  document.getElementById('source-lock-message').hidden=!auditLocked;
  document.getElementById('linked-root-label').textContent=linkedRoot||t('No directory linked');
}
sourceConfig.addEventListener('click',async()=>{
  if(auditLocked||sourceBusy)return;
  sourceBusy=true;updateAuditControls();updateDiagnosticControls();
  try{
    const result=await api('source-config',null,{root:document.getElementById('source-root').value});
    revision=result.revision;linkedRoot=result.root;document.getElementById('source-root').value=linkedRoot;
    configStatus.textContent=t(result.configured?'Directory linked.':'Directory unlinked.')+(result.changed&&result.pending?' '+t('Pending decisions kept; approve them again before deployment.'):'');
    if(result.changed){
      // A previous report remains the original audit; invalidate only stale local comparison panels.
      document.querySelectorAll('.review-panel,.source-catalog-detail').forEach(p=>p.replaceChildren());
      catalogPanel.replaceChildren();document.getElementById('batch-feedback').replaceChildren();
      if(!auditLocked)await pending();
    }
    if(linkedRoot&&accountConnected){try{const home=await api('source-home',null);document.getElementById('home-templates').textContent=home.count??'—';}catch{}}
    else document.getElementById('home-templates').textContent='—';
    scheduleSources();
  }catch(e){configStatus.textContent=e.message;}
  finally{sourceBusy=false;updateAuditControls();updateDiagnosticControls();}
});
const chooseFolder=document.getElementById('choose-source-folder');
chooseFolder.addEventListener('click',async()=>{
  const input=document.getElementById('source-root'),status=document.getElementById('source-status');
  if(auditLocked||sourceBusy)return;sourceBusy=true;updateAuditControls();updateDiagnosticControls();status.textContent=t('Select a folder in your desktop dialog…');
  try{
    await api('folder-picker-start',null,{initial:input.value,lang:document.documentElement.lang});
    while(true){
      const result=await api('folder-picker-status',null);
      if(!result.running){
        if(result.path){input.value=result.path;status.textContent=t('Folder selected. Click Link directory to confirm.');}
        else status.textContent=t('Folder selection cancelled.');
        break;
      }
      await new Promise(resolve=>setTimeout(resolve,350));
    }
  }catch(e){status.textContent=e.message;}
  finally{sourceBusy=false;updateAuditControls();updateDiagnosticControls();}
});
function maybeReview(item){
  if(!item||(!['MODIFIED','DELETED'].includes(item.dataset.status)&&!linkedRoot))return;
  const b=item.querySelector('button.review');
  if(b&&!b.disabled&&!b.nextElementSibling.hasChildNodes())review(b);
}
window.addEventListener('hashchange',()=>maybeReview(document.getElementById(location.hash.slice(1))));
document.querySelectorAll('details.resource > summary').forEach(s=>s.addEventListener('click',()=>{if(!s.parentElement.open)maybeReview(s.parentElement);}));
const tabLinks=[...document.querySelectorAll('nav [data-tab]')];
function selectTab(tab){
  for(const link of tabLinks){if(link.dataset.tab===tab)link.setAttribute('aria-current','page');else link.removeAttribute('aria-current');}
  document.getElementById('home-menu').hidden=tab!=='home';
  document.getElementById('audit-menu').hidden=['home','settings'].includes(tab);
  document.getElementById('settings-menu').hidden=tab!=='settings';
  const diagnostic=['verify','investigate'].includes(tab);
  document.getElementById('diagnostic-resources').hidden=!diagnostic;
  document.getElementById('run-audit').hidden=diagnostic;
  document.getElementById('scope-heading').textContent=t(diagnostic?'Stack selection':'Audit configuration');
  document.getElementById('verify-menu').hidden=tab!=='verify';
  document.getElementById('investigate-menu').hidden=tab!=='investigate';
  document.getElementById('audit-results').hidden=!['audit','repair'].includes(tab);
  document.getElementById('batch-menu').hidden=!['audit','repair'].includes(tab);
  document.getElementById('source-menu').hidden=!['audit','repair','verify','investigate'].includes(tab);
  document.querySelectorAll('[data-tool-help]').forEach(panel=>panel.hidden=panel.dataset.toolHelp!==tab);
  document.getElementById('page-title').textContent=t({home:'Home',audit:'Audit stacks',repair:'Plan & Repair',verify:'Verify resource',investigate:'Investigate deletion',settings:'Settings'}[tab]);
}
function tabFromHash(){
  const hash=location.hash;
  if(hash==='#settings-menu')return 'settings';
  if(hash==='#verify-menu')return 'verify';
  if(hash==='#investigate-menu')return 'investigate';
  if(hash==='#batch-menu'||hash==='#overview'||hash.startsWith('#resource-')||hash.startsWith('#stack-')||hash.startsWith('#group-')||hash.startsWith('#index-')||hash==='#resource-inventory')return 'repair';
  return hash==='#audit-menu'||document.body.dataset.running==='true'?'audit':'home';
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
window.addEventListener('hashchange',()=>{findingHash();selectTab(tabFromHash());});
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
const auditSelect=document.getElementById('audit-stack'), auditSearch=document.getElementById('audit-stack-search');
const auditResults=document.getElementById('audit-stack-results'), auditResultsCount=document.getElementById('audit-results-count');
const auditAll=document.getElementById('audit-all-stacks'), auditClear=document.getElementById('clear-audit-stacks');
const auditManual=document.getElementById('audit-stack-manual'), auditManualRow=document.getElementById('audit-manual-row');
const auditRefresh=document.getElementById('refresh-audit-stacks'), auditStackStatus=document.getElementById('audit-stack-status');
const scopeKey='cfn-scope:'+document.getElementById('aws-profile').value+':'+document.body.dataset.region;
let stored={};try{stored=JSON.parse(sessionStorage.getItem(scopeKey)||'{}');}catch{}
let selected=new Set(stored.selected||[]), allSelected=Boolean(stored.all), availableStacks=[], stacksLoaded=false, stacksLoading=false, accountConnected=false, auditLocked=document.body.dataset.running==='true';
auditSearch.value=stored.query||'';
const normalize=v=>v.toLowerCase().replace(/[^a-z0-9]/g,'');
function persist(){try{sessionStorage.setItem(scopeKey,JSON.stringify({selected:[...selected],all:allSelected,query:auditSearch.value}));}catch{}}
function showAccountContext(data){
  const context=document.getElementById('active-account'),sourceContext=document.getElementById('source-context');
  context.textContent=data.account?t('AWS account')+': '+data.account+' · '+t(data.environment):t('AWS account not connected');
  sourceContext.textContent=data.account?t('Environment inherited from the active AWS profile')+': '+t(data.environment):t('Select a working AWS profile in the top bar.');
}
function auditTarget(){return allSelected?'all':selected.size?[...selected]:null;}
function updateAuditControls(){
  auditManualRow.hidden=true;
  auditSearch.disabled=auditLocked||stacksLoading;auditRefresh.disabled=auditLocked||stacksLoading;
  auditButton.disabled=auditLocked||sourceBusy||!accountConnected||!auditTarget()||stacksLoading;
  auditSelect.querySelectorAll('input').forEach(i=>i.disabled=auditLocked||stacksLoading);
  auditAll.disabled=auditLocked||stacksLoading||!stacksLoaded||!availableStacks.length;
  auditClear.disabled=auditLocked||stacksLoading||(!allSelected&&!selected.size);
  updateSourceControls();
}
function paintAuditStacks(){
  const q=normalize(auditSearch.value);
  const rows=availableStacks.filter(row=>normalize(row.name).includes(q)||normalize(row.stack).includes(q));
  const scroll=auditSelect.closest('.audit-list-scroll'),top=scroll.scrollTop,focused=document.activeElement?.dataset.stackId;
  auditSelect.replaceChildren();
  const count=allSelected?availableStacks.length:selected.size;
  auditAll.checked=allSelected; auditAll.indeterminate=!allSelected&&selected.size>0;
  auditResultsCount.textContent=stacksLoaded?t('{shown} of {total} stacks in this profile and region',{shown:rows.length,total:availableStacks.length}):t('Loading AWS stacks…');
  if(!rows.length){
    const tr=el('tr'),td=el('td',stacksLoading?t('Loading AWS stacks…'):t('No matching stacks.'),'audit-empty');
    td.colSpan=3;tr.append(td);auditSelect.append(tr);
  }
  for(const stack of rows){
    const checked=allSelected||selected.has(stack.stack);
    const tr=el('tr');tr.classList.toggle('is-selected',checked);
    const cell=el('td',undefined,'audit-check-cell'),i=el('input');
    i.type='checkbox';i.checked=checked;i.dataset.stackId=stack.stack;i.setAttribute('aria-label',stack.name);cell.append(i);
    const name=el('td',undefined,'audit-name-cell');
    name.append(el('span',stack.name,'audit-stack-name'));
    if(stack.nested)name.append(el('span',t('Nested stack'),'audit-nested'));
    const status=el('td',undefined,'audit-state-cell');
    const tone=/FAILED|ROLLBACK|DELETE_IN_PROGRESS/.test(stack.status)?'bad':/IN_PROGRESS/.test(stack.status)?'warn':/COMPLETE$/.test(stack.status)?'ok':'';
    status.append(el('span',stack.status,'badge '+tone));
    tr.append(cell,name,status);auditSelect.append(tr);
    i.addEventListener('change',()=>{
      if(allSelected){selected=new Set(availableStacks.map(s=>s.stack));allSelected=false;}
      if(i.checked)selected.add(stack.stack);else selected.delete(stack.stack);
      persist();paintAuditStacks();scheduleSources();
    });
    tr.addEventListener('click',event=>{if(event.target!==i&&!i.disabled)i.click();});
  }
  auditStackStatus.textContent=stacksLoaded?(allSelected?t('All stacks')+' ('+count+')':count+' '+t('Selected stacks')):t('Loading AWS stacks…');
  updateAuditControls();
  scroll.scrollTop=top;
  document.dispatchEvent(new Event("stack-scope-change"));
  if(focused){const next=[...auditSelect.querySelectorAll('input')].find(i=>i.dataset.stackId===focused);if(next&&!next.disabled)next.focus({preventScroll:true});}
}
auditAll.addEventListener('change',()=>{allSelected=auditAll.checked;selected.clear();persist();paintAuditStacks();scheduleSources();});
auditClear.addEventListener('click',()=>{selected.clear();allSelected=false;persist();paintAuditStacks();scheduleSources();});
async function loadAuditStacks(){
  if(auditLocked||stacksLoading)return;
  stacksLoading=true;paintAuditStacks();
  try{
    const data=await api('list-audit-stacks',null);accountConnected=Boolean(data.account);showAccountContext(data);
    availableStacks=data.stacks;stacksLoaded=!data.stack_list_error;
    if(stacksLoaded){const valid=new Set(availableStacks.map(r=>r.stack));selected=new Set([...selected].filter(s=>valid.has(s)));persist();}
    paintAuditStacks();
    if(data.stack_list_error)auditStackStatus.textContent=data.stack_list_error;
    document.getElementById('home-stacks').textContent=availableStacks.length;
    const homeRows=document.getElementById('home-stack-list');homeRows.replaceChildren();
    for(const row of availableStacks){
      const d=el('details');d.append(el('summary',row.name+' · '+row.status));
      d.addEventListener('toggle',async()=>{if(d.open&&!d.querySelector('pre')){try{const info=await api('stack-tags',null,{stack:row.stack});d.append(el('pre',fmt(info.tags)));}catch(e){d.append(el('pre',e.message));}}});
      homeRows.append(d);
    }
    if(linkedRoot){
      try{const home=await api('source-home',null);document.getElementById('home-templates').textContent=home.count??'—';}catch{}
    }
    scheduleSources();
  }catch(e){accountConnected=false;showAccountContext({});auditStackStatus.textContent=e.message;}
  finally{stacksLoading=false;updateAuditControls();document.dispatchEvent(new Event("stack-scope-change"));}
}
function chooseAuditStack(stack){selected=new Set([stack]);allSelected=false;persist();paintAuditStacks();scheduleSources();}
auditRefresh.addEventListener('click',loadAuditStacks);
auditSearch.addEventListener('input',()=>{auditResults.open=true;persist();paintAuditStacks();auditSelect.closest('.audit-list-scroll').scrollTop=0;});
updateAuditControls();
if(!auditLocked)loadAuditStacks();
const originalProfile=profileSelect.value;
profileSelect.addEventListener('change',async()=>{
  const chosen=profileSelect.value;
  if(!window.confirm(t('Switch AWS profile? The current audit view and pending plans will be cleared.'))){
    profileSelect.value=originalProfile;return;
  }
  profileSelect.disabled=true;auditLocked=true;updateAuditControls();
  try{
    await api('profile',null,{profile:chosen||null});
    location.replace(location.pathname+location.search);
  }catch(e){profileStatus.textContent=e.message;profileSelect.value=originalProfile;profileSelect.disabled=false;auditLocked=false;updateAuditControls();}
});
cancelButton.addEventListener('click',async()=>{
  cancelButton.disabled=true;
  try{await api('cancel',null);auditStatus.textContent=t('Cancelling audit…');}
  catch(e){auditStatus.textContent=e.message;cancelButton.disabled=false;}
});
const delay=ms=>new Promise(resolve=>setTimeout(resolve,ms));
async function watchAudit(){
  auditLocked=true;updateAuditControls();profileSelect.disabled=true;cancelButton.hidden=false;
  try{
    while(true){
      const s=await api('status',null);
      auditStatus.textContent=s.phase&&s.running?s.message.replace(s.phase,t(s.phase)):t(s.message);
      auditBar.hidden=false;if(s.total){auditBar.max=s.total;auditBar.value=s.completed;}else{auditBar.removeAttribute('value');}
      cancelButton.disabled=Boolean(s.cancelling||s.finalizing);
      if(!s.running){
        cancelButton.hidden=true;
        if(s.cancelled){auditStatus.textContent=s.phase&&s.running?s.message.replace(s.phase,t(s.phase)):t(s.message);profileSelect.disabled=false;auditLocked=false;updateAuditControls();if(!accountConnected)loadAuditStacks();return;}
        if(s.error)throw Error(s.error);
        location.reload();return;
      }
      await delay(1000);
    }
  }catch(e){auditStatus.textContent=e.message;auditLocked=false;updateAuditControls();profileSelect.disabled=false;cancelButton.hidden=true;}
}
auditButton.addEventListener('click',async()=>{
  const stack=auditTarget();if(!stack||auditLocked)return;
  auditLocked=true;updateAuditControls();profileSelect.disabled=true;
  try{
    location.hash='audit-menu';
    await api('audit',null,{stack});
    await watchAudit();
  }catch(e){auditStatus.textContent=e.message;auditLocked=false;updateAuditControls();profileSelect.disabled=false;}
});
if(document.body.dataset.running==='true'&&!document.body.dataset.diagnostic)watchAudit();
async function pending(){
  const panel=document.getElementById('pending-list'),data=await api('reconcile-pending',null);
  const approved=data.pending.filter(row=>row.approved);
  panel.replaceChildren(el('p',approved.length+' / '+data.pending.length+' '+t('Approved decisions')));
  document.getElementById('save-batch').disabled=!data.pending.length;
  document.getElementById('deploy-batch').disabled=!data.pending.length;
  if(data.pending.length)panel.append(el('p',t(approved.length?'Approve individual decisions or a whole stack. Unapproved stacks will not be deployed.':'Select an approval checkbox below before saving or deploying.'),'muted'));
  const groups=new Map();
  for(const row of data.pending){
    if(!groups.has(row.stack))groups.set(row.stack,[]);
    groups.get(row.stack).push(row);
  }
  function approvalCheckbox(label,checked,mixed,extra){
    const input=el('input');input.type='checkbox';input.checked=checked;input.indeterminate=mixed;
    const wrapper=el('label',label,'stack-choice');wrapper.prepend(input);
    input.addEventListener('change',async()=>{
      for(const box of panel.querySelectorAll('input'))box.disabled=true;
      document.getElementById('save-batch').disabled=true;
      document.getElementById('deploy-batch').disabled=true;
      try{
        await api('reconcile-approve',null,{...extra,approved:input.checked});
        document.getElementById('batch-feedback').replaceChildren();
      }catch(e){document.getElementById('batch-feedback').textContent=e.message;}
      await pending();
    });
    return wrapper;
  }
  for(const [stack,rows] of groups){
    const group=el('div',undefined,'scoped-template'),count=rows.filter(row=>row.approved).length;
    group.append(approvalCheckbox((stack.split('/')[1]||stack)+' · '+count+'/'+rows.length,count===rows.length,count>0&&count<rows.length,{stack}));
    for(const row of rows){
      const d=el('details');d.append(el('summary',row.logical+' / '+row.property),el('pre',fmt(row.value)));
      const line=el('div',undefined,'pending-decision');
      line.append(approvalCheckbox(t(row.approved?'Approved':'Not approved'),row.approved,false,{stack,logical:row.logical,property:row.property}),d);
      group.append(line);
    }
    panel.append(group);
  }
  return data;
}
const batchPanel=document.getElementById('batch-feedback');
async function requireApprovals(){
  const data=await pending();
  if(!data.stacks.length){
    batchPanel.replaceChildren(el('p',t('Approve at least one pending change first'),'error'));
    return null;
  }
  return data;
}
async function pickSaveFolder(input,button){
  button.disabled=true;
  try{
    await api('folder-picker-start',null,{initial:input.value,lang:document.documentElement.lang});
    while(true){
      const result=await api('folder-picker-status',null);
      if(!result.running){if(result.path)input.value=result.path;break;}
      await delay(350);
    }
  }catch(e){batchPanel.append(el('p',e.message,'error'));}
  finally{button.disabled=false;}
}
document.getElementById('save-batch').addEventListener('click',async()=>{
  try{
    const data=await requireApprovals();if(!data)return;
    const paths={};batchPanel.replaceChildren(el('h3',t('Choose template destinations')),el('p',t('The candidate uses the deployed template plus staged decisions. Unselected local edits are not included.')));
    for(const row of data.stacks){
      const card=el('div',undefined,'save-destination');card.append(el('h4',row.stack.split('/')[1]||row.stack));
      const directory=el('input');directory.placeholder=t('Destination folder');
      const filename=el('input');filename.placeholder=t('YAML filename');
      const mapped=row.path?row.path.split('/'):[],oldName=mapped.pop();
      directory.value=linkedRoot?[linkedRoot,...mapped].join('/'):data.default_directory;
      filename.value=oldName?oldName.replace(/\\.(yaml|yml|json)$/i,'.reconciled.yaml'):(row.stack.split('/')[1]||row.stack)+'.reconciled.yaml';
      const dirLabel=el('label',t('Destination folder'),'field');dirLabel.append(directory);
      const fileLabel=el('label',t('YAML filename'),'field');fileLabel.append(filename);
      const browse=actionButton(t('Browse…'),()=>pickSaveFolder(directory,browse));
      const fields=el('div',undefined,'field-row');fields.append(dirLabel,browse,fileLabel);card.append(fields);
      const overwrite=el('input');overwrite.type='checkbox';const label=el('label',t('Replace audited local file (backup created)'),'stack-choice');label.prepend(overwrite);
      if(row.path&&/\\.ya?ml$/i.test(row.path)){
        overwrite.addEventListener('change',()=>{if(overwrite.checked){directory.value=[linkedRoot,...mapped].join('/');filename.value=oldName;}});
        card.append(label);
      }
      paths[row.stack]={directory,filename,overwrite};batchPanel.append(card);
    }
    const save=actionButton(t('Save template files'),async()=>{
      save.disabled=true;
      try{
        const destinations=Object.fromEntries(Object.entries(paths).map(([k,v])=>[k,{directory:v.directory.value,filename:v.filename.value,overwrite:v.overwrite.checked}]));
        const r=await api('reconcile-save',null,{destinations});batchPanel.replaceChildren(el('p',t('Templates saved')),el('pre',fmt(r.saved)));
      }catch(e){batchPanel.append(el('p',e.message,'error'));save.disabled=false;}
    });save.classList.add('btn-primary');batchPanel.append(save);
  }catch(e){batchPanel.textContent=e.message;}
});
document.getElementById('deploy-batch').addEventListener('click',async()=>{
  try{
    if(!await requireApprovals())return;
    batchPanel.replaceChildren(el('p',t('Preparing drift-aware change sets…')));
    const plan=await api('reconcile-deploy',null);
    while(true){
      const data=await api('reconcile-preview',null,{token:plan.token});
      batchPanel.replaceChildren(el('p',t('Deployment target')+': '+(plan.context.profile||t('Default AWS credentials'))+' · '+plan.context.account+' · '+plan.context.region));
      for(const [stack,preview] of Object.entries(data.previews)){
        const d=el('details');d.open=true;d.append(el('summary',stack+' · '+preview.Status),el('pre',fmt(preview)));batchPanel.append(d);
      }
      const previews=Object.values(data.previews);
      if(previews.some(p=>p.Status==='FAILED'))return;
      if(previews.every(p=>p.Status==='CREATE_COMPLETE'&&p.ExecutionStatus==='AVAILABLE')){
        batchPanel.append(el('p',t('Review every change, including unexpected changes, replacements and ignored properties. Deployment is not atomic across stacks.')));
        const input=el('input');input.placeholder='DEPLOY';
        const execute=actionButton(t('Execute change sets'),async()=>{
          execute.disabled=true;
          try{const r=await api('reconcile-execute',null,{token:plan.token,confirmation:input.value});batchPanel.replaceChildren(el('pre',fmt(r.results)));}
          catch(e){batchPanel.append(el('p',e.message,'error'));}
        });execute.disabled=true;input.addEventListener('input',()=>execute.disabled=input.value!=='DEPLOY');batchPanel.append(input,execute);return;
      }
      await delay(2000);
    }
  }catch(e){batchPanel.textContent=e.message;}
});
if(document.body.dataset.running!=='true')pending().catch(()=>{});

const diagnosticPanel=document.getElementById('diagnostic-resources');
const diagnosticSearch=document.getElementById('diagnostic-search'),diagnosticRows=document.getElementById('diagnostic-resource-rows');
const diagnosticLoad=document.getElementById('load-diagnostic-resources'),diagnosticAll=document.getElementById('diagnostic-select-all');
const diagnosticCount=document.getElementById('diagnostic-count'),diagnosticMessage=document.getElementById('diagnostic-message');
const diagnosticStop=document.getElementById('stop-diagnostic-inventory');
const diagSelection={verify:new Set(),investigate:new Set()};
let diagInventory=[],diagScope='',diagLoading=false,diagGeneration=0,diagRunning=false,diagAutoScope=null,diagAutoTimer=null;
const diagnosticMode=()=>tabFromHash()==='investigate'?'investigate':'verify';
const resourceKey=row=>JSON.stringify([row.stack,row.logical]);
const scopeId=()=>JSON.stringify(auditTarget()||[]);
function diagnosticTargets(){
  const target=auditTarget();
  return target==='all'?availableStacks.map(s=>s.stack):(target||[]);
}
function visibleDiagnosticRows(){
  const mode=diagnosticMode(),q=normalize(diagnosticSearch.value);
  return diagInventory.filter(row=>(mode==='verify'||row.type==='AWS::SQS::Queue')&&normalize([row.stack,row.logical,row.type,row.physical].join(' ')).includes(q));
}
function syncDiagnosticScope(){
  const id=scopeId();
  if(id!==diagScope){
    diagScope=id;diagGeneration++;diagAutoScope=null;diagInventory=[];diagSelection.verify.clear();diagSelection.investigate.clear();
    diagnosticMessage.textContent=t('Load resources from the selected stacks.');
  }
  paintDiagnosticRows();
  clearTimeout(diagAutoTimer);
  if(!diagnosticPanel.hidden&&diagnosticTargets().length===1&&!diagnosticLoad.disabled&&diagAutoScope!==id&&!diagInventory.length){
    diagAutoTimer=setTimeout(()=>{if(scopeId()===id&&!diagnosticLoad.disabled&&!diagnosticPanel.hidden){diagAutoScope=id;diagnosticLoad.click();}},300);
  }
}
function paintDiagnosticRows(){
  const mode=diagnosticMode(),selected=diagSelection[mode],rows=visibleDiagnosticRows();
  diagnosticRows.replaceChildren();
  for(const row of rows){
    const key=resourceKey(row),tr=el('tr'),check=el('input');check.type='checkbox';check.checked=selected.has(key);check.disabled=diagLoading||diagRunning;
    check.setAttribute('aria-label',row.logical);tr.classList.toggle('is-selected',check.checked);
    const td=el('td',undefined,'audit-check-cell');td.append(check);
    const name=el('td');name.append(el('strong',row.logical),el('div',row.stack.split('/')[1]||row.stack,'muted'));
    const type=el('td',row.type),status=el('td',row.status);
    tr.append(td,name,type,status);diagnosticRows.append(tr);
    check.addEventListener('change',()=>{if(check.checked)selected.add(key);else selected.delete(key);tr.classList.toggle('is-selected',check.checked);updateDiagnosticControls();});
    tr.addEventListener('click',event=>{if(event.target!==check&&!check.disabled)check.click();});
  }
  if(!rows.length){const tr=el('tr'),td=el('td',t(diagLoading?'Loading resources…':'No matching resources.'),'audit-empty');td.colSpan=4;tr.append(td);diagnosticRows.append(tr);}
  updateDiagnosticControls();
}
function updateDiagnosticControls(){
  const mode=diagnosticMode(),selected=diagSelection[mode],rows=visibleDiagnosticRows(),checked=rows.filter(r=>selected.has(resourceKey(r))).length;
  diagnosticAll.checked=rows.length>0&&checked===rows.length;diagnosticAll.indeterminate=checked>0&&checked<rows.length;
  diagnosticAll.disabled=diagLoading||diagRunning||!rows.length;
  document.getElementById('clear-diagnostic-resources').disabled=diagLoading||diagRunning||!selected.size;
  diagnosticCount.textContent=rows.length+' '+t('Resources')+' · '+selected.size+' '+t('Selected resources');
  diagnosticLoad.disabled=diagLoading||diagRunning||!accountConnected||!diagnosticTargets().length||auditLocked;
  diagnosticStop.hidden=!diagLoading;
  for(const action of ['verify','investigate'])document.getElementById('run-'+action).disabled=diagLoading||diagRunning||sourceBusy||!diagSelection[action].size||auditLocked;
}
diagnosticLoad.addEventListener('click',async()=>{
  const targets=diagnosticTargets(),generation=++diagGeneration;if(!targets.length)return;
  diagAutoScope=scopeId();diagLoading=true;diagInventory=[];diagSelection.verify.clear();diagSelection.investigate.clear();paintDiagnosticRows();
  let errors=[];
  for(let i=0;i<targets.length&&generation===diagGeneration;i++){
    diagnosticMessage.textContent=t('Loading resources…')+' '+(i+1)+' / '+targets.length;
    try{const data=await api('diagnostic-inventory',null,{stack:targets[i]});if(generation===diagGeneration)diagInventory.push(...data.resources);}
    catch(e){errors.push((targets[i].split('/')[1]||targets[i])+': '+e.message);}
    if(generation===diagGeneration)paintDiagnosticRows();
  }
  diagLoading=false;diagnosticStop.disabled=false;
  if(generation===diagGeneration){diagnosticMessage.textContent=errors.length?errors.join('\\n'):t('Resource inventory loaded.');}
  else diagnosticMessage.textContent=t('Inventory loading stopped.');
  paintDiagnosticRows();
});
diagnosticStop.addEventListener('click',()=>{diagGeneration++;diagnosticMessage.textContent=t('Stopping after the current request…');diagnosticStop.disabled=true;});
diagnosticSearch.addEventListener('input',()=>{document.getElementById('diagnostic-resource-results').open=true;paintDiagnosticRows();});
diagnosticAll.addEventListener('change',()=>{const selected=diagSelection[diagnosticMode()];for(const row of visibleDiagnosticRows()){const key=resourceKey(row);if(diagnosticAll.checked)selected.add(key);else selected.delete(key);}paintDiagnosticRows();});
document.getElementById('clear-diagnostic-resources').addEventListener('click',()=>{diagSelection[diagnosticMode()].clear();paintDiagnosticRows();});
document.addEventListener('stack-scope-change',syncDiagnosticScope);
window.addEventListener('hashchange',()=>{syncDiagnosticScope();if(['audit','repair','verify','investigate'].includes(tabFromHash()))scheduleSources();});
const historyMode=document.getElementById('investigate-history');
historyMode.addEventListener('change',()=>{document.getElementById('historical-settings').hidden=historyMode.value!=='logs';});
function diagnosticTable(headers){
  const wrapper=el('div',undefined,'table-wrap'),table=el('table'),thead=el('thead'),tr=el('tr'),body=el('tbody');
  for(const h of headers)tr.append(el('th',t(h)));thead.append(tr);table.append(thead,body);wrapper.append(table);
  return [wrapper,body];
}
function renderDiagnostic(state){
  if(!state.mode)return;
  const mode=state.mode,output=document.getElementById(mode+'-result'),progress=document.getElementById(mode+'-progress'),status=document.getElementById(mode+'-status');
  const results=state.results||[];
  progress.hidden=false;progress.max=state.total||1;progress.value=results.length;
  status.textContent=results.length+' / '+state.total+' · '+(state.running?(state.current||t('Working…')):state.cancelled?t('Cancelled'):t('Completed'));
  document.getElementById('cancel-'+mode).hidden=!state.running;
  output.replaceChildren();
  const [table,body]=diagnosticTable(mode==='verify'?['Stack','Logical ID','Status','Differences']:['Stack','Logical ID','Events found','Coverage']);
  for(const row of results){
    const tr=el('tr'),stack=row.stack.split('/')[1]||row.stack;
    tr.append(el('td',stack),el('td',row.logical));
    if(row.error){const td=el('td',row.error,'error');td.colSpan=2;tr.append(td);body.append(tr);continue;}
    if(mode==='verify'){
      const td=el('td'),tone=row.status==='IN_SYNC'?'ok':row.status==='MODIFIED'?'warn':row.status==='DELETED'?'bad':'';
      td.append(el('span',row.status,'badge '+tone));tr.append(td);
      const details=el('details');details.append(el('summary',String(row.comparison?.length||row.differences.length)+' '+t('Differences')));
      if(row.local_source)sourceStatus(details,row.local_source);
      if(row.comparison_error)details.append(el('p',row.comparison_error,'muted'));
      if(row.comparison?.length){
        for(const d of row.comparison){
          details.append(el('h4',d.property));
          const grid=el('div',undefined,'threeway-grid');
          for(const [label,cell] of [['Local template',d.local],['Deployed template',d.deployed],['AWS actual',d.actual]]){
            const col=el('div',undefined,'threeway-col');col.append(el('h4',t(label)),el('pre',!cell.known?t('not reported'):cell.present?fmt(cell.value):t('Absent')));grid.append(col);
          }
          if(d.expected.known)details.append(el('p',t('Resolved stack expectations')),el('pre',fmt(d.expected.value)));
          details.append(grid);
        }
      }else for(const d of row.differences)diff(details,d.kind+' · '+d.path,d.expected,d.actual);
      const cell=el('td');cell.append(details);tr.append(cell);
    }else{
      const events=row.events||[],td=el('td'),details=el('details');
      details.append(el('summary',String(events.length)+' '+t('Events found')));
      if(!events.length)details.append(el('p',t('No matching events in the available history.'),'muted'));
      else{
        const [eventTable,eventBody]=diagnosticTable(['Time (UTC)','Principal','Source IP','Result']);
        for(const e of events){
          const er=el('tr');er.append(el('td',e.eventTime||'—'),el('td',e.principal||e['userIdentity.arn']||'—'),el('td',e.sourceIPAddress||'—'));
          const cell=el('td'),event=el('details');event.append(el('summary',e.errorCode||t('No error reported')),el('pre',fmt(e)));cell.append(event);er.append(cell);eventBody.append(er);
        }
        details.append(eventTable);
      }
      td.append(details);tr.append(td,el('td',row.coverage||'—'));
    }
    body.append(tr);
  }
  if(results.length)output.append(table);
}
async function watchDiagnostic(){
  diagRunning=true;auditLocked=true;profileSelect.disabled=true;cancelButton.hidden=false;cancelButton.disabled=false;cancelButton.textContent=t("Cancel operation");updateAuditControls();paintDiagnosticRows();
  try{
    while(true){
      const state=await api('diagnostic-status',null);renderDiagnostic(state);
      if(!state.running)break;
      await delay(600);
    }
  }catch(e){document.getElementById(diagnosticMode()+'-status').textContent=e.message;}
  finally{diagRunning=false;auditLocked=false;profileSelect.disabled=false;cancelButton.hidden=true;cancelButton.textContent=t("Cancel audit");updateAuditControls();paintDiagnosticRows();if(!accountConnected)loadAuditStacks();}
}
for(const mode of ['verify','investigate']){
  const button=document.getElementById('run-'+mode);
  button.addEventListener('click',async()=>{
    const targets=diagInventory.filter(r=>diagSelection[mode].has(resourceKey(r))).map(r=>({stack:r.stack,logical:r.logical}));
    if(!targets.length)return;
    const status=document.getElementById(mode+'-status');button.disabled=true;
    try{
      const extra={mode,targets};
      if(mode==='investigate'&&historyMode.value==='logs'){
        extra.log_group=document.getElementById('log-group').value.trim();
        extra.since=document.getElementById('since').value;extra.accept_cost=document.getElementById('accept-cost').checked;
        if(!extra.log_group||!extra.since||!extra.accept_cost)throw Error(t('Enter a log group, date and confirm possible charges.'));
      }
      await api('diagnostic-start',null,extra);await watchDiagnostic();
    }catch(e){status.textContent=e.message;updateDiagnosticControls();}
  });
  document.getElementById('cancel-'+mode).addEventListener('click',async()=>{try{await api('cancel',null);document.getElementById(mode+'-status').textContent=t('Cancelling…');}catch(e){document.getElementById(mode+'-status').textContent=e.message;}});
}
syncDiagnosticScope();
if(document.body.dataset.diagnostic){location.hash=document.body.dataset.diagnostic+'-menu';watchDiagnostic();}
else if(document.body.dataset.running!=='true')api('diagnostic-status',null).then(renderDiagnostic).catch(()=>{});

"""


class ReviewSession:
    def __init__(self, aws, report, meta, directory, cli, templates_dir=None, template_env="auto", account_env=None, settings_path=None):
        self.aws, self.report, self.meta, self.directory, self.cli = aws, report, meta, directory, cli
        self.token = secrets.token_urlsafe(32)
        self.nonce = secrets.token_urlsafe(24)
        self.plans = {}
        self.evidence, self.snapshots, self.staged, self.change_sets = {}, {}, {}, {}
        self.approved = set()
        self.deploy_token = None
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
        self.diagnostic = {}
        self.diagnostic_resources = {}
        self.source_root = source.root_path(templates_dir) if templates_dir else None
        self.settings_path = settings_path
        self.default_env = template_env
        self.initial_profile = aws.profile
        self.account_env = dict(account_env or {})
        self.bindings = {}
        self.folder_picker = None

    def close_folder_picker(self):
        if self.folder_picker is not None:
            try:
                self.folder_picker.close()
            finally:
                self.folder_picker = None

    def available_stacks(self):
        summaries = self.aws.call("cloudformation", "list-stacks").get("StackSummaries", [])
        rows = [{"name": stack["StackName"], "stack": stack["StackId"], "status": stack["StackStatus"],
                 "nested": bool(stack.get("ParentId"))}
                for stack in summaries if stack["StackStatus"] != "DELETE_COMPLETE"]
        return sorted(rows, key=lambda row: (row["name"].casefold(), row["stack"]))

    def source_identity(self, aws=None):
        aws = aws if aws is not None else self.aws
        account = aws.call("sts", "get-caller-identity").get("Account")
        if not isinstance(account, str) or not re.fullmatch(r"\d{12}", account):
            raise ReviewError("AWS account could not be identified")
        env = self.account_env.get(account, self.default_env if aws.profile == self.initial_profile else "auto")
        if env == "auto":
            env = source.infer_environment(aws.profile)
        return account, env

    def refresh_snapshot_sources(self, root, bindings=None, only=None):
        """Reassociate local files without changing the captured AWS audit baseline."""
        bindings = bindings or {}
        snapshots = dict(self.snapshots)
        targets = [stack for stack in snapshots if only is None or stack==only]
        if not targets:
            return snapshots
        if not root:
            for stack in targets:
                snapshots[stack] = (snapshots[stack][0],None,None)
            return snapshots
        account,env = self.source_identity()
        listing = source.catalog(root,env,self.cli.TemplateLoader)
        for stack in targets:
            deployed = snapshots[stack][0]
            try:
                if stack.startswith("arn:") and stack.split(":")[4] != account:
                    raise ReviewError("Stack belongs to a different account")
                linked = source.match_catalog(root,stack,env,self.cli.TemplateLoader,listing,bindings.get((account,stack)))
                if linked["status"]=="ambiguous":
                    linked = source.resolve_ambiguous(root,stack,env,self.cli.TemplateLoader,linked,deployed)
                snapshots[stack] = (deployed,linked.get("template"),linked.get("path") if linked["status"]=="matched" else None)
            except (ReviewError,OSError,self.cli.Failure,ValueError,TypeError):
                snapshots[stack] = (deployed,None,None)
        return snapshots

    def source_for(self, stack):
        if not self.source_root:
            return {"status": "not_configured", "candidates": []}
        account, env = self.source_identity()
        if stack.startswith("arn:") and stack.split(":")[4] != account:
            raise ReviewError("Stack ARN does not match the current AWS account")
        result = source.discover(self.source_root, stack, env, self.cli.TemplateLoader,
                                 self.bindings.get((account, stack)))
        if result["status"] == "ambiguous":
            deployed = load_original(self.aws, stack, self.cli.TemplateLoader)
            result = source.resolve_ambiguous(self.source_root, stack, env, self.cli.TemplateLoader, result, deployed)
        return {**result, "account": account, "environment": env}

    def source_context(self, stack):
        try:
            result = self.source_for(stack)
        except (ReviewError, OSError, self.cli.Failure) as exc:
            return {"status": "error", "error": str(exc), "candidates": []}
        return result

    def require_source(self, stack):
        result = self.source_for(stack)
        if result["status"] != "matched":
            raise ReviewError("Link an unambiguous local template before preparing this action")
        return result

    def stack_entry(self, key):
        if not isinstance(key, str) or not re.fullmatch(r"\d{1,6}", key):
            raise ReviewError("Invalid stack index")
        try:
            return self.report[int(key)]
        except IndexError:
            raise ReviewError("Stack not in this audit")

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
            self.close_folder_picker()
            self.aws = self.cli.AWS(profile, self.aws.region)
            self.plans.clear()
            self.diagnostic.clear(); self.diagnostic_resources.clear()
            self.bindings.clear()
            self.evidence.clear(); self.snapshots.clear(); self.staged.clear(); self.approved.clear(); self.change_sets.clear()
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

    def compare_audit_sources(self, report, audit_aws, progress, all_stacks=False, snapshots=None):
        """Automatically resolve local templates and reconcile every audited stack."""
        if not self.source_root:
            if snapshots is not None:
                for entry in report:
                    try:
                        snapshots[entry["stack"]] = (load_original(audit_aws,entry["stack"],self.cli.TemplateLoader),None,None)
                    except self.cli.AuditCancelled:
                        raise
                    except Exception:
                        pass
            return None
        progress.stage("Indexing local templates")
        audit_aws.check_cancelled()
        try:
            account, env = self.source_identity(audit_aws)
            listing = source.catalog(self.source_root, env, self.cli.TemplateLoader,
                                     check_cancelled=audit_aws.check_cancelled)
        except (ReviewError, OSError, self.cli.Failure, ValueError, TypeError) as exc:
            for entry in report:
                entry["local_source"] = {"status": "error"}
            return {"status": "error", "error": "Local template inventory unavailable"}
        linked_paths = set()
        candidate_paths = set()
        for entry in report:
            stack = entry["stack"]
            audit_aws.check_cancelled()
            progress.stage("Comparing local templates", stack)
            try:
                if stack.startswith("arn:") and stack.split(":")[4] != account:
                    raise ReviewError("Stack ARN does not match the current AWS account")
                linked = source.match_catalog(self.source_root, stack, env, self.cli.TemplateLoader,
                                              listing, self.bindings.get((account, stack)))
                deployed = None
                if linked["status"] == "ambiguous":
                    deployed = load_original(audit_aws, stack, self.cli.TemplateLoader)
                    linked = source.resolve_ambiguous(self.source_root, stack, env, self.cli.TemplateLoader, linked, deployed)
                local = linked.pop("template", None)
                candidate_paths.update(linked.get("candidates", []))
                if local is not None:
                    linked_paths.add(linked["path"])
                    if deployed is None:
                        deployed = load_original(audit_aws, stack, self.cli.TemplateLoader)
                    linked.update(source.reconciliation_snapshot(deployed, local, entry.get("resources", [])))
                if snapshots is not None:
                    if deployed is None:
                        deployed = load_original(audit_aws,stack,self.cli.TemplateLoader)
                    snapshots[stack] = (deployed,local,linked.get("path"))
                entry["local_source"] = {**linked, "account": account, "environment": env}
            except self.cli.AuditCancelled:
                raise
            except Exception:
                entry["local_source"] = {"status": "error", "account": account, "environment": env}
        result = {"status": listing["status"], "account": account, "environment": env,
                  "template_count": len(listing["templates"]), "unreadable": listing.get("unreadable",0)}
        if all_stacks and listing["status"] == "listed":
            result["unmatched_templates"] = [row["path"] for row in listing["templates"]
                                              if row["path"] not in candidate_paths]
            result["unresolved_templates"] = sorted(candidate_paths - linked_paths)
        return result

    def scope(self, value):
        if value == "all":
            return "all"
        if isinstance(value, list):
            if not value or len(value) > 1000 or "all" in value:
                raise ReviewError("Select one or more stacks")
            return list(dict.fromkeys(self.validate_stack(v) for v in value))
        return self.validate_stack(value)

    def scoped_sources(self, value):
        targets = self.scope(value)
        if targets == "all":
            targets = [r["stack"] for r in self.available_stacks()]
        elif isinstance(targets, str):
            targets = [targets]
        if not self.source_root:
            return {"rows": [], "status": "not_configured"}
        account, env = self.source_identity()
        listing = source.catalog(self.source_root, env, self.cli.TemplateLoader)
        rows = []
        for stack in targets:
            try:
                if stack.startswith("arn:") and stack.split(":")[4] != account:
                    raise ReviewError("Stack belongs to a different account")
                linked = source.match_catalog(self.source_root, stack, env, self.cli.TemplateLoader, listing,
                                             self.bindings.get((account,stack)))
                if linked["status"] == "ambiguous":
                    linked = source.resolve_ambiguous(self.source_root, stack, env, self.cli.TemplateLoader,
                                                     linked, load_original(self.aws,stack,self.cli.TemplateLoader))
                linked.pop("template",None)
                rows.append({"stack":stack,"name":source.stack_name(stack),**linked})
            except (ReviewError, OSError, self.cli.Failure) as exc:
                rows.append({"stack":stack,"name":source.stack_name(stack),"status":"error","error":str(exc)})
        matched = {p for r in rows for p in r.get("candidates",[])}
        return {"rows":rows,"status":listing["status"],"count":len(listing["templates"]),
                "unmatched":[r["path"] for r in listing["templates"] if r["path"] not in matched] if value=="all" else []}

    def snapshot_for(self, stack):
        if stack not in self.snapshots:
            raise ReviewError("Template snapshot unavailable. Run a new audit after linking the template directory.")
        return self.snapshots[stack]

    def reconciliation(self, key):
        stack, logical = self.resource(key)
        if (stack,logical) not in self.evidence:
            raise ReviewError("No live audit evidence available. Run a new audit.")
        deployed, local, path = self.snapshot_for(stack)
        if logical not in deployed.get("Resources",{}):
            raise ReviewError("Resource is not declared in the original template")
        return stack, logical, reconcile.rows(self.evidence[(stack,logical)],deployed,local,logical)

    def pending(self):
        return [{"stack":stack,"logical":logical,"property":prop,"value":value,"approved":(stack,logical,prop) in self.approved}
                for (stack,logical,prop),value in self.staged.items()]

    def candidates(self, approved_only=False):
        decisions = {k:v for k,v in self.staged.items() if not approved_only or k in self.approved}
        return {stack:reconcile.candidate(self.snapshot_for(stack)[0],
                  [(logical,prop,v) for (s,logical,prop),v in decisions.items() if s==stack])
                for stack in dict.fromkeys(s for s,_,_ in decisions)}

    @staticmethod
    def validate_deploy_stack(stack, context):
        parts = stack.split(":") if isinstance(stack,str) else []
        if len(parts)!=6 or parts[0]!="arn" or parts[2]!="cloudformation" or parts[3]!=context["region"] or parts[4]!=context["account"] or not parts[5].startswith("stack/"):
            raise ReviewError("Stack account or region does not match the selected AWS profile")

    def approved_candidates(self):
        candidates = self.candidates(approved_only=True)
        if not candidates:
            raise ReviewError("Approve at least one pending change first")
        return candidates

    def reconcile_action(self, action, data):
        if action == "reconcile-review":
            stack, logical, rows = self.reconciliation(data.get("key"))
            for row in rows:
                row["staged"] = self.staged.get((stack,logical,row["property"]))
                row["approved"] = (stack,logical,row["property"]) in self.approved
            return {"rows":rows,"stack":stack,"logical":logical,
                    "status":self.evidence[(stack,logical)]["StackResourceDriftStatus"]}
        if action == "reconcile-stage":
            stack,logical,rows = self.reconciliation(data.get("key"))
            prop = data.get("property")
            row = next((r for r in rows if r["property"] == prop),None)
            if row is None:
                raise ReviewError("Property not in this audit")
            if data.get("direction") == "remove":
                self.staged.pop((stack,logical,prop),None)
            else:
                self.staged[(stack,logical,prop)] = reconcile.pick(row,data.get("direction"),data.get("manual"))
            # Editing a decision requires a new individual approval.
            self.approved.discard((stack,logical,prop))
            if data.get("approve") is True and data.get("direction") != "remove":
                self.approved.add((stack,logical,prop))
            self.change_sets.clear()
            return {"pending":self.pending()}
        if action == "reconcile-approve":
            stack = data.get("stack")
            approved = data.get("approved")
            if not isinstance(stack,str) or type(approved) is not bool:
                raise ReviewError("Invalid approval")
            logical, prop = data.get("logical"),data.get("property")
            if logical is None and prop is None:
                keys = {k for k in self.staged if k[0]==stack}
            elif isinstance(logical,str) and isinstance(prop,str):
                keys = {(stack,logical,prop)} & self.staged.keys()
            else:
                raise ReviewError("Invalid approval")
            if not keys:
                raise ReviewError("Decision not staged")
            if approved:
                self.approved.update(keys)
            else:
                self.approved.difference_update(keys)
            self.change_sets.clear()
            return {"pending":self.pending()}
        if action == "reconcile-pending":
            return {"pending":self.pending(),"default_directory":str(Path(self.directory).expanduser().resolve()) if Path(self.directory).is_dir() else str(Path.home()),"stacks":[{"stack":s,"path":self.snapshot_for(s)[2]} for s in self.candidates(approved_only=True)]}
        if action == "reconcile-save":
            candidates = self.approved_candidates()
            paths = data.get("paths",{})
            destinations = data.get("destinations")
            if destinations is not None and not isinstance(destinations,dict):
                raise ReviewError("Invalid save destinations")
            proposed = []
            env = None
            for stack,template in candidates.items():
                overwrite = data.get("overwrite") is True
                if destinations is not None:
                    target = destinations.get(stack)
                    if not isinstance(target,dict):
                        raise ReviewError("Choose a YAML destination for each approved stack")
                    directory = target.get("directory")
                    filename = target.get("filename")
                    if not isinstance(directory,str) or not isinstance(filename,str) or not directory.strip() or Path(filename).name!=filename or Path(filename).suffix.lower() not in reconcile.YAML_EXTENSIONS:
                        raise ReviewError("Choose a destination folder and YAML filename")
                    root = Path(directory).expanduser()
                    if not root.is_absolute() or ".." in root.parts:
                        raise ReviewError("Choose an absolute destination folder")
                    path = root / filename
                    overwrite = target.get("overwrite") is True
                else:
                    relative = paths.get(stack)
                    if not self.source_root or not isinstance(relative,str) or Path(relative).is_absolute() or ".." in Path(relative).parts:
                        raise ReviewError("Choose a relative YAML path inside the linked directory")
                    path = self.source_root / relative
                if path.suffix.lower() not in reconcile.YAML_EXTENSIONS or path.is_symlink():
                    raise ReviewError("Choose a YAML path (.yaml or .yml), not a symlink")
                root = self.source_root
                if root is not None and path.is_relative_to(root) and not path.resolve().is_relative_to(root):
                    raise ReviewError("Symlinks are not allowed")
                within = root is not None and path.resolve().is_relative_to(root)
                if within:
                    if not path.is_relative_to(root):
                        raise ReviewError("Choose the canonical linked directory path")
                    # Reject paths crossing symlinks within the linked directory.
                    relative = path.relative_to(root).as_posix()
                    if any(root.joinpath(*Path(relative).parts[:i]).is_symlink() for i in range(1,len(Path(relative).parts)+1)):
                        raise ReviewError("Symlinks are not allowed")
                    if env is None:
                        _,env = self.source_identity()
                    if source.env_score(Path(relative),env) is None:
                        raise ReviewError("Selected template belongs to a different environment")
                    _,baseline,audited_path = self.snapshot_for(stack)
                    if path.exists():
                        if not overwrite or relative!=audited_path or baseline is None:
                            raise ReviewError("Destination exists; explicitly confirm replacing the audited local file or choose a new path")
                        if canonical(source.load_file(root,relative,self.cli.TemplateLoader)) != canonical(baseline):
                            raise ReviewError("Local template changed since audit; run a new audit")
                    proposed.append((path,root,relative,template,baseline if path.exists() else None))
                else:
                    if destinations is None:
                        raise ReviewError("Destination must stay inside the linked directory")
                    if not path.parent.is_dir() or path.exists():
                        raise ReviewError("Choose an existing folder and a new YAML filename")
                    proposed.append((path,None,None,template,None))
            if len({p.resolve() for p,_,_,_,_ in proposed})!=len(proposed):
                raise ReviewError("Choose distinct paths")
            saved = []
            for path,root,relative,template,baseline in proposed:
                if root is None:
                    saved.append({"path":reconcile.save_external(path,template)})
                elif baseline is not None:
                    result = reconcile.replace_local(root,relative,template,baseline,self.cli.TemplateLoader)
                    if destinations is not None:
                        result = {k:str(root / v) for k,v in result.items()}
                    saved.append(result)
                else:
                    created = reconcile.create_local(root,relative,template,env,self.cli.TemplateLoader)
                    saved.append({"path":str(root / created) if destinations is not None else created})
            return {"saved":saved}
        if action == "reconcile-deploy":
            if not self.staged:
                raise ReviewError("Stage changes first")
            candidates = self.approved_candidates()
            # REVERT_DRIFT may correct unselected drift: require a decision for each detected root.
            for stack,template in candidates.items():
                entry = next(e for e in self.report if e["stack"]==stack)
                if entry.get("error"):
                    raise ReviewError("Stack audit incomplete")
                for resource in entry["resources"]:
                    if resource["status"] == "DELETED":
                        raise ReviewError("Deleted resources require a dedicated recovery plan")
                    if resource["status"] == "MODIFIED":
                        roots = {property_root(d["path"]) for d in resource["differences"]}
                        if not roots or any((stack,resource["logical_id"],p) not in self.approved for p in roots):
                            raise ReviewError("Resolve and approve all detected drift properties in each targeted stack before deployment")
            account,_ = self.source_identity()
            context = {"profile":self.aws.profile,"region":self.aws.region,"account":account}
            stack_infos = {}
            for stack in candidates:
                if stack.startswith("arn:"):
                    self.validate_deploy_stack(stack,context)
                info = self.cli.stack_info(self.aws,stack)
                stack_id = info.get("StackId")
                if not stack_id:
                    raise ReviewError("Could not verify the target stack identity")
                self.validate_deploy_stack(stack_id,context)
                if stack.startswith("arn:") and stack_id!=stack:
                    raise ReviewError("AWS stack identity changed")
                stack_infos[stack]=info
                if canonical(load_original(self.aws,stack,self.cli.TemplateLoader)) != canonical(self.snapshot_for(stack)[0]):
                    raise ReviewError("Deployed template changed; run a new audit")
                for logical in {l for s,l,_ in self.approved if s==stack}:
                    fresh = self.cli.one_drift(self.aws,stack,logical)
                    old = self.evidence[(stack,logical)]
                    if any(canonical(reconcile.observed(fresh,f)) != canonical(reconcile.observed(old,f))
                           for f in ("ExpectedProperties","ActualProperties")) or fresh["StackResourceDriftStatus"] != old["StackResourceDriftStatus"]:
                        raise ReviewError("AWS resource changed since audit; run a new audit")
            self.change_sets.clear()
            for stack,template in candidates.items():
                info = stack_infos[stack]
                try:
                    self.change_sets[stack] = reconcile.prepare_change_set(self.aws,info["StackId"],template,info)
                except self.cli.Failure as exc:
                    self.change_sets.clear()
                    if "--deployment-mode" in str(exc) and ("Unknown options" in str(exc) or "unrecognized arguments" in str(exc)):
                        raise ReviewError("Update AWS CLI v2 to support drift-aware change sets; no regular deployment was attempted") from exc
                    raise
            self.deploy_token = secrets.token_hex(8)
            self.deploy_context = context
            self.deploy_stack_ids = {s:i["StackId"] for s,i in stack_infos.items()}
            self.preview_fingerprint = None
            return {"previews":self.change_sets,"token":self.deploy_token,"context":context}
        if action in ("reconcile-preview","reconcile-execute"):
            if not self.change_sets or data.get("token") != self.deploy_token:
                raise ReviewError("Prepare a new deployment preview")
            account,_ = self.source_identity()
            current = {"profile":self.aws.profile,"region":self.aws.region,"account":account}
            if current != getattr(self,"deploy_context",None):
                raise ReviewError("AWS deployment context changed; prepare a new change set")
            previews = {s:self.aws.call("cloudformation","describe-change-set","--change-set-name",i,"--include-property-values")
                        for s,i in self.change_sets.items()}
            for stack,preview in previews.items():
                self.validate_deploy_stack(preview.get("StackId"),current)
                if preview.get("StackId") != self.deploy_stack_ids[stack]:
                    raise ReviewError("Change set belongs to a different stack")
            if action == "reconcile-preview":
                self.preview_fingerprint = canonical({s:{k:p.get(k) for k in ("Changes","Status","ExecutionStatus","StackId","ChangeSetId")} for s,p in previews.items()})
                return {"previews":previews}
            if data.get("confirmation") != "DEPLOY":
                raise ReviewError("Explicit deployment confirmation required")
            if any(p.get("Status")!="CREATE_COMPLETE" or p.get("ExecutionStatus")!="AVAILABLE" for p in previews.values()):
                raise ReviewError("All change sets must be available")
            if getattr(self,"preview_fingerprint",None) != canonical({s:{k:p.get(k) for k in ("Changes","Status","ExecutionStatus","StackId","ChangeSetId")} for s,p in previews.items()}):
                raise ReviewError("Change set changed; review the preview again")
            identifiers = dict(self.change_sets)
            self.change_sets.clear()
            results = []
            for stack,identifier in identifiers.items():
                try:
                    self.aws.call("cloudformation","execute-change-set","--change-set-name",identifier)
                    results.append({"stack":stack,"status":"EXECUTION_REQUESTED"})
                except self.cli.Failure as exc:
                    results.append({"stack":stack,"status":"ERROR","error":str(exc)})
                    break
            return {"results":results}
        raise ReviewError("Unknown reconciliation action")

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
                targets = stack if isinstance(stack,list) else [stack]
            progress.discover(targets)
            visited = set()
            report = []
            evidence = {}
            for target in targets:
                audit_aws.check_cancelled()
                report.extend(self.cli.audit(audit_aws, target, visited, progress, evidence))
            snapshots = {}
            local_summary = self.compare_audit_sources(report, audit_aws, progress, stack == "all", snapshots if evidence else None)
            with self.job_lock:
                audit_aws.check_cancelled()
                self.finalizing = True
            progress.stage("Writing report")
            meta = metadata(self.aws.profile, self.aws.region, (", ".join(source.stack_name(v) for v in stack) if isinstance(stack,list) else stack) if stack != "all" else "All non-deleted stacks in selected region")
            if local_summary is not None:
                meta["local_source"] = local_summary
            path = Path(self.directory) / report_path("").name
            saved = write_report(path, report, meta)
            self.report, self.meta, self.last_report = report, meta, str(saved)
            self.evidence = evidence
            self.snapshots = snapshots; self.staged.clear(); self.approved.clear(); self.change_sets.clear()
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
        if direction in ("local", "deployed"):
            linked = self.require_source(stack)
            local = linked["template"]
            drift, deployed, _ = self.fresh(key)
            candidate = copy.deepcopy(local)
            if direction == "deployed":
                if logical not in deployed.get("Resources", {}):
                    raise ReviewError("Resource is not in the original deployed template")
                candidate["Resources"][logical] = copy.deepcopy(deployed["Resources"][logical])
                title = "Keep deployed template"
                changes = source.differences(local, candidate)
            else:
                title = "Keep local template"
                changes = source.differences(deployed, candidate)
            preview = {"source": linked["path"], "account": linked["account"], "changes": changes,
                       "aws_differences": view(drift, deployed.get("Resources", {}).get(logical))["differences"]}
            payload = {"local": local, "deployed": deployed, "candidate": candidate, "drift": {k:v for k,v in drift.items() if k != "Timestamp"},
                       "source": linked["path"], "account": linked["account"]}
            return payload, preview, title, "Saves a new candidate only. Review dependencies and deploy through your normal workflow.", f"SAVE {logical}"
        if direction in ("adopt", "adopt_override"):
            drift, template, _ = self.fresh(key)
            tag_changes = any(property_root(d.get("PropertyPath")) == "Tags" for d in drift.get("PropertyDifferences", []))
            stack_tags = self.cli.stack_info(self.aws, stack).get("Tags", []) if tag_changes else None
            candidate, changes = adopt_candidate(drift, template, logical, stack_tags=stack_tags)
            if direction == "adopt_override" and not self.source_root:
                raise ReviewError("Link a local source first")
            if self.source_root:
                linked = self.require_source(stack)
                local = linked["template"]
                candidate = source.merge_adoption(local, template, candidate, logical, changes, replace_conflicts=direction == "adopt_override")
                payload = {"original": template, "local": local, "candidate": candidate, "changes": changes,
                           "source": linked["path"], "account": linked["account"], "drift": {k:v for k,v in drift.items() if k != "Timestamp"}}
                preview = {"source": linked["path"], "changes": source.differences(local, candidate)}
                return payload, preview, "Adopt AWS reality", "Conflicting local literals will be replaced in the candidate only." if direction == "adopt_override" else "Saves a new candidate only. Review dependencies and deploy through your normal workflow.", f"SAVE {logical}"
            # Fingerprint includes both original and proposed template to detect any change.
            payload = {"original": template, "candidate": candidate, "changes": changes}
            return payload, changes, "Adopt AWS reality", "Saves a NEW YAML template candidate locally. Does not deploy or edit your source repository.", f"SAVE {logical}"
        if direction == "manual":
            drift, template, _ = self.fresh(key)
            context_error = None
            try:
                info = self.cli.stack_info(self.aws, stack)
            except self.cli.Failure as exc:
                info, context_error = {}, str(exc)
            evidence = manual_resolution(drift, template, logical, info, self.aws.profile, self.aws.region, stack)
            if self.source_root:
                linked = self.source_context(stack)
                local = linked.pop("template", None)
                evidence["local_source"] = linked
                if local is not None:
                    evidence["local_resource"] = local.get("Resources", {}).get(logical)
                    evidence["local_vs_deployed"] = source.differences(template.get("Resources", {}).get(logical), evidence["local_resource"])
            if context_error:
                evidence["stack_context_error"] = context_error
                evidence["guidance"] += " Stack context was unavailable; inherited tags could not be verified."
            return evidence, evidence, "Manual review", "Saves evidence and suggested corrections locally. No AWS changes or template deployment.", f"REVIEW {logical}"
        raise ReviewError("Invalid action")

    def diagnostic_inventory(self, data):
        stack = self.validate_stack(data.get("stack"))
        rows = self.cli.resources(self.aws, stack)
        inventory = [{"stack":stack,"logical":r["LogicalResourceId"],"type":r["ResourceType"],
                      "status":r.get("ResourceStatus",""),"physical":r.get("PhysicalResourceId","")}
                     for r in rows]
        for row in inventory:
            self.diagnostic_resources[(stack,row["logical"])] = row
        return {"resources":inventory}

    def diagnostic_start(self, data):
        mode = data.get("mode")
        if mode not in ("verify","investigate"):
            raise ReviewError("Invalid diagnostic mode")
        targets = data.get("targets")
        if not isinstance(targets,list) or not 0<len(targets)<=1000:
            raise ReviewError("Select between 1 and 1000 resources")
        chosen = {}
        for item in targets:
            if not isinstance(item,dict):
                raise ReviewError("Invalid resource selection")
            stack = self.validate_stack(item.get("stack"))
            logical = item.get("logical")
            if not isinstance(logical,str) or not re.fullmatch(r"[A-Za-z0-9]{1,255}",logical):
                raise ReviewError("Enter a valid logical resource ID")
            row = self.diagnostic_resources.get((stack,logical))
            if row is None:
                raise ReviewError("Load the resource inventory before running diagnostics")
            if mode=="investigate" and row["type"]!="AWS::SQS::Queue":
                raise ReviewError("Investigation currently supports SQS queues only")
            chosen[(stack,logical)] = row
        group, since = data.get("log_group"),data.get("since")
        if mode=="investigate" and group:
            if data.get("accept_cost") is not True:
                raise ReviewError("Confirm possible Logs Insights charges")
            if (not isinstance(group,str) or not re.fullmatch(r"[A-Za-z0-9_./#-]{1,512}",group)
                or not isinstance(since,str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}",since)):
                raise ReviewError("Enter a valid log group and UTC start date")
        else:
            group = since = None
        self.cancel_event = threading.Event()
        self.cancelled = self.finalizing = False
        self.running = True
        self.diagnostic = {"mode":mode,"total":len(chosen),"results":[],"running":True,"cancelled":False,"current":None}
        self.worker = threading.Thread(target=self.diagnostic_job,args=(mode,list(chosen.values()),group,since),daemon=True)
        self.worker.start()
        return {"running":True}

    def diagnostic_job(self, mode, targets, group, since):
        try:
            aws = self.cli.AWS(self.aws.profile,self.aws.region,cancel_event=self.cancel_event)
            deployed_cache = {}
            local_listing = None
            local_context = None
            for row in targets:
                aws.check_cancelled()
                with self.job_lock:
                    self.diagnostic["current"] = row["logical"]
                try:
                    if mode=="verify":
                        raw = self.cli.one_drift(aws,row["stack"],row["logical"])
                        result = {**row,"status":raw["StackResourceDriftStatus"],"differences":view(raw,None)["differences"]}
                        try:
                            stack,logical = row["stack"],row["logical"]
                            if stack not in deployed_cache:
                                deployed_cache[stack] = load_original(aws,stack,self.cli.TemplateLoader)
                            deployed = deployed_cache[stack]
                            local = None
                            if self.source_root:
                                if local_context is None:
                                    local_context = self.source_identity(aws)
                                    local_listing = source.catalog(self.source_root,local_context[1],self.cli.TemplateLoader,check_cancelled=aws.check_cancelled)
                                account,env = local_context
                                linked = source.match_catalog(self.source_root,stack,env,self.cli.TemplateLoader,local_listing,self.bindings.get((account,stack)))
                                if linked["status"]=="ambiguous":
                                    linked = source.resolve_ambiguous(self.source_root,stack,env,self.cli.TemplateLoader,linked,deployed)
                                local = linked.get("template")
                                result["local_source"] = {"status":linked["status"],"path":linked.get("path")}
                            if logical in deployed.get("Resources",{}):
                                result["comparison"] = reconcile.rows(raw,deployed,local,logical)
                        except self.cli.AuditCancelled:
                            raise
                        except Exception as exc:
                            result["comparison_error"] = str(exc)
                    else:
                        result = {**row,**self.cli.investigate(aws,row["stack"],row["logical"],group,since)}
                except self.cli.AuditCancelled:
                    raise
                except Exception as exc:
                    result = {**row,"error":str(exc)}
                with self.job_lock:
                    self.diagnostic["results"].append(result)
        except self.cli.AuditCancelled:
            with self.job_lock:
                self.diagnostic["cancelled"] = True
        finally:
            with self.job_lock:
                self.diagnostic["running"] = False
                self.diagnostic["current"] = None
                self.running = False

    def diagnostic_status(self):
        with self.job_lock:
            return copy.deepcopy(self.diagnostic)

    def dispatch(self, action, data):
        if action == "status":
            return self.job_status()
        if data.get("revision") != self.revision:
            raise ReviewError("Audit or AWS profile changed; reload the page before continuing")
        if action == "diagnostic-status":
            return self.diagnostic_status()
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
        if action == "diagnostic-inventory":
            return self.diagnostic_inventory(data)
        if action == "diagnostic-start":
            return self.diagnostic_start(data)
        if action == "list-audit-stacks":
            account, env = self.source_identity()
            result = {"profile": self.aws.profile, "region": self.aws.region, "account": account, "environment": env}
            try:
                result["stacks"] = self.available_stacks()
            except (OSError, self.cli.Failure, KeyError, TypeError) as exc:
                result.update(stacks=[], stack_list_error=str(exc))
            return result
        if action.startswith("reconcile-"):
            return self.reconcile_action(action,data)
        if action == "source-scope":
            return self.scoped_sources(data.get("stack"))
        if action == "source-home":
            if not self.source_root:
                return {"count":None}
            _,env = self.source_identity()
            listing = source.catalog(self.source_root,env,self.cli.TemplateLoader)
            return {"count":len(listing["templates"]),"status":listing["status"]}
        if action == "stack-tags":
            stack = self.validate_stack(data.get("stack"))
            info = self.cli.stack_info(self.aws,stack)
            return {"tags":info.get("Tags",[])}
        if action in ("source-create","source-scope-bind"):
            if not self.source_root:
                raise ReviewError("Link a local template directory first")
            stack = self.validate_stack(data.get("stack"))
            account,env = self.source_identity()
            if stack.startswith("arn:") and stack.split(":")[4]!=account:
                raise ReviewError("Stack belongs to a different account")
            deployed = load_original(self.aws,stack,self.cli.TemplateLoader)
            relative = data.get("path")
            if action == "source-create":
                if self.source_for(stack)["status"] != "not_found":
                    raise ReviewError("Create is only available for a missing local template")
                relative = reconcile.create_local(self.source_root,relative,deployed,env,self.cli.TemplateLoader)
            else:
                source.discover(self.source_root,stack,env,self.cli.TemplateLoader,selected=relative)
            self.bindings[(account,stack)] = relative
            self.snapshots = self.refresh_snapshot_sources(self.source_root,self.bindings,only=stack)
            self.approved = {key for key in self.approved if key[0]!=stack}
            self.change_sets.clear(); self.plans.clear()
            return {"path":relative}
        if action == "folder-picker-start":
            if self.folder_picker is not None:
                return {"running": True}
            initial = data.get("initial", "")
            if not isinstance(initial, str) or len(initial) > 4096:
                raise ReviewError("Invalid initial directory")
            self.folder_picker = FolderPicker(initial, language(data.get("lang")))
            return {"running": True}
        if action == "folder-picker-status":
            if self.folder_picker is None:
                raise ReviewError("No folder selector is open")
            try:
                result = self.folder_picker.poll()
            except Exception:
                self.close_folder_picker()
                raise
            if not result["running"]:
                self.close_folder_picker()
            return result
        if action == "source-config":
            self.close_folder_picker()
            value = data.get("root")
            if not isinstance(value, str):
                raise ReviewError("Invalid source configuration")
            new_root = source.root_path(value) if value.strip() else None
            changed = new_root != self.source_root
            if changed:
                snapshots = self.refresh_snapshot_sources(new_root)
                if self.settings_path:
                    settings.save_directory(self.settings_path,new_root)
                self.source_root = new_root
                self.snapshots = snapshots
                self.bindings.clear()
                # Keep staged values and captured AWS evidence. Reapprove after changing source.
                self.approved.clear(); self.change_sets.clear(); self.plans.clear()
                self.revision = secrets.token_urlsafe(12)
            if not changed and self.settings_path:
                settings.save_directory(self.settings_path,new_root)
            return {"configured":bool(new_root),"root":str(new_root) if new_root else "","revision":self.revision,
                    "changed":changed,"pending":len(self.staged)}
        if action in ("source-catalog", "source-file"):
            if not self.source_root:
                raise ReviewError("Link a local template directory first")
            account, env = self.source_identity()
            context = {"account": account, "environment": env, "root": str(self.source_root)}
            if action == "source-file":
                if env == "auto":
                    raise ReviewError("Environment could not be inferred from the active profile. Configure an account mapping at startup.")
                path = source.checked_file(self.source_root, data.get("path"))
                relative = path.relative_to(self.source_root)
                if source.env_score(relative, env) is None:
                    raise ReviewError("Selected template belongs to a different environment")
                return {**context, "path": relative.as_posix(),
                        "template": source.load_file(self.source_root, relative.as_posix(), self.cli.TemplateLoader)}
            result = source.catalog(self.source_root, env, self.cli.TemplateLoader)
            stacks = {}
            # The last audit is authoritative for its own snapshot only.
            for i, entry in enumerate(self.report):
                stack = entry["stack"]
                if stack.startswith("arn:") and stack.split(":")[4] != account:
                    continue
                stacks.setdefault(source.stack_name(stack), {"name": source.stack_name(stack), "stack": stack,
                                       "audit_key": str(i), "status": "AUDITED"})
            if env != "auto":
                try:
                    summaries = self.aws.call("cloudformation", "list-stacks").get("StackSummaries", [])
                    for summary in summaries:
                        if summary.get("StackStatus") == "DELETE_COMPLETE":
                            continue
                        arn, name = summary["StackId"], summary["StackName"]
                        if arn.startswith("arn:") and arn.split(":")[4] != account:
                            continue
                        row = stacks.setdefault(name, {"name": name, "audit_key": None})
                        if row.get("stack", "").startswith("arn:") and row["stack"] != arn:
                            row["audit_key"] = None
                        row.update(stack=arn, status=summary["StackStatus"])
                except (OSError, self.cli.Failure, KeyError, TypeError) as exc:
                    result["stack_list_error"] = str(exc)
            stack_rows = sorted(stacks.values(), key=lambda item: item["name"].casefold())
            for row in result["templates"]:
                relative = Path(row["path"])
                ranked = [(source.match_score(relative, item["name"]), item["name"]) for item in stack_rows]
                best = max((score for score, _ in ranked), default=0)
                row["matches"] = [name for score, name in ranked if score and score == best]
            return {**context, **result, "stacks": stack_rows}
        if action in ("source-stack", "source-bind"):
            entry = self.stack_entry(data.get("key"))
            stack = entry["stack"]
            if action == "source-bind":
                if not self.source_root:
                    raise ReviewError("Link a local template directory first")
                account, env = self.source_identity()
                relative = data.get("path")
                if not isinstance(relative, str) or not relative.strip():
                    raise ReviewError("Select a relative template path")
                source.discover(self.source_root, stack, env, self.cli.TemplateLoader, selected=relative)
                if env == "auto":
                    raise ReviewError("Environment could not be inferred from the active profile. Configure an account mapping at startup.")
                self.bindings[(account, stack)] = relative
                self.plans.clear()
            linked = self.source_context(stack)
            local = linked.pop("template", None)
            if local is not None:
                deployed = load_original(self.aws, stack, self.cli.TemplateLoader)
                statuses = {r["logical_id"]: r["status"] for r in entry.get("resources", [])}
                linked["inventory"] = [{**row, "aws_status": statuses.get(row["logical_id"], "NOT_AUDITED")}
                                       for row in source.inventory(deployed, local)]
                existing = {r["logical_id"]: i for i, r in enumerate(entry.get("resources", []))}
                present = {row["logical_id"] for row in linked["inventory"]}
                linked["inventory"].extend({"logical_id": logical, "status": "AWS_ONLY",
                                            "aws_status": status, "differences": []}
                                           for logical, status in statuses.items() if logical not in present)
                linked["inventory"].sort(key=lambda row: row["logical_id"])
                for row in linked["inventory"]:
                    if row["logical_id"] in existing:
                        row["resource_key"] = f'{data["key"]}:{existing[row["logical_id"]]}'
                linked["template_sections"] = source.differences(
                    {k:v for k,v in deployed.items() if k != "Resources"},
                    {k:v for k,v in local.items() if k != "Resources"})
            return linked
        if action == "audit":
            self.diagnostic.clear(); self.diagnostic_resources.clear()
            stack = self.scope(data.get("stack"))
            self.close_folder_picker()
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
            drift, template, resource = self.fresh(key)
            result = view(drift, resource)
            if self.source_root:
                stack, logical = self.resource(key)
                linked = self.source_context(stack)
                local = linked.pop("template", None)
                if local is not None:
                    local_resource = local.get("Resources", {}).get(logical)
                    linked["local_resource"] = local_resource
                    linked["differences"] = source.differences(resource, local_resource)
                    for key_name, property_name in (("expected_properties", "ExpectedProperties"), ("actual_properties", "ActualProperties")):
                        try:
                            linked[key_name] = object_value(drift.get(property_name))
                        except (ReviewError, ValueError, TypeError):
                            pass
                result["local_source"] = linked
            return result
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
                    f'<span id="active-account" class="muted" aria-live="polite">{t("Connecting to AWS…") if not self.running else ""}</span>'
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
<a data-tab="home" href="#home-menu">Home</a>
<a data-tab="audit" href="#audit-menu" aria-current="page">Audit</a>
<a data-tab="repair" href="#overview">Plan &amp; Repair</a>
<a data-tab="verify" href="#verify-menu">Verify</a>
<a data-tab="investigate" href="#investigate-menu">Investigate</a>
<a data-tab="settings" href="#settings-menu">Settings</a>
</nav>
<hr class="sidebar-separator">
<div class="side-context"><strong>Local session</strong>Reports and template proposals stay on this machine.</div>
</aside>
"""
        help_items = {
            "home": ("Review the current AWS account and the last audit at a glance.", [
                ("Account overview", "Counts stacks and compatible local templates for the selected profile and region."),
                ("Stacks and tags", "Expand a stack to inspect its status and AWS tags."),
                ("Executive summary", "Shows the latest audit totals. Select a count to open its resource list.")]),
            "audit": ("Compare CloudFormation's deployed template, AWS resources and the linked local template to detect drift.", [
                ("Search stacks", "Filter the account's stacks by name or ARN. Check one, several or all stacks in the current region."),
                ("Refresh stacks", "Reload the stack inventory without changing the profile."),
                ("Local template sources", "Find or create the corresponding YAML template for the selected stack using the global directory."),
                ("Run audit", "Detect drift and capture the current inventory. Cancel stops local processing; work already started in AWS may continue."),
                ("Download PDF", "Export the latest completed audit without raw property values.")]),
            "repair": ("Review the audit findings, decide what each property should be and apply only approved changes.", [
                ("Select and approve", "Choose and approve a value from a source, or approve your edited value. AWS is unchanged until deployment."),
                ("Final value (JSON)", "Edit an individual property manually; JSON is the editor format, not the saved template format."),
                ("Pending changes", "Approve individual decisions or a complete stack. Unapproved stacks remain unchanged."),
                ("Save template", "Write the approved candidate to YAML locally, optionally replacing an audited YAML file with a backup."),
                ("Deploy", "Prepare a drift-aware Change Set, inspect its impact and confirm execution. All detected drift in a targeted stack must be resolved and approved.")]),
            "verify": ("Recheck selected resources against CloudFormation and compare current values without modifying AWS.", [
                ("Resource selection", "Choose stacks, load their resources and search by logical ID, type or physical ID. Select one or several resources."),
                ("Verify selected resources", "Run a fresh drift check for each resource. Expand a result to compare local, deployed and actual values when available."),
                ("Cancel", "Stop local processing and retain completed results. An AWS request already started may continue.")]),
            "investigate": ("Look for evidence of SQS queue deletion in AWS logs, including who performed the action and when.", [
                ("Resource selection", "Select SQS queues from the inventory of the chosen stacks."),
                ("CloudTrail Event History (90 days)", "Search recent management events in the active account and region."),
                ("Historical CloudWatch Logs Insights", "Choose a CloudWatch log group and start date to search older retained events. Queries may incur charges."),
                ("Investigate selected resources", "Show matching deletion events with timestamp, identity, source IP and request details. No matching events do not prove that no deletion occurred."),
                ("Cancel", "Stop local processing and retain completed results. A historical AWS query may continue.")]),
            "settings": ("Configure the shared local template directory once for all tools.", [
                ("Template directory", "Choose the root containing project and environment directories. The active AWS profile determines compatible templates."),
                ("Browse…", "Open the operating system folder picker."),
                ("Link directory", "Save the source locally without reloading the page. Leave the field empty to unlink."),
                ("Pending decisions", "Changing the linked directory preserves staged values and the AWS audit. Approvals must be reviewed again before deployment.")])
        }
        help_markup = ""
        for tab,(description,options) in help_items.items():
            help_markup += (f'<section class="tool-help" data-tool-help="{tab}" hidden><p>{t(description)}</p>'
                            f'<details><summary>{t("How to use this tool")}</summary><dl>')
            for name,explanation in options:
                help_markup += f'<dt>{t(name)}</dt><dd>{t(explanation)}</dd>'
            help_markup += '</dl></details></section>'
        menu = """
<section class="card control-panel" id="home-menu">
<div class="panel-heading"><h2>Account overview</h2></div><div class="panel-body">
<div class="threeway-grid"><div><h3>Stacks</h3><strong id="home-stacks">—</strong></div><div><h3>Local templates</h3><strong id="home-templates">—</strong></div></div>
<h3>Stacks and tags</h3><div id="home-stack-list"></div></div></section>
<section class="card control-panel" id="audit-menu">
<div class="panel-heading"><h2 id="scope-heading">Audit configuration</h2></div>
<div class="panel-body">
<div class="audit-toolbar">
<label class="field audit-search"><span>Search stacks</span><input type="search" id="audit-stack-search" placeholder="Search stacks…"></label>
<button type="button" id="refresh-audit-stacks">Refresh stacks</button></div>
<details id="audit-stack-results" class="audit-results-disclosure" open>
<summary><strong>Stack results</strong><span id="audit-results-count" class="muted" aria-live="polite"></span></summary>
<div class="audit-selection-tools"><label class="stack-choice"><input type="checkbox" id="audit-all-stacks"> Select all stacks in this region</label><button type="button" id="clear-audit-stacks">Clear selection</button></div>
<div class="audit-list-scroll"><table class="audit-stack-table"><colgroup><col class="audit-checkbox-col"><col><col class="audit-status-col"></colgroup><thead><tr><th scope="col"><span class="sr-only">Select</span></th><th scope="col">Stack name</th><th scope="col">Status</th></tr></thead><tbody id="audit-stack"></tbody></table></div>
</details>
<div class="field-row" id="audit-manual-row" hidden><label class="field"><span>Stack name or ARN</span><input id="audit-stack-manual" placeholder="Stack name or ARN"></label></div>
<div class="audit-footer"><p class="muted" id="audit-stack-status" aria-live="polite"></p><button type="button" class="btn-primary" id="run-audit">Run audit</button></div>
<progress id="audit-bar" aria-label="Audit progress" hidden></progress>
<p id="audit-status" class="audit-feedback" aria-live="polite"></p>
</div></section>
<section class="card control-panel" id="diagnostic-resources" hidden>
<div class="panel-heading"><h2>Resource selection</h2></div><div class="panel-body">
<div class="audit-toolbar"><label class="field audit-search"><span>Search resources</span><input type="search" id="diagnostic-search" placeholder="Logical ID, stack, type or physical ID"></label><button id="load-diagnostic-resources" type="button">Load resources</button><button id="stop-diagnostic-inventory" type="button" hidden>Stop loading</button></div>
<details class="audit-results-disclosure" id="diagnostic-resource-results" open><summary><strong>Resource results</strong><span id="diagnostic-count" class="muted"></span></summary>
<div class="audit-selection-tools"><label class="stack-choice"><input id="diagnostic-select-all" type="checkbox"> Select matching resources</label><button id="clear-diagnostic-resources" type="button">Clear selection</button></div>
<div class="audit-list-scroll"><table class="audit-stack-table diagnostic-table"><colgroup><col class="audit-checkbox-col"><col><col class="diagnostic-type-col"><col class="audit-status-col"></colgroup><thead><tr><th><span class="sr-only">Select</span></th><th>Logical ID / Stack</th><th>Resource type</th><th>Status</th></tr></thead><tbody id="diagnostic-resource-rows"></tbody></table></div></details>
<p class="muted" id="diagnostic-message" aria-live="polite"></p></div></section>
<section class="card control-panel" id="verify-menu" hidden>
<div class="panel-heading"><h2>Verify resource</h2></div><div class="panel-body">
<div class="field-actions"><button type="button" id="cancel-verify" hidden>Cancel</button><button type="button" class="btn-primary" id="run-verify">Verify selected resources</button></div>
<progress id="verify-progress" hidden></progress><p id="verify-status" aria-live="polite"></p><div id="verify-result" class="diagnostic-output"></div></div></section>
<section class="card control-panel" id="investigate-menu" hidden>
<div class="panel-heading"><h2>Investigate deletion</h2></div><div class="panel-body">
<p class="muted">SQS only. CloudTrail Event History covers the last 90 days. Historical Logs Insights queries may incur charges.</p>
<label class="field"><span>Evidence source</span><select id="investigate-history"><option value="events">CloudTrail Event History (90 days)</option><option value="logs">Historical CloudWatch Logs Insights</option></select></label>
<div id="historical-settings" hidden><div class="field-row"><label class="field"><span>CloudWatch log group</span><input id="log-group"></label>
<label class="field"><span>UTC date</span><input id="since" type="date"></label></div>
<label class="field-check"><input type="checkbox" id="accept-cost"> Accept possible Logs Insights charges</label></div>
<div class="field-actions"><button id="cancel-investigate" type="button" hidden>Cancel</button><button type="button" class="btn-primary" id="run-investigate">Investigate selected resources</button></div>
<progress id="investigate-progress" hidden></progress><p id="investigate-status" aria-live="polite"></p><div id="investigate-result" class="diagnostic-output"></div></div></section>
"""
        sidebar, menu = static_markup(lang, sidebar), static_markup(lang, menu)
        root_value = html_escape(str(self.source_root)) if self.source_root else ""
        settings_menu = (f'<section class="card control-panel" id="settings-menu" hidden><div class="panel-heading"><h2>{t("Global template configuration")}</h2></div>'
                       f'<div class="panel-body"><p class="muted">{t("Link one directory for all tools. The active AWS profile determines the environment.")}</p>'
                       f'<div class="field-row"><label class="field"><span>{t("Template directory")}</span>'
                       f'<input id="source-root" value="{root_value}" placeholder="/path/to/infrastructure"></label>'
                       f'<div class="field-actions"><button type="button" id="choose-source-folder"{disabled}>{t("Browse…")}</button></div>'
                       f'<div class="field-actions"><button type="button" id="save-source"{disabled}>{t("Link directory")}</button></div></div>'
                       f'<p class="muted" id="source-context">{t("Environment inherited from the active AWS profile")}</p>'
                       f'<p class="muted" id="source-lock-message" hidden>{t("Directory changes are paused while an operation runs. Your selections and results remain available.")}</p>'
                       f'<p class="muted">{t("Changing the directory keeps the audit and staged values, but requires fresh approval. Previously exported audit reports are unchanged.")}</p>'
                       '<p id="source-status" aria-live="polite"></p></div></section>')
        source_menu = (f'<section class="card control-panel" id="source-menu"><details class="source-disclosure"><summary><strong>{t("Local template sources")}</strong>'
                       f'<span class="muted" id="linked-root-label">{root_value or t("No directory linked")}</span></summary>'
                       f'<div class="panel-body"><div class="field-actions"><a href="#settings-menu">{t("Manage directory in Settings")}</a></div>'
                       '<div id="source-catalog" aria-live="polite"></div></div></details></section>')
        menu = menu.replace('<section class="card control-panel" id="diagnostic-resources"',source_menu+'<section class="card control-panel" id="diagnostic-resources"',1)
        menu += settings_menu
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
        executive, separator, rest = report_body.partition('<h2 id="overview">')
        if separator:
            menu = menu.replace('<h3>'+t("Stacks and tags")+'</h3>', executive+'<h3>'+t("Stacks and tags")+'</h3>',1)
            report_body = separator + rest
        report_body = report_body.replace(t("Review live differences"),t("Review differences"))
        report_body = report_body.replace(t("Generated locally by CFN Drift Manager · Audit snapshot. Live reviews recheck AWS before any action."),t("Generated locally by CFN Drift Manager · Audit snapshot."))
        report_body = re.sub(r'<button type="button" class="source-stack"[^>]*>.*?</button><div class="review-panel" aria-live="polite"></div>', "", report_body)
        head = head.replace("</head>", "<style>"+CONSOLE_CSS+"</style></head>", 1)
        return (head + f'<body class="console" data-running="{str(self.running).lower()}" data-region="{html_escape(self.aws.region)}" data-diagnostic="{html_escape(self.diagnostic.get("mode","") if self.diagnostic.get("running") else "")}">'
                + topbar + '<div class="console-shell">' + sidebar
                + f'<main class="workspace"><h1 class="page-title" id="page-title">{t("Audit stacks")}</h1>'
                + help_markup + menu + '<div id="audit-results">' + snapshot + report_body
                + '</div>' + static_markup(lang,'<section class="card control-panel" id="batch-menu"><div class="panel-heading"><h2>Pending changes</h2></div><div class="panel-body"><div id="pending-list"></div><div class="field-actions"><button id="save-batch" disabled>Save template</button><button class="btn-primary" id="deploy-batch" disabled>Deploy</button></div><div id="batch-feedback"></div></div></section>') + '</main></div>'
                + f'<script nonce="{self.nonce}">{NAV_SCRIPT}\nconst translations={json.dumps(ES if lang=="es" else {},ensure_ascii=False)};\n{SCRIPT}</script></body></html>')


def serve(aws, report, meta, directory, cli, templates_dir=None, template_env="auto", account_env=None):
    settings_path = settings.config_path()
    root = templates_dir if templates_dir is not None else settings.load_directory(settings_path)
    session = ReviewSession(aws, report, meta, Path(directory), cli, root, template_env, account_env, settings_path)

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
            if self.path not in ("/api/review", "/api/plan", "/api/apply", "/api/audit", "/api/status", "/api/verify", "/api/investigate", "/api/profile", "/api/cancel", "/api/pdf", "/api/source-config", "/api/source-stack", "/api/source-bind", "/api/source-catalog", "/api/source-file", "/api/list-audit-stacks", "/api/folder-picker-start", "/api/folder-picker-status", "/api/source-scope", "/api/source-create", "/api/source-scope-bind", "/api/source-home", "/api/stack-tags", "/api/reconcile-review", "/api/reconcile-stage", "/api/reconcile-pending", "/api/reconcile-approve", "/api/reconcile-save", "/api/reconcile-deploy", "/api/reconcile-preview", "/api/reconcile-execute", "/api/diagnostic-inventory", "/api/diagnostic-start", "/api/diagnostic-status"):
                self.reply(404, {"error": "Not found"})
                return
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= (262144 if self.path == "/api/diagnostic-start" else 16384) or self.headers.get("Content-Type") != "application/json":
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
        finally:
            session.close_folder_picker()
