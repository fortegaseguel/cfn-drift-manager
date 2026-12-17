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
from .folder_picker import FolderPicker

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
  button.disabled=true;panel.replaceChildren(el('p',t('Refreshing resource from AWS…')));
  try{
    const data=await api('review',key);
    panel.replaceChildren(el('p',(t('Live status')+': ')+data.status+' · '+data.type));
    if(data.local_source)threeWay(panel,data);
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
    const actions=el('div',undefined,'source-actions'),preview=el('div');
    if(['MODIFIED','DELETED'].includes(data.status)){
      actions.append(actionButton(t('Keep template · plan AWS repair'),()=>prepare('keep',key,preview)),
                     actionButton(t('Keep AWS reality · propose template'),()=>prepare('adopt',key,preview)));
    }
    if(data.local_source?.status==='matched'){
      actions.append(actionButton(t('Keep local · deployment proposal'),()=>prepare('local',key,preview)),
                     actionButton(t('Keep deployed · local proposal'),()=>prepare('deployed',key,preview)));
    }
    if(actions.childNodes.length||data.local_source){
      actions.append(actionButton(t('Manual review · save evidence'),()=>prepare('manual',key,preview)));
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
      if(direction==='adopt'&&e.message.includes('local and AWS both changed')){
        panel.append(actionButton(t('Use AWS values for conflicting local literals'),()=>prepare('adopt_override',key,panel)));
      }
    }
  }
}
document.querySelectorAll('button.review').forEach(b=>b.addEventListener('click',()=>review(b)));
document.querySelectorAll('button.source-stack').forEach(b=>b.addEventListener('click',()=>stackSource(b)));
const sourceConfig=document.getElementById('save-source');
const browseSource=document.getElementById('browse-source');
const catalogPanel=document.getElementById('source-catalog');
async function browseTemplates(){
  browseSource.disabled=true;catalogPanel.replaceChildren(el('p',t('Searching local templates…')));
  try{
    const data=await api('source-catalog',null);
    catalogPanel.replaceChildren();
    catalogPanel.append(el('p',t('AWS account')+': '+data.account+' · '+(data.environment==='auto'?t('Unknown environment'):t(data.environment))+' · '+data.root));
    if(data.status==='environment_required'){
      catalogPanel.append(el('p',t('Environment could not be inferred from the active profile. Configure an account mapping at startup.'),'error'));return;
    }
    if(data.status==='scan_limit')catalogPanel.append(el('p',t('Scan limit reached; inventory is incomplete.'),'error'));
    if(data.stack_list_error)catalogPanel.append(el('p',t('AWS stack listing unavailable')+': '+data.stack_list_error,'error'));
    catalogPanel.append(el('p',t('{count} templates · {excluded} files in other environments · {unreadable} non-template/unreadable files skipped',{count:data.templates.length,excluded:data.excluded,unreadable:data.unreadable}),'muted'));
    const search=el('input');search.type='search';search.placeholder=t('Search template or stack');
    const project=el('select');project.setAttribute('aria-label',t('Project'));
    const all=el('option',t('All projects'));all.value='';project.append(all);
    for(const name of [...new Set(data.templates.map(x=>x.project))].sort()){
      const option=el('option',name);option.value=name;project.append(option);
    }
    const filter=el('select');filter.setAttribute('aria-label',t('Stack match'));
    for(const [value,label] of [['all','All templates'],['matched','Name match'],['unmatched','No name match']]){
      const opt=el('option',t(label));opt.value=value;filter.append(opt);
    }
    const controls=el('div',undefined,'table-controls');controls.append(search,project,filter);
    const rows=el('tbody'),table=el('table'),header=el('thead'),tr=el('tr');
    for(const label of ['Project','Template','Environment','Resources','Stack match','Actions'])tr.append(el('th',t(label)));
    header.append(tr);table.append(header,rows);
    const wrapper=el('div',undefined,'table-wrap');wrapper.append(table);
    const paging=el('div',undefined,'source-actions'),count=el('span'),prev=actionButton(t('Previous'),()=>{page--;paint();}),next=actionButton(t('Next'),()=>{page++;paint();});
    paging.append(prev,count,next);
    const detail=el('div',undefined,'source-catalog-detail');
    catalogPanel.append(controls,wrapper,paging,detail);let page=0;
    function paint(){
      const q=search.value.toLowerCase().trim();
      const match=data.templates.filter(row=>(!project.value||row.project===project.value)&&
        (filter.value==='all'||(filter.value==='matched')===Boolean(row.matches.length))&&
        [row.path,row.project,...row.matches].join(' ').toLowerCase().includes(q));
      const pages=Math.max(1,Math.ceil(match.length/25));page=Math.min(Math.max(0,page),pages-1);
      rows.replaceChildren();
      for(const row of match.slice(page*25,page*25+25)){
        const tr=el('tr');tr.append(el('td',row.project),el('td',row.path),el('td',row.environments.map(value=>t(value)).join(', ')),el('td',String(row.resource_count)),el('td',row.matches.join(', ')||t('No name match')));
        const actions=el('td');actions.append(actionButton(t('Review template'),()=>showTemplate(row,detail,data.stacks)));tr.append(actions);rows.append(tr);
      }
      count.textContent=t('Page {page} of {pages}',{page:page+1,pages})+' · '+t('Showing {shown} of {total}',{shown:Math.min(25,Math.max(0,match.length-page*25)),total:match.length});
      prev.disabled=page===0;next.disabled=page+1>=pages;
    }
    for(const input of [search,project,filter])input.addEventListener(input===search?'input':'change',()=>{page=0;paint();});
    paint();
  }catch(e){catalogPanel.replaceChildren(el('p',e.message,'error'));}
  finally{browseSource.disabled=false;}
}
async function showTemplate(row,panel,stacks){
  panel.replaceChildren(el('h3',row.path),el('p',t('Working…')));
  panel.scrollIntoView({block:'nearest'});
  try{
    const data=await api('source-file',null,{path:row.path});
    panel.replaceChildren(el('h3',row.path));
    const select=el('select');select.setAttribute('aria-label',t('Stack to compare'));
    const none=el('option',t('Choose a stack'));none.value='';select.append(none);
    for(const stack of stacks){
      const opt=el('option',stack.name+(stack.audit_key!==null?' · '+t('Audited'):''));
      opt.value=stack.name;if(row.matches.length===1&&row.matches[0]===stack.name)opt.selected=true;select.append(opt);
    }
    const compare=actionButton(t('Compare / audit stack'),async()=>{
      const chosen=stacks.find(stack=>stack.name===select.value);if(!chosen)return;
      if(chosen.audit_key!==null){
        const b=document.querySelector('button.source-stack[data-source-stack="'+chosen.audit_key+'"]');
        if(b){location.hash='stack-'+chosen.audit_key;selectTab('repair');await stackSource(b,row.path);b.scrollIntoView({block:'center'});}
      }else{
        selectTab('audit');location.hash='audit-menu';chooseAuditStack(chosen.stack);
        document.getElementById('audit-menu').scrollIntoView({block:'start'});
        document.getElementById('audit-status').textContent=t('Run the audit, then return to the template inventory to compare.');
      }
    });
    compare.disabled=!select.value;select.addEventListener('change',()=>compare.disabled=!select.value);
    const controls=el('div',undefined,'source-actions');controls.append(select,compare);panel.append(controls);
    const resources=el('details');resources.open=true;resources.append(el('summary',t('Resources')+' ('+Object.keys(data.template.Resources).length+')'));
    for(const [id,value] of Object.entries(data.template.Resources)){
      const item=el('details');item.append(el('summary',id+' · '+(value?.Type||'')),el('pre',fmt(value)));resources.append(item);
    }
    const full=el('details');full.append(el('summary',t('Full local template')),el('pre',fmt(data.template)));
    panel.append(resources,full);
  }catch(e){panel.replaceChildren(el('p',e.message,'error'));}
}
browseSource.addEventListener('click',browseTemplates);
sourceConfig.addEventListener('click',async()=>{
  sourceConfig.disabled=true;
  const status=document.getElementById('source-status');
  try{
    await api('source-config',null,{root:document.getElementById('source-root').value});
    location.reload();
  }catch(e){status.textContent=e.message;sourceConfig.disabled=false;}
});
const chooseFolder=document.getElementById('choose-source-folder');
chooseFolder.addEventListener('click',async()=>{
  const input=document.getElementById('source-root'),status=document.getElementById('source-status');
  chooseFolder.disabled=true;sourceConfig.disabled=true;status.textContent=t('Select a folder in your desktop dialog…');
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
  finally{chooseFolder.disabled=false;sourceConfig.disabled=false;}
});
function maybeReview(item){
  if(!item||(!['MODIFIED','DELETED'].includes(item.dataset.status)&&!document.getElementById('source-root').value))return;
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
  document.getElementById('source-menu').hidden=!['audit','repair'].includes(tab);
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
const auditSelect=document.getElementById('audit-stack'), auditSearch=document.getElementById('audit-stack-search');
const auditManual=document.getElementById('audit-stack-manual'), auditManualRow=document.getElementById('audit-manual-row');
const auditRefresh=document.getElementById('refresh-audit-stacks'), auditStackStatus=document.getElementById('audit-stack-status');
let availableStacks=[], stacksLoaded=false, stacksLoading=false, accountConnected=false, auditLocked=document.body.dataset.running==='true';
function showAccountContext(data){
  const context=document.getElementById('active-account');
  const sourceContext=document.getElementById('source-context');
  if(data.account){
    const env=data.environment==='auto'?t('Unknown environment'):t(data.environment);
    context.textContent=t('AWS account')+': '+data.account+' · '+env;
    sourceContext.textContent=t('Environment inherited from the active AWS profile')+': '+env;
  }else{
    context.textContent=t('AWS account not connected');
    sourceContext.textContent=t('Select a working AWS profile in the top bar.');
  }
}
function auditTarget(){
  return auditSelect.value==='__manual__'?auditManual.value.trim():auditSelect.value;
}
function updateAuditControls(){
  auditManualRow.hidden=auditSelect.value!=='__manual__';
  auditSelect.disabled=auditLocked;
  auditManual.disabled=auditLocked;
  auditSearch.disabled=auditLocked||stacksLoading;
  auditRefresh.disabled=auditLocked||stacksLoading;
  auditButton.disabled=auditLocked||!accountConnected||!auditTarget()||(stacksLoading&&auditSelect.value!=='__manual__');
}
function paintAuditStacks(){
  const prior=auditSelect.value, q=auditSearch.value.trim().toLowerCase();
  const rows=availableStacks.filter(row=>[row.name,row.stack,row.status].join(' ').toLowerCase().includes(q));
  const placeholder=el('option',t('Choose a stack'));placeholder.value='';
  const all=el('option',t('All stacks')+(stacksLoaded?' ('+availableStacks.length+')':''));all.value='all';all.disabled=!stacksLoaded||!availableStacks.length;
  const manual=el('option',t('Enter name or ARN manually'));manual.value='__manual__';
  auditSelect.replaceChildren(placeholder,all);
  for(const stack of rows){
    const option=el('option',stack.name+' · '+stack.status+(stack.nested?' · '+t('Nested'):''));option.value=stack.stack;
    auditSelect.append(option);
  }
  auditSelect.append(manual);
  if([...auditSelect.options].some(option=>option.value===prior&&!option.disabled))auditSelect.value=prior;
  else auditSelect.value='';
  if(stacksLoaded)auditStackStatus.textContent=t('{shown} of {total} stacks in this profile and region',{shown:rows.length,total:availableStacks.length});
  updateAuditControls();
}
async function loadAuditStacks(){
  if(auditLocked||stacksLoading)return;
  stacksLoading=true;stacksLoaded=false;availableStacks=[];paintAuditStacks();
  auditStackStatus.textContent=t('Loading AWS stacks…');
  try{
    const data=await api('list-audit-stacks',null);
    accountConnected=Boolean(data.account);showAccountContext(data);
    availableStacks=data.stacks;stacksLoaded=!data.stack_list_error;
    paintAuditStacks();
    if(data.stack_list_error)auditStackStatus.textContent=t('Could not list stacks. Enter a name or ARN manually.')+' '+data.stack_list_error;
    if(accountConnected&&!browseSource.disabled&&!catalogPanel.hasChildNodes()&&!document.getElementById('source-menu').hidden)browseTemplates();
  }catch(e){
    accountConnected=false;showAccountContext({});
    auditStackStatus.textContent=t('Could not connect to the active AWS profile.')+' '+e.message;
  }finally{stacksLoading=false;updateAuditControls();}
}
function chooseAuditStack(stack){
  auditSearch.value='';paintAuditStacks();
  if(availableStacks.some(row=>row.stack===stack)){
    auditSelect.value=stack;
  }else{
    auditSelect.value='__manual__';auditManual.value=stack;
  }
  updateAuditControls();
}
auditRefresh.addEventListener('click',loadAuditStacks);
auditSearch.addEventListener('input',paintAuditStacks);
auditSelect.addEventListener('change',updateAuditControls);
auditManual.addEventListener('input',updateAuditControls);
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
    await api('audit',null,{stack});
    await watchAudit();
  }catch(e){auditStatus.textContent=e.message;auditLocked=false;updateAuditControls();profileSelect.disabled=false;}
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
    def __init__(self, aws, report, meta, directory, cli, templates_dir=None, template_env="auto", account_env=None):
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
        self.source_root = source.root_path(templates_dir) if templates_dir else None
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
            self.bindings.clear()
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

    def compare_audit_sources(self, report, audit_aws, progress, all_stacks=False):
        """Automatically resolve local templates and reconcile every audited stack."""
        if not self.source_root:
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
            local_summary = self.compare_audit_sources(report, audit_aws, progress, stack == "all")
            with self.job_lock:
                audit_aws.check_cancelled()
                self.finalizing = True
            progress.stage("Writing report")
            meta = metadata(self.aws.profile, self.aws.region, stack if stack != "all" else "All non-deleted stacks in selected region")
            if local_summary is not None:
                meta["local_source"] = local_summary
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
            return payload, changes, "Adopt AWS reality", "Saves a NEW JSON template candidate locally. Does not deploy or edit your source repository.", f"SAVE {logical}"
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
        if action == "list-audit-stacks":
            account, env = self.source_identity()
            result = {"profile": self.aws.profile, "region": self.aws.region, "account": account, "environment": env}
            try:
                result["stacks"] = self.available_stacks()
            except (OSError, self.cli.Failure, KeyError, TypeError) as exc:
                result.update(stacks=[], stack_list_error=str(exc))
            return result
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
            if new_root:
                self.source_identity()
            self.source_root = new_root
            self.bindings.clear()
            self.plans.clear()
            self.revision = secrets.token_urlsafe(12)
            return {"configured": bool(new_root)}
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
            stack = self.validate_stack(data.get("stack"))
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
<div class="field-row"><label class="field audit-search"><span>Search stacks</span><input type="search" id="audit-stack-search" placeholder="Search stacks…"></label>
<label class="field audit-select"><span>Stack</span><select id="audit-stack"><option value="">Choose a stack</option><option value="__manual__">Enter name or ARN manually</option></select></label>
<div class="field-actions"><button type="button" id="refresh-audit-stacks">Refresh stacks</button>
<button type="button" class="btn-primary" id="run-audit">Run audit</button></div></div>
<div class="field-row" id="audit-manual-row" hidden><label class="field"><span>Stack name or ARN</span><input id="audit-stack-manual" placeholder="Stack name or ARN"></label></div>
<p class="muted" id="audit-stack-status" aria-live="polite"></p>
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
        root_value = html_escape(str(self.source_root)) if self.source_root else ""
        source_menu = (f'<section class="card control-panel" id="source-menu"><div class="panel-heading"><h2>{t("Local template sources")}</h2></div>'
                       f'<div class="panel-body"><div class="field-row"><label class="field"><span>{t("Template directory")}</span>'
                       f'<input id="source-root" value="{root_value}" placeholder="/path/to/infrastructure"></label>'
                       f'<div class="field-actions"><button type="button" id="choose-source-folder"{disabled}>{t("Browse…")}</button></div>'
                       f'<div class="field-actions"><button type="button" id="save-source"{disabled}>{t("Link directory")}</button></div></div>'
                       f'<p class="muted">{t("The directory is read locally. Automatic matching uses the account environment and stack name; ambiguous matches require selection.")}</p>'
                       f'<p class="muted" id="source-context">{t("Environment inherited from the active AWS profile")}</p>'
                       '<p id="source-status" aria-live="polite"></p>'
                       f'<button type="button" id="browse-source"{" disabled" if self.running or not self.source_root else ""}>{t("Browse environment templates")}</button>'
                       '<div id="source-catalog" aria-live="polite"></div></div></section>')
        menu += source_menu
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


def serve(aws, report, meta, directory, cli, templates_dir=None, template_env="auto", account_env=None):
    session = ReviewSession(aws, report, meta, Path(directory), cli, templates_dir, template_env, account_env)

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
            if self.path not in ("/api/review", "/api/plan", "/api/apply", "/api/audit", "/api/status", "/api/verify", "/api/investigate", "/api/profile", "/api/cancel", "/api/pdf", "/api/source-config", "/api/source-stack", "/api/source-bind", "/api/source-catalog", "/api/source-file", "/api/list-audit-stacks", "/api/folder-picker-start", "/api/folder-picker-status"):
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
        finally:
            session.close_folder_picker()
