"""Local, paginated PDF audit snapshot. Never queries AWS or exports property values."""
from html import escape
from io import BytesIO

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, CondPageBreak, TableStyle, LongTable

from .reporting import inventory, counts, stack_status, stack_name, NOTICE
from .i18n import tr, language


def render_pdf(report, meta, lang="en"):
    lang = language(lang)
    t = lambda text: tr(lang, text)
    stream = BytesIO()
    doc = SimpleDocTemplate(stream, pagesize=landscape(A4), leftMargin=35, rightMargin=35,
                            topMargin=36, bottomMargin=40, title=t("CloudFormation drift audit"),
                            author="CFN Drift Manager")
    width = doc.width
    navy, muted, line = [colors.HexColor(v) for v in ("#17354b", "#516675", "#d6dfe5")]
    styles = getSampleStyleSheet()
    title = ParagraphStyle("AuditTitle", parent=styles["Title"], fontName="Helvetica-Bold",
                           fontSize=25, leading=30, textColor=navy, alignment=0, spaceAfter=12)
    heading = ParagraphStyle("AuditHeading", parent=styles["Heading2"], fontSize=15,
                             leading=19, textColor=navy, spaceBefore=16, spaceAfter=8)
    subheading = ParagraphStyle("AuditStack", parent=heading, fontSize=12, leading=15)
    normal = ParagraphStyle("AuditText", parent=styles["BodyText"], fontSize=9, leading=13,
                            textColor=navy, splitLongWords=True)
    cell = ParagraphStyle("AuditCell", parent=normal, fontSize=8.5, leading=11)
    headcell = ParagraphStyle("AuditTableHead", parent=cell, fontName="Helvetica-Bold", textColor=navy)
    small = ParagraphStyle("AuditSmall", parent=normal, fontSize=8, textColor=muted)
    def p(value, style=normal):
        # Paragraph supports markup, so escape all report data.
        return Paragraph(escape(str(value)).replace("\n", "<br/>"), style)
    def table(rows, fractions):
        result = LongTable(rows, colWidths=[width*f for f in fractions], repeatRows=1, splitInRow=1)
        result.setStyle(TableStyle([
            ("BACKGROUND", (0,0), (-1,0), colors.HexColor("#eaf0f4")),
            ("ROWBACKGROUNDS", (0,1), (-1,-1), [colors.white, colors.HexColor("#f7fafb")]),
            ("VALIGN", (0,0), (-1,-1), "TOP"),
            ("LINEBELOW", (0,0), (-1,0), .7, line),
            ("LINEBELOW", (0,1), (-1,-1), .35, line),
            ("TOPPADDING", (0,0), (-1,-1), 7),
            ("BOTTOMPADDING", (0,0), (-1,-1), 7),
            ("LEFTPADDING", (0,0), (-1,-1), 7),
            ("RIGHTPADDING", (0,0), (-1,-1), 7),
        ]))
        return result
    c = inventory(report)
    story = [p(t("CloudFormation drift audit"), title),
             p(t("Complete audit snapshot"), small), Spacer(1, 8)]
    for label, key in (("Profile","profile"),("Region","region"),("Scope","scope"),("Generated (UTC)","generated_at")):
        value = meta.get(key, "")
        if key == "scope" and value in ("No audit yet","All non-deleted stacks in selected region"):
            value = t(value)
        story.append(p(f"{t(label)}: {value}"))
    story.append(p(t("Executive summary"),heading))
    metric_labels = ["Stacks","Resources","In sync","Drifted / Modified","Deleted","Other","Stack errors"]
    keys = ["stacks","total","in_sync","modified","deleted","other","stack_errors"]
    story.append(table([[p(t(x),headcell) for x in metric_labels],[p(c[key]) for key in keys]], [1/7]*7))
    story.append(Spacer(1,8))
    story.append(p(t(NOTICE),small))
    story.append(p(t("Stack overview"),heading))
    rows = [[p(t(x),headcell) for x in ("Stack","Status",*metric_labels[1:-1])]]
    for entry in report:
        sc = counts(entry.get("resources",[]))
        rows.append([p(stack_name(entry["stack"]),cell),p(stack_status(entry),cell)] +
                    [p(sc[key],cell) for key in ("total","in_sync","modified","deleted","other")])
    if not report:
        rows.append([p(t("No stacks were returned. No compliance conclusion can be made."),cell),*[p("—",cell)]*6])
    story.append(table(rows,[.34,.16,.10,.10,.12,.09,.09]))
    story.append(CondPageBreak(125))
    story.append(p(t("Resource inventory"),heading))
    for entry in report:
        story.append(CondPageBreak(105))
        story.append(p(f'{stack_name(entry["stack"])} · {stack_status(entry)}',subheading))
        if entry.get("error"):
            story.append(p(f'{t("Audit error")}: {entry["error"]}'))
        local = entry.get("local_source")
        if local:
            story.append(p(f'{t("Local comparison")}: {t(local["status"])} · {local.get("path","")}'))
            if local["status"] == "matched":
                local_rows = [[p(t(x),headcell) for x in ("Logical ID","Local comparison","AWS drift status","Changed template paths")]]
                for row in local["resources"]:
                    local_rows.append([p(row["logical_id"],cell),p(t(row["status"]),cell),p(row["aws_status"],cell),p("; ".join(row["paths"]) or "—",cell)])
                story.append(table(local_rows,[.27,.20,.18,.35]))
                if local.get("section_paths"):
                    story.append(p(t("Template section changes")+": "+"; ".join(local["section_paths"]),small))
            elif local.get("candidates"):
                story.append(p("; ".join(local["candidates"]),small))
        resources = entry.get("resources",[])
        if not resources:
            story.append(p(t("No resources inventoried."),small))
            continue
        rows = [[p(t("Resource identifiers") + " - " + stack_name(entry["stack"]),headcell),
                 *[p(t(x),headcell) for x in ("Resource type","Status","Reported differences")]]]
        for r in resources:
            ident = r["logical_id"] + ("\n"+r["physical_id"] if r.get("physical_id") else "")
            differences = "\n".join(f'{d.get("kind","")}: {d.get("path","")}' for d in r.get("differences",[]))
            rows.append([p(ident,cell),p(r["type"],cell),p(r["status"],cell),p(differences or "—",cell)])
        story.append(table(rows,[.30,.22,.14,.34]))
    if meta.get("local_source"):
        for key,label in (("unmatched_templates","Local templates without a stack-name match"),("unresolved_templates","Other or unresolved local candidates")):
            if key in meta["local_source"]:
                story.append(p(t(label),heading))
                for name in meta["local_source"][key]:
                    story.append(p(name,small))
    def footer(canvas, document):
        canvas.setStrokeColor(line)
        canvas.line(35,29,landscape(A4)[0]-35,29)
        canvas.setFont("Helvetica",8)
        canvas.setFillColor(muted)
        canvas.drawString(35,17,"CFN Drift Manager")
        canvas.drawRightString(landscape(A4)[0]-35,17,f'{t("Page")} {document.page}')
    doc.build(story,onFirstPage=footer,onLaterPages=footer)
    return stream.getvalue()
