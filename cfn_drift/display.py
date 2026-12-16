"""Read-only terminal views for CloudFormation drift audit reports."""
from collections import Counter
import os
import re
import shutil
import subprocess
import sys
import textwrap

STATUS_COLORS = {"IN_SYNC": "32", "MODIFIED": "33", "DELETED": "31",
                 "ERROR": "31", "NOT_CHECKED": "90", "UNKNOWN": "35",
                 "UNSUPPORTED": "90"}
CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]")


def clean(value):
    """Do not interpret AWS resource strings as terminal control sequences."""
    return CONTROL.sub(" ", str(value))


def rows(report):
    for stack in report:
        if "error" in stack:
            yield {"stack": stack["stack"], "logical_id": "(audit error)",
                   "type": "-", "status": "ERROR", "differences": [],
                   "error": stack["error"]}
        for resource in stack.get("resources", []):
            yield {"stack": stack["stack"], **resource}


def filter_rows(items, drift_only=False, search="", stack=None):
    query = search.casefold().strip()
    return [r for r in items
            if (not drift_only or r["status"] != "IN_SYNC")
            and (stack is None or r["stack"] == stack)
            and (not query or query in " ".join(map(str, (
                r["stack"], r["logical_id"], r["type"], r["status"],
                " ".join(str(p.get("path", "")) for p in r["differences"])
            ))).casefold())]


def summary(items):
    counts = Counter(r["status"] for r in items)
    total = len(items) - counts["ERROR"]
    return {"total": total, "in_sync": counts["IN_SYNC"],
            "modified": counts["MODIFIED"], "deleted": counts["DELETED"],
            "other": total-counts["IN_SYNC"]-counts["MODIFIED"]-counts["DELETED"],
            "errors": counts["ERROR"]}


def summary_text(items):
    s = summary(items)
    return (f"Resources: {s['total']}  |  In sync: {s['in_sync']}  |  "
            f"Modified: {s['modified']}  |  Deleted: {s['deleted']}  |  Other: {s['other']}  |  Errors: {s['errors']}")


def paint(text, code, color):
    return f"\033[{code}m{text}\033[0m" if color else text


def table(report, profile, region, *, width=100, color=False, drift_only=False):
    """Render a readable wrapped table; no information is lost to ellipsis."""
    items = list(rows(report))
    width = max(44, width)
    out = [paint("CFN DRIFT MANAGER  /  STACK AUDIT", "1;36", color),
           f"Profile: {clean(profile or 'default credential chain')}  |  Region: {clean(region)}",
           summary_text(items), ""]
    status_width = 13
    if width < 76:
        # Narrow terminals use a stacked record layout rather than truncation.
        for group in report:
            subset = filter_rows(items, drift_only, stack=group["stack"])
            out.append(paint(clean(group["stack"]), "1;36", color))
            for r in subset:
                out.append(f"  {paint(clean(r['status']), STATUS_COLORS.get(r['status'], '35'), color)}  {clean(r['logical_id'])}")
                out.append(f"    {clean(r['type'])}")
                for p in r["differences"]:
                    out.append(f"    {clean(p.get('kind'))}: {clean(p.get('path'))}")
                if r.get("error"):
                    out.append(f"    {clean(r['error'])}")
            if not subset:
                out.append("  No matching resources.")
            out.append("")
        return "\n".join(out)
    logical_width = max(22, int((width - 27)*0.54))
    type_width = max(19, width - logical_width - status_width - 12)
    for group in report:
        stack = group["stack"]
        all_rows = filter_rows(items, stack=stack)
        subset = filter_rows(items, drift_only, stack=stack)
        out.extend([paint(clean(stack), "1;36", color), summary_text(all_rows)])
        out.append(f"{'LOGICAL RESOURCE ID':<{logical_width}}  {'TYPE':<{type_width}}  {'STATUS':<{status_width}}  DIFFS")
        out.append("─" * min(width, logical_width+type_width+status_width+11))
        for r in subset:
            logical = textwrap.wrap(clean(r["logical_id"]), logical_width) or [""]
            typ = textwrap.wrap(clean(r["type"]), type_width) or [""]
            status = paint(f"{clean(r['status']):<{status_width}}", STATUS_COLORS.get(r["status"], "35"), color)
            for i in range(max(len(logical),len(typ))):
                out.append(f"{logical[i] if i<len(logical) else '':<{logical_width}}  {typ[i] if i<len(typ) else '':<{type_width}}  "
                           + (f"{status}  {len(r['differences']):>5}" if i == 0 else ""))
            for p in r["differences"]:
                line = f"    {clean(p.get('kind'))}: {clean(p.get('path'))}"
                out.extend(textwrap.wrap(line, width, subsequent_indent="      ", replace_whitespace=False))
            if r.get("error"):
                out.extend(textwrap.wrap("    "+clean(r["error"]), width))
        if not subset:
            out.append("No matching resources.")
        out.append("")
    if not report:
        out.append("No stacks found.")
    out.append("Other includes unchecked, unsupported and unknown resources.")
    return "\n".join(out)


def interactive(report, profile, region, drift_only=False):
    """Browse the in-memory report. No AWS API calls are made by this view."""
    import curses

    items = list(rows(report))
    stacks = [None] + list(dict.fromkeys(r["stack"] for r in items))
    def run(screen):
        try:
            curses.curs_set(0)
        except curses.error:
            pass
        colors = {}
        if curses.has_colors():
            curses.start_color()
            try:
                curses.use_default_colors()
                bg = -1
            except curses.error:
                bg = curses.COLOR_BLACK
            for idx,(status,fg) in enumerate((
                ("IN_SYNC",curses.COLOR_GREEN),("MODIFIED",curses.COLOR_YELLOW),
                ("DELETED",curses.COLOR_RED),("ERROR",curses.COLOR_RED),
                ("UNKNOWN",curses.COLOR_MAGENTA),("NOT_CHECKED",curses.COLOR_CYAN),
                ("UNSUPPORTED",curses.COLOR_CYAN)),1):
                try:
                    curses.init_pair(idx,fg,bg)
                    colors[status] = curses.color_pair(idx)
                except curses.error:
                    pass
        selected = offset = stack_idx = detail_offset = 0
        search = ""
        only = drift_only
        detail = False

        def put(y,x,value,style=0):
            h,w=screen.getmaxyx()
            if 0<=y<h and 0<=x<w-1:
                try:
                    screen.addnstr(y,x,clean(value),max(0,w-x-1),style)
                except curses.error:
                    pass

        while True:
            screen.erase()
            h,w=screen.getmaxyx()
            visible=filter_rows(items,only,search,stacks[stack_idx])
            selected=max(0,min(selected,len(visible)-1))
            page=max(1,h-7)
            offset=max(0,min(offset,selected))
            if selected>=offset+page:
                offset=selected-page+1
            put(0,0,"CFN DRIFT MANAGER / AUDIT EXPLORER",curses.A_BOLD)
            put(1,0,f"Profile: {profile or 'default'} | Region: {region}")
            put(2,0,summary_text(items))
            put(3,0,f"Stack: {stacks[stack_idx] or 'All'} | {'Drift only' if only else 'All states'} | Search: {search or '-'}")
            if detail and visible:
                r=visible[selected]
                detail_lines=[r["logical_id"],r["type"],"Stack: "+r["stack"],"Status: "+r["status"],""]
                detail_lines += [f"{p.get('kind')}: {p.get('path')}" for p in r["differences"]] or ["No reported property differences."]
                if r.get("error"):
                    detail_lines.append(r["error"])
                wrapped=[line for value in detail_lines for line in textwrap.wrap(clean(value),max(10,w-2)) or [""]]
                detail_offset=max(0,min(detail_offset,max(0,len(wrapped)-page)))
                for i,line in enumerate(wrapped[detail_offset:detail_offset+page]):
                    put(5+i,1,line,colors.get(r["status"],0) if line.startswith("Status:") else 0)
                put(h-1,0,"Esc/Enter: back | Up/Down: scroll | Q: quit")
            else:
                detail=False
                put(4,0,"STATUS        LOGICAL RESOURCE ID                         TYPE / DIFFS",curses.A_BOLD)
                for i,r in enumerate(visible[offset:offset+page]):
                    pos=offset+i
                    style=curses.A_REVERSE if pos==selected else 0
                    detail_text=f"{r['logical_id']}  ·  {r['type']}  ·  {len(r['differences'])}"
                    put(5+i,0,f"{r['status']:<13} {detail_text}",style|colors.get(r["status"],0))
                if not visible:
                    put(5,0,"No matching resources")
                put(h-2,0,f"Showing {len(visible)} of {len(items)} | Enter opens full resource details")
                put(h-1,0,"↑↓/PgUp/PgDn: move | D: drift only | S: stack | /: search | C: clear | Q: quit")
            screen.refresh()
            key=screen.getch()
            if key in (ord("q"),ord("Q")):
                return
            if detail:
                if key in (27,10,13,curses.KEY_ENTER):
                    detail=False; detail_offset=0
                elif key==curses.KEY_UP:
                    detail_offset-=1
                elif key==curses.KEY_DOWN:
                    detail_offset+=1
                elif key==curses.KEY_PPAGE:
                    detail_offset-=page
                elif key==curses.KEY_NPAGE:
                    detail_offset+=page
                continue
            if key in (curses.KEY_UP,ord("k")): selected-=1
            elif key in (curses.KEY_DOWN,ord("j")): selected+=1
            elif key==curses.KEY_PPAGE: selected-=page
            elif key==curses.KEY_NPAGE: selected+=page
            elif key==curses.KEY_HOME: selected=0
            elif key==curses.KEY_END: selected=len(visible)-1
            elif key in (10,13,curses.KEY_ENTER) and visible: detail=True; detail_offset=0
            elif key in (ord("d"),ord("D")): only=not only; selected=offset=0
            elif key in (ord("s"),ord("S")): stack_idx=(stack_idx+1)%len(stacks); selected=offset=0
            elif key in (ord("c"),ord("C")): search=""; selected=offset=0
            elif key==ord("/"):
                try:
                    curses.echo()
                    curses.curs_set(1)
                    screen.move(h-1,0); screen.clrtoeol(); screen.addstr(h-1,0,"Search: ")
                    search=screen.getstr(h-1,8,max(1,w-10)).decode("utf-8",errors="replace")
                except curses.error:
                    pass
                finally:
                    curses.noecho()
                    try: curses.curs_set(0)
                    except curses.error: pass
                selected=offset=0
    curses.wrapper(run)


def show_audit(report, args):
    tty=sys.stdout.isatty()
    if args.interactive:
        if not tty or not sys.stdin.isatty() or os.environ.get("TERM") in (None,"dumb"):
            raise ValueError("--interactive requires an interactive terminal")
        try:
            import curses
        except ImportError as exc:
            raise ValueError("Interactive view requires Python curses; use --pager or --format table") from exc
        try:
            interactive(report,args.profile,args.region,args.drift_only)
        except curses.error as exc:
            raise ValueError("Terminal cannot start interactive view; use --pager or --format table") from exc
        return
    color=tty and "NO_COLOR" not in os.environ and os.environ.get("TERM") not in (None,"dumb")
    output=table(report,args.profile,args.region,width=shutil.get_terminal_size((100,24)).columns,
                 color=color,drift_only=args.drift_only)
    if args.pager and tty and shutil.which("less"):
        subprocess.run(["less","-R","-F","-X"],input=output+"\n",text=True,check=False)
    else:
        print(output)
