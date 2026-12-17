"""Visual styling for the local console; exported audit reports stay printable."""

CONSOLE_CSS = """
:root{--chrome:#172b3b;--chrome-muted:#aabcc8;--surface:#fff;--bg:#eef2f5;--ink:#182b3a;--muted:#596b79;--line:#d6dfe5;--accent:#087f83;--accent-dark:#05666a;--accent-soft:#e6f3f3;--danger:#a73030;--header-height:64px;--sidebar-width:218px;font-size:14px}
body.console{background:var(--bg);color:var(--ink);min-height:100vh}
.console [hidden]{display:none!important}
.console a{color:#146b86;text-underline-offset:3px}
.console a:focus-visible,.console button:focus-visible,.console select:focus-visible,.console input:focus-visible,.console summary:focus-visible{outline:3px solid #63b6c7;outline-offset:2px}
.console .console-topbar{position:sticky;top:0;z-index:20;display:flex;justify-content:space-between;align-items:center;gap:16px;min-height:var(--header-height);padding:10px 24px;color:#f4f8fa;background:var(--chrome);border:0;box-shadow:0 2px 6px #14263825}
.console-brand{display:flex;gap:12px;align-items:center;white-space:nowrap;font-size:17px;font-weight:700;letter-spacing:-.3px}
.console .menu-toggle{margin:0;padding:7px 9px;background:transparent;color:#edf4f6;border:1px solid #667d8e;font-size:20px;line-height:1;border-radius:5px}
.console .menu-toggle:hover{background:#2b4354}
.console .profile-switch{margin:0;gap:10px;justify-content:flex-end;color:#e9f0f4}
.console .profile-switch label{color:var(--chrome-muted);font-weight:500;font-size:12px}
.console .profile-switch select{min-width:152px;max-width:260px;background:#263e50;border-color:#587181;color:#fff;padding:7px 10px}
.console .profile-switch .muted{color:#d0dde5}.console #profile-status:not(:empty){max-width:300px;color:#ffccb6;font-size:12px}
.console .region-pill{border-left:1px solid #537080;padding-left:12px;font-variant-numeric:tabular-nums}
.console #cancel-audit{margin:0;border-color:#db9696;color:#ffe9e9;background:#603037}
.console #cancel-audit:hover{background:#803e46}
.console .console-shell{display:grid;grid-template-columns:var(--sidebar-width) minmax(0,1fr);min-height:calc(100vh - var(--header-height))}
.console .sidebar{position:sticky;top:var(--header-height);align-self:start;height:calc(100vh - var(--header-height));overflow:auto;background:#fff;border-right:1px solid var(--line);padding:22px 12px}
.console .side-title{font-weight:700;font-size:13px;color:#526775;padding:0 10px 12px}
.console .side-nav{display:grid;gap:5px}
.console .side-nav a{display:flex;align-items:center;justify-content:space-between;gap:8px;min-height:42px;margin:0;padding:10px 12px;text-decoration:none;color:#435766;font-weight:500;border:0;border-left:3px solid transparent;border-radius:4px}
.console .side-nav a:hover{background:#f1f5f8;color:#1b3b4e}
.console .side-nav a[aria-current="page"]{color:#07646b;background:var(--accent-soft);border-left-color:var(--accent);font-weight:700}
.console .side-nav a[aria-current="page"]::after{content:'›';font-size:18px;line-height:1}
.console .sidebar-separator{border:0;border-top:1px solid var(--line);margin:22px 10px 14px}
.console .side-context{font-size:12px;color:#5d6d78;padding:0 10px;line-height:1.6;overflow-wrap:anywhere}
.console .side-context strong{display:block;color:#344d5e;margin-bottom:4px}
.console .workspace{max-width:none;width:100%;min-width:0;margin:0;padding:26px clamp(16px,2.9vw,44px) 38px}
.console .page-title{margin:0 0 18px;font-size:27px;letter-spacing:-.65px;color:#1a3142;font-weight:720}
.console .card{border:1px solid var(--line);border-radius:8px;box-shadow:0 1px 2px #132b4010;margin:0 0 18px;padding:20px}
.console .control-panel{padding:0}
.console .panel-heading{padding:16px 20px;border-bottom:1px solid var(--line)}
.console .panel-heading h2,.console .panel-heading h3{margin:0;font-size:16px;font-weight:700}
.console .panel-body{padding:18px 20px}
.console .field-row{display:flex;gap:14px;flex-wrap:wrap;align-items:flex-end}
.console .field{display:flex;flex:1 1 220px;min-width:160px;flex-direction:column;gap:7px;margin:0}
.console .field span{color:#344d5e;font-size:13px;font-weight:600}
.console .field input,.console .field select,.console .table-controls input,.console .table-controls select{width:100%;border:1px solid #9eafb9;border-radius:5px;padding:9px 12px;min-height:38px;background:#fff;color:var(--ink)}
.console .field-check{display:flex;align-items:center;gap:7px;margin:14px 0;color:#344d5e}
.console .field-check input{accent-color:var(--accent)}
.console .field-actions{display:flex;align-items:center;justify-content:flex-end;gap:10px;flex:0 0 auto}
.console button{line-height:1.35;border-color:#8da1ae;color:#285365;font-size:13px;font-weight:650;border-radius:5px;padding:9px 13px;margin:0;background:#fff}
.console button:hover{background:#eef5f6;border-color:#5e9299}
.console button.btn-primary{background:var(--accent);color:#fff;border-color:var(--accent)}
.console button.btn-primary:hover{background:var(--accent-dark);border-color:var(--accent-dark)}
.console button.btn-danger{background:#fff7f7;color:var(--danger);border-color:#b45e5e}
.console button.btn-danger:hover{background:#fbe5e5}
.console button:disabled{opacity:.55;cursor:not-allowed}
.console .review-panel button{margin:8px 8px 6px 0}
.console .audit-feedback:not(:empty){padding:10px 12px;margin-top:12px;border-left:3px solid var(--accent);background:#eff7f8;overflow-wrap:anywhere}
.console progress{accent-color:var(--accent);height:12px;margin-top:14px}
.console .snapshot-strip{display:flex;flex-wrap:wrap;gap:10px 24px;font-size:12px;color:var(--muted);padding:10px 2px 2px}
.console .snapshot-strip b{color:#354b5c}
.console h2{font-size:18px;letter-spacing:-.2px;color:#1e3a4c;margin:22px 0 12px}
.console h3{font-size:16px;color:#1e3a4c}.console h4{font-size:14px}
.console .metrics{grid-template-columns:repeat(auto-fit,minmax(112px,1fr));gap:10px;margin:0 0 12px}
.console .metric{border:1px solid var(--line);border-top:3px solid #6c8ba0;padding:13px 14px;border-radius:7px}
.console .metric.ok{border-top-color:#20845a}.console .metric.warn{border-top-color:#bd820d}.console .metric.bad{border-top-color:#ba4844}
.console .metric small{font-size:12px;font-weight:600;color:#526574}.console .metric strong{font-size:25px;font-weight:700;margin-top:7px}
.console .metric strong a{color:inherit}.console .metric strong a:hover{text-decoration:underline}
.console .audit-summary{margin:0 0 18px;font-size:13px;color:#536777}
.console .table-card{padding:0;overflow:hidden}.console .table-controls{display:flex;align-items:center;flex-wrap:wrap;gap:10px;padding:14px 18px;border-bottom:1px solid var(--line)}
.console .table-controls input{flex:1 1 240px;max-width:420px}.console .table-controls select{flex:0 1 190px}
.console .table-controls .table-count{margin-left:auto;color:var(--muted);font-size:12px}
.console .table-card .table-wrap{border:0;overflow:auto}
.console table{font-size:13px;line-height:1.45}
.console th{background:#f1f5f7;color:#516675;font-weight:650;border-bottom:1px solid var(--line);padding:11px 15px;white-space:nowrap}
.console td{padding:12px 15px;border-bottom-color:#e4e9ed}
.console tr:hover td{background:#f7fafb}
.console td.num a{font-weight:650}
.console .badge{border-radius:4px;padding:3px 7px;font-size:11px}
.console #findings-browser{display:block;padding:0;overflow:hidden;margin-bottom:18px}
.console .finding-tabs{display:flex;flex-wrap:wrap;gap:8px;padding:14px 18px;border-bottom:1px solid var(--line)}
.console .finding-tabs button{display:flex;gap:7px;align-items:center;font-weight:600}
.console .finding-tabs button span{border-radius:10px;background:#e5edf0;padding:1px 6px;font-size:11px;color:#415564}
.console .finding-tabs button[aria-pressed="true"]{background:var(--accent-soft);border-color:var(--accent);color:var(--accent-dark)}
.console .finding-pagination{display:flex;justify-content:flex-end;align-items:center;gap:12px;padding:12px 18px;border-top:1px solid var(--line);color:var(--muted)}
.console .finding-path{display:block;max-width:380px;overflow-wrap:anywhere;font-size:12px}
.console .report-actions{display:flex;align-items:center;justify-content:flex-end;gap:12px;margin:10px 0 12px}
.console #ui-language{min-width:98px;max-width:120px}
.console #pdf-status{font-size:12px;color:var(--muted)}.console details.index{padding:13px 16px;margin:0;box-shadow:none}.console details.index ul{padding-left:18px;margin-bottom:0}.console details.index li{margin:6px 0}
.console details.resource{padding:13px 14px;border-radius:5px;background:#fafcfd}
.console details.resource[open]{background:#fff;border-color:#8bb8c0}
.console details.resource summary{gap:12px}
.console details.resource summary small{margin-top:5px}
.console .review-panel{margin:10px 0 0;border-top:1px solid var(--line);padding-top:12px}
.console .review-panel pre,.console .result{border-radius:5px;padding:12px;font-size:12px;line-height:1.5}
.console .diffgrid{gap:10px}
.console .diffgrid .before{border:1px solid #eac2bd;background:#fff1ee;color:#842d28}
.console .diffgrid .after{border:1px solid #bbddce;background:#edf8f1;color:#155e43}
.console .review-panel details{margin:10px 0}.console .review-panel summary{cursor:pointer;font-weight:600}
.console .result:empty{display:none}
.console footer{margin:24px 0 0}
.console.sidebar-collapsed .console-shell{grid-template-columns:minmax(0,1fr)!important}
.console.sidebar-collapsed .sidebar{display:none}
.console [id]{scroll-margin-top:calc(var(--header-height) + 12px)}
@media(max-width:900px){.console .console-topbar{padding:10px 16px;flex-wrap:wrap}.console .console-shell{grid-template-columns:180px minmax(0,1fr)}.console .sidebar{position:static;height:auto;min-height:100%}.console .workspace{padding:20px 16px}.console .profile-switch select{max-width:180px}.console .metrics{grid-template-columns:repeat(auto-fit,minmax(120px,1fr))}}
@media(max-width:650px){.console .console-topbar{position:relative;align-items:flex-start}.console .profile-switch{justify-content:flex-start;width:100%}.console .console-shell{display:block}.console .sidebar{height:auto;position:static;padding:8px 12px;border-bottom:1px solid var(--line);border-right:0}.console .side-title,.console .sidebar-separator,.console .side-context{display:none}.console .side-nav{grid-template-columns:repeat(2,minmax(0,1fr));gap:4px}.console .side-nav a{min-height:35px;padding:7px 9px;font-size:12px}.console .workspace{padding:16px 12px}.console .page-title{font-size:23px}.console .panel-heading,.console .panel-body{padding:14px}.console .field-actions{width:100%}.console .field-actions button{width:100%}.console .table-controls .table-count{margin-left:0}.console [id]{scroll-margin-top:10px}}
@media print{.console .console-topbar,.console .sidebar,.console .control-panel,.console .table-controls,.console button{display:none!important}.console .console-shell{display:block}.console .workspace{padding:0}.console .card{box-shadow:none}.console .metrics{grid-template-columns:repeat(5,1fr)}}
"""

CONSOLE_CSS += """
.console .threeway-grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px;margin:14px 0}
.console .threeway-col{border:1px solid #d5d9d9;border-radius:6px;padding:10px;min-width:0}
.console .threeway-col h4{margin:0 0 8px}
.console .threeway-col pre{white-space:pre-wrap;overflow-wrap:anywhere;max-height:360px;overflow:auto}
.console .source-actions{display:flex;flex-wrap:wrap;gap:8px;margin:14px 0}
.console #source-root{min-width:220px;width:100%}
@media(max-width:1000px){.console .threeway-grid{grid-template-columns:1fr}}
"""

CONSOLE_CSS += """
.console #source-catalog{margin-top:14px}
.console #source-catalog .table-wrap{overflow:auto}
.console #source-catalog td{vertical-align:top;overflow-wrap:anywhere}
.console #source-catalog .table-controls{padding:10px 0}
.console #source-catalog .source-actions{align-items:center}
.console .source-catalog-detail{border-top:1px solid var(--line);margin-top:12px;padding-top:12px}
.console .source-catalog-detail select{max-width:100%;min-width:0}
.console .source-catalog-detail pre{max-height:420px;overflow:auto;white-space:pre-wrap;overflow-wrap:anywhere}
"""

CONSOLE_CSS += """
.console .audit-toolbar{display:flex;gap:12px;align-items:flex-end;margin-bottom:14px}
.console .audit-search{flex:1 1 auto;min-width:0}
.console .audit-toolbar button{flex:0 0 auto;min-height:38px;white-space:nowrap}
.console .audit-results-disclosure{border:1px solid var(--line);border-radius:6px;overflow:hidden;margin:0;background:#fff}
.console .audit-results-disclosure>summary{display:flex;align-items:center;gap:10px;cursor:pointer;padding:12px 14px;background:#f5f8fa;list-style:none}
.console .audit-results-disclosure>summary::-webkit-details-marker{display:none}
.console .audit-results-disclosure>summary::before{content:'▸';color:#526775;font-size:16px}
.console .audit-results-disclosure[open]>summary::before{content:'▾'}
.console #audit-results-count{margin-left:auto;font-size:12px;text-align:right}
.console .audit-selection-tools{display:flex;align-items:center;justify-content:space-between;gap:12px;padding:8px 14px;border-top:1px solid var(--line);border-bottom:1px solid var(--line)}
.console .audit-selection-tools button{padding:5px 10px;white-space:nowrap}
.console .audit-list-scroll{max-height:280px;overflow-y:auto;overflow-x:hidden;overscroll-behavior:contain}
.console .audit-stack-table{table-layout:fixed;width:100%;border-collapse:separate;border-spacing:0}
.console .audit-checkbox-col{width:46px}.console .audit-status-col{width:230px}
.console .audit-stack-table th{position:sticky;top:0;z-index:1;padding:8px 12px;background:#edf2f5}
.console .audit-stack-table td{padding:8px 12px;vertical-align:middle}
.console .audit-stack-table tr{cursor:pointer}
.console .audit-stack-table tr.is-selected td{background:#e6f3f3}
.console .audit-stack-table tr:hover td{background:#f0f6f7}
.console .audit-stack-table .audit-check-cell{text-align:center;padding:6px}
.console .audit-stack-name{font-weight:600;overflow-wrap:anywhere}
.console .audit-nested{display:inline-block;color:var(--muted);font-size:11px;margin-left:8px}
.console .audit-state-cell .badge{white-space:normal;overflow-wrap:anywhere;max-width:100%}
.console .audit-empty{padding:16px!important;text-align:center;color:var(--muted)}
.console .audit-footer{display:flex;align-items:center;justify-content:space-between;gap:12px;margin-top:14px}
.console .audit-footer button{flex:0 0 auto;min-width:115px}
.console .audit-footer p{margin:0}
.console .sr-only{position:absolute;width:1px;height:1px;padding:0;margin:-1px;overflow:hidden;clip:rect(0,0,0,0);white-space:nowrap;border:0}
@media(max-width:900px){.console .audit-status-col{width:155px}}
@media(max-width:650px){.console .audit-toolbar,.console .audit-footer{flex-wrap:wrap}.console .audit-toolbar .audit-search{flex:1 1 100%}.console .audit-status-col{width:115px}.console .audit-checkbox-col{width:34px}.console .audit-stack-table th,.console .audit-stack-table td{padding:6px}.console .audit-state-cell .badge{font-size:10px}.console .audit-selection-tools{padding:8px;flex-wrap:wrap}.console .audit-footer button{margin-left:auto}}
.console #audit-manual-row{margin-top:12px}
.console #audit-stack-status{margin-bottom:0}
"""

CONSOLE_CSS += """
.console #active-account{font-size:12px;font-variant-numeric:tabular-nums;white-space:nowrap}
.console #source-context{margin-top:8px}
"""

CONSOLE_CSS += """
.console .stack-choice{display:flex;align-items:center;gap:8px;padding:4px;font-size:13px;margin:0;cursor:pointer}
.console input[type="checkbox"]{appearance:auto;accent-color:var(--accent);width:16px;min-width:16px;max-width:16px;height:16px;min-height:16px;max-height:16px;padding:0;margin:0;flex:0 0 16px;vertical-align:middle}
.console .stack-choice input[type="checkbox"]{margin:0}
.scoped-template,.reconcile-property{border-top:1px solid #d8e0e5;padding:16px 0}
.reconcile-property textarea{width:100%;font-family:monospace;padding:10px;margin:8px 0;border:1px solid #aab9c2;border-radius:4px}
.reconcile-property button{margin:6px 8px 6px 0}
.reconcile-property h4{margin:4px 0 10px}
#home-stack-list details{padding:9px;border-bottom:1px solid #e1e7eb}
#batch-feedback label{display:block;margin:12px 0}
#batch-feedback input{display:block;width:100%}
"""
CONSOLE_CSS += """
.pending-decision{display:flex;align-items:flex-start;gap:12px;margin:8px 0 8px 20px}
.pending-decision .stack-choice{flex:0 0 130px;padding:4px}
.pending-decision details{flex:1;min-width:0}
.pending-decision pre{white-space:pre-wrap;overflow-wrap:anywhere}
"""
CONSOLE_CSS += """
.console .diagnostic-type-col{width:28%}
.console .diagnostic-table td{overflow-wrap:anywhere}
.console .diagnostic-output{margin-top:14px;min-width:0}
.console .diagnostic-output details summary{cursor:pointer;color:#146b86;font-weight:600}
.console .diagnostic-output details pre{white-space:pre-wrap;overflow-wrap:anywhere;max-height:350px;overflow:auto}
.console .diagnostic-output td{vertical-align:top}
.console .diagnostic-output .table-wrap{max-width:100%}
.console #diagnostic-message{white-space:pre-line;overflow-wrap:anywhere}
.console #historical-settings{margin:14px 0}
@media(max-width:650px){.console .diagnostic-type-col{width:24%}.console .diagnostic-table .audit-status-col{width:85px}}
"""
CONSOLE_CSS += """
.console .tool-help{margin:0 0 18px;border:1px solid var(--line);background:#fff;border-radius:6px;padding:14px 18px}
.console .tool-help>p{margin:0 0 8px;color:#344d5e}
.console .tool-help summary{font-weight:650;color:#146b86;cursor:pointer}
.console .tool-help dl{display:grid;grid-template-columns:minmax(130px,220px) minmax(0,1fr);gap:10px 16px;margin:14px 0 0;font-size:13px}
.console .tool-help dt{font-weight:650;color:#344d5e}
.console .tool-help dd{margin:0;color:var(--muted)}
.console .source-disclosure>summary{display:flex;align-items:center;gap:10px;padding:16px 20px;cursor:pointer;list-style:none}
.console .source-disclosure>summary::-webkit-details-marker{display:none}
.console .source-disclosure>summary::before{content:'▸';color:var(--muted)}
.console .source-disclosure[open]>summary::before{content:'▾'}
.console .source-disclosure .panel-body{border-top:1px solid var(--line)}
.console #linked-root-label{margin-left:auto;text-align:right;overflow-wrap:anywhere;min-width:0}
.console #source-lock-message{padding:8px 12px;background:#fff4df;border-left:3px solid #bd820d;color:#684900}
@media(max-width:650px){.console .tool-help dl{grid-template-columns:1fr;gap:5px}.console .tool-help dd{margin-bottom:8px}.console .source-disclosure>summary{flex-wrap:wrap}.console #linked-root-label{margin-left:0;width:100%;text-align:left}}
"""
