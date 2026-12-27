#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Static site builder for the SymC++ homepage (symc3page).

Reads page fragments from content/<lang>/, shared strings from i18n/<lang>.json
and the Project plan from plan/symcpp-module-plan.xml, then writes static HTML:
Chinese pages at the repository root, other languages under their language code
(en/).  Python 3 standard library only; nothing needs to be installed.

Usage:  python3 tools/build.py
"""
import json
import os
import re
import sys
import xml.etree.ElementTree as ET
from datetime import date, timedelta
from html import escape

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLAN_XML = os.path.join(ROOT, "plan", "symcpp-module-plan.xml")
REPO_URL = "https://github.com/Cream-CN/symcpp"

# 语言表：第一项是默认语言（写在仓库根目录），其余写在 <out>/ 子目录。
# 新增语言时：复制 i18n/zh-CN.json 与 content/zh-CN/，翻译后在下面加一行。
LANGS = [
    {"code": "zh-CN", "out": "", "root": ""},
    {"code": "en", "out": "en", "root": "../"},
]
PAGES = ["index", "features", "download", "docs", "roadmap", "plan", "development"]
NAV_ORDER = ["index", "features", "download", "docs", "roadmap", "plan", "development"]

NS = {"m": "http://schemas.microsoft.com/project"}
CJK_RE = re.compile(r"[\u3400-\u9fff\uf900-\ufaff]")


# ---------------------------------------------------------------------------
# 读取输入
# ---------------------------------------------------------------------------

def load_i18n(code):
    with open(os.path.join(ROOT, "i18n", code + ".json"), "r", encoding="utf-8") as fh:
        return json.load(fh)


def read_fragment(code, name):
    path = os.path.join(ROOT, "content", code, name + ".html")
    with open(path, "r", encoding="utf-8") as fh:
        return fh.read().strip("\n")


def _child_text(node, tag):
    v = node.findtext("m:" + tag, namespaces=NS)
    return v if v is not None else ""


def _parse_date(s):
    y, m, d = s[:10].split("-")
    return date(int(y), int(m), int(d))


def _parse_duration_hours(s):
    m = re.match(r"PT(\d+)H(\d+)M(\d+)S", s or "")
    if not m:
        return 0
    return int(m.group(1)) + int(m.group(2)) / 60.0 + int(m.group(3)) / 3600.0


def load_plan():
    root = ET.parse(PLAN_XML).getroot()
    minutes_per_day = int(_child_text(root, "MinutesPerDay") or "480")
    hours_per_day = minutes_per_day / 60.0

    resources = {}
    for r in root.findall("m:Resources/m:Resource", NS):
        resources[_child_text(r, "UID")] = _child_text(r, "Name")

    res_by_task = {}
    for a in root.findall("m:Assignments/m:Assignment", NS):
        ruid = _child_text(a, "ResourceUID")
        name = resources.get(ruid, "")
        if name:
            res_by_task[_child_text(a, "TaskUID")] = name

    tasks = []
    by_uid = {}
    for t in root.findall("m:Tasks/m:Task", NS):
        t_uid = _child_text(t, "UID")
        if _child_text(t, "IsNull") == "1":
            continue
        preds = []
        for pl in t.findall("m:PredecessorLinks/m:PredecessorLink", NS):
            preds.append(_child_text(pl, "PredecessorUID"))
        task = {
            "uid": t_uid,
            "id": int(_child_text(t, "ID") or "0"),
            "name": _child_text(t, "Name"),
            "wbs": _child_text(t, "OutlineNumber"),
            "level": int(_child_text(t, "OutlineLevel") or "1"),
            "start": _parse_date(_child_text(t, "Start")),
            "finish": _parse_date(_child_text(t, "Finish")),
            "hours": _parse_duration_hours(_child_text(t, "Duration")),
            "milestone": _child_text(t, "Milestone") == "1",
            "summary": _child_text(t, "Summary") == "1",
            "notes": _child_text(t, "Notes"),
            "pred_uids": preds,
            "resource": res_by_task.get(t_uid, ""),
        }
        task["days"] = int(round(task["hours"] / hours_per_day))
        tasks.append(task)
        by_uid[t_uid] = task

    for task in tasks:
        task["pred_wbs"] = [by_uid[u]["wbs"] for u in task["pred_uids"] if u in by_uid]

    tasks.sort(key=lambda x: x["id"])
    phases = [t for t in tasks if t["level"] == 1]
    for p in phases:
        p["children"] = [t for t in tasks if t["level"] == 2 and t["wbs"].split(".")[0] == p["wbs"]]

    leaf = [t for t in tasks if t["level"] == 2]
    milestones = [t for t in leaf if t["milestone"]]
    roles = sorted({t["resource"] for t in leaf if t["resource"] and t["resource"] not in ("未分配", "Unassigned")})

    start = min(t["start"] for t in phases)
    finish = max(t["finish"] for t in phases)
    workdays = 0
    d = start
    while d <= finish:
        if d.weekday() < 5:
            workdays += 1
        d += timedelta(days=1)

    return {
        "phases": phases,
        "leaf": leaf,
        "milestones": milestones,
        "counts": {
            "phases": len(phases),
            "tasks": len(leaf),
            "milestones": len(milestones),
            "roles": len(roles),
            "workdays": workdays,
        },
        "start": start,
        "finish": finish,
    }


# ---------------------------------------------------------------------------
# 计划页：任务列表 + 进程图（SVG 甘特图）
# ---------------------------------------------------------------------------

def tr_name(tr, name):
    return tr.get("plan_names", {}).get(name, name)


def _fmt_days(plan, n):
    return plan["days"].format(n=n)


def _pred_text(task, plan):
    if task["pred_wbs"]:
        return ", ".join(task["pred_wbs"])
    return plan["none"]


def build_gantt(svg_plan, tr, title):
    SVG_W = 960
    LEFT = 252
    RIGHT = 8
    tl_w = SVG_W - LEFT - RIGHT
    axis_start = date(svg_plan["start"].year, svg_plan["start"].month, 1)
    ny, nm = svg_plan["finish"].year, svg_plan["finish"].month
    axis_end = date(ny + (1 if nm == 12 else 0), 1 if nm == 12 else nm + 1, 1)
    total_days = (axis_end - axis_start).days
    scale = float(tl_w) / total_days
    HEADER = 32
    TOP = HEADER + 2
    plan_txt = tr["plan"]
    names = tr.get("plan_names", {})

    def x_of(d):
        return LEFT + (d - axis_start).days * scale

    def est_w(s, cjk=9.8, ascii_w=5.6):
        return sum(cjk if ord(ch) > 0x2E7F else ascii_w for ch in s)

    def fit(s, limit, cjk=9.8, ascii_w=5.6):
        if est_w(s, cjk, ascii_w) <= limit:
            return s
        while s and est_w(s + "…", cjk, ascii_w) > limit:
            s = s[:-1]
        return s + "…"

    # 行高
    PHASE_H = 18
    LEAF_H = 12
    y_end = TOP
    for p in svg_plan["phases"]:
        y_end += PHASE_H + LEAF_H * len(p["children"])
    total_h = y_end + 4

    out = []
    out.append('<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" aria-label="{label}">'.format(
        w=SVG_W, h=total_h, label=escape(title, quote=True)))
    out.append('<title>%s</title>' % escape(title, quote=False))
    # 年份浅色底纹（偶数年），只是方便看年份
    for yr in range(axis_start.year, axis_end.year):
        if yr % 2 == 0:
            x1 = x_of(date(yr, 1, 1))
            x2 = x_of(date(yr + 1, 1, 1))
            out.append('<rect x="%.1f" y="%d" width="%.1f" height="%d" fill="#f7faf5"/>' % (
                x1, HEADER, x2 - x1, total_h - HEADER))
    # 表头底色
    out.append('<rect x="0" y="0" width="%d" height="%d" fill="#eef3ea"/>' % (SVG_W, HEADER))
    # 竖线网格 + 月份/年份刻度
    d = axis_start
    while d < axis_end:
        x = x_of(d)
        is_jan = d.month == 1
        is_q = d.month in (1, 4, 7, 10)
        cls = "gridy" if is_jan else ("gridq" if is_q else "grid")
        out.append('<line class="%s" x1="%.1f" y1="%d" x2="%.1f" y2="%d"/>' % (cls, x, HEADER, x, total_h))
        # 月份数字
        nx = date(d.year + (1 if d.month == 12 else 0), 1 if d.month == 12 else d.month + 1, 1)
        cx = (x + x_of(nx)) / 2.0
        out.append('<text class="mo" x="%.1f" y="%d" text-anchor="middle">%d</text>' % (cx, 26, d.month))
        d = nx
    # 年份标签与年边界
    for yr in range(axis_start.year, axis_end.year):
        ys = max(axis_start, date(yr, 1, 1))
        ye = min(axis_end, date(yr + 1, 1, 1))
        cx = (x_of(ys) + x_of(ye)) / 2.0
        out.append('<text class="yr" x="%.1f" y="13" text-anchor="middle">%d</text>' % (cx, yr))
    out.append('<line class="gridy" x1="%d" y1="%d" x2="%d" y2="%d"/>' % (LEFT, HEADER, LEFT, total_h))
    out.append('<line x1="0" y1="%d" x2="%d" y2="%d" stroke="#3B5526" stroke-width="1.5"/>' % (HEADER, SVG_W, HEADER))

    y = TOP
    for p in svg_plan["phases"]:
        pname = names.get(p["name"], p["name"])
        px1 = x_of(p["start"])
        px2 = x_of(p["finish"] + timedelta(days=1))
        out.append('<g class="row phase">')
        out.append('<rect x="0" y="%d" width="%d" height="%d" fill="#eef3ea" fill-opacity="0.88"/>' % (y, SVG_W, PHASE_H))
        out.append('<title>%s\n%s → %s</title>' % (escape(pname, quote=False), p["start"].isoformat(), p["finish"].isoformat()))
        out.append('<text class="rowlabel" x="%d" y="%d" text-anchor="end">%s</text>' % (
            LEFT - 6, y + 12, escape(fit(pname, LEFT - 16, 10.6, 6.3))))
        # 阶段汇总：深色横线 + 两端向下的三角
        out.append('<line class="sum" x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f"/>' % (px1, y + 8, px2, y + 8))
        out.append('<polygon class="tri" points="%.1f,%.1f %.1f,%.1f %.1f,%.1f"/>' % (px1 - 4, y + 8, px1 + 4, y + 8, px1, y + 13))
        out.append('<polygon class="tri" points="%.1f,%.1f %.1f,%.1f %.1f,%.1f"/>' % (px2 - 4, y + 8, px2 + 4, y + 8, px2, y + 13))
        out.append('</g>')
        y += PHASE_H
        for t in p["children"]:
            tname = names.get(t["name"], t["name"])
            label = fit(t["wbs"] + " " + tname, LEFT - 14)
            tooltip = "%s %s\n%s → %s" % (t["wbs"], tname, t["start"].isoformat(), t["finish"].isoformat())
            out.append('<g class="row leaf%s">' % (" mile" if t["milestone"] else ""))
            out.append('<title>%s</title>' % escape(tooltip, quote=False))
            out.append('<text class="rowlabel" x="%d" y="%d" text-anchor="end">%s</text>' % (
                LEFT - 6, y + 9, escape(label)))
            if t["milestone"]:
                cx = x_of(t["start"]) + scale * 0.5
                cy = y + 6
                out.append('<polygon class="ms" points="%.1f,%.1f %.1f,%.1f %.1f,%.1f %.1f,%.1f"/>' % (
                    cx, cy - 3.6, cx + 3.6, cy, cx, cy + 3.6, cx - 3.6, cy))
            else:
                bx = x_of(t["start"])
                bw = max(2.0, (t["finish"] + timedelta(days=1) - t["start"]).days * scale)
                out.append('<rect class="bar" x="%.1f" y="%.1f" width="%.1f" height="7"/>' % (bx, y + 2.5, bw))
            out.append('</g>')
            y += LEAF_H
        out.append('<line x1="0" y1="%d" x2="%d" y2="%d" stroke="#d5d5d5" stroke-width="1"/>' % (y, SVG_W, y))
    out.append('</svg>')
    return "\n".join(out)


def build_plan_body(plan, tr, root):
    txt = tr["plan"]
    names = tr.get("plan_names", {})
    notes_en = tr.get("plan_phase_notes", {})
    counts = plan["counts"]
    parts = []

    parts.append(txt["intro"].format(root=root))

    # 总体进度
    parts.append("<h2>%s</h2>" % escape(txt["summary_h2"]))
    parts.append('<p class="note">%s</p>' % txt["summary_note"])
    st = txt["stats"]
    parts.append('<table class="plan-stats">')
    parts.append("<tr><th>%s</th><td class=\"date\">%s</td><th>%s</th><td class=\"date\">%s</td></tr>" % (
        st["start"], plan["start"].isoformat(), st["finish"], plan["finish"].isoformat()))
    parts.append("<tr><th>%s</th><td>%s</td><th>%s</th><td>%d</td></tr>" % (
        st["duration"], _fmt_days(txt, counts["workdays"]), st["roles"], counts["roles"]))
    parts.append("<tr><th>%s</th><td>%s</td><th>%s</th><td>%d</td></tr>" % (
        st["tasks"], txt["tasks_value"].format(tasks=counts["tasks"], milestones=counts["milestones"]),
        st["phases"], counts["phases"]))
    parts.append("</table>")

    # 里程碑一览
    parts.append("<h3>%s</h3>" % escape(txt["milestones_h3"]))
    parts.append('<table class="plan-ms">')
    parts.append('<tr><th style="width:12%%">%s</th><th>%s</th><th style="width:26%%">%s</th></tr>' % (
        txt["col"]["wbs"], txt["ms_col"]["name"], txt["ms_col"]["date"]))
    for m in plan["milestones"]:
        parts.append("<tr><td>%s</td><td>%s</td><td class=\"date\">%s</td></tr>" % (
            m["wbs"], escape(names.get(m["name"], m["name"])), m["finish"].isoformat()))
    parts.append("</table>")

    # 进程图
    parts.append("<h3>%s</h3>" % escape(txt["gantt_h3"]))
    parts.append('<p class="note">%s</p>' % txt["gantt_note"])
    parts.append('<div class="gantt">')
    parts.append(build_gantt(plan, tr, txt["gantt_title"]))
    parts.append("</div>")

    # 任务列表
    parts.append("<h3>%s</h3>" % escape(txt["list_h3"]))
    parts.append('<p class="note">%s</p>' % txt["list_note"].format(
        phases=counts["phases"], tasks=counts["tasks"], milestones=counts["milestones"]))
    c = txt["col"]
    parts.append('<div class="scroll"><table class="plan-table">')
    parts.append('<colgroup><col style="width:46px"><col><col style="width:72px"><col style="width:88px">'
                 '<col style="width:88px"><col style="width:102px"><col style="width:108px"></colgroup>')
    parts.append("<thead><tr><th>%s</th><th>%s</th><th>%s</th><th>%s</th><th>%s</th><th>%s</th><th>%s</th></tr></thead>" % (
        c["wbs"], c["name"], c["duration"], c["start"], c["finish"], c["pred"], c["owner"]))
    parts.append("<tbody>")
    for p in plan["phases"]:
        pname = names.get(p["name"], p["name"])
        note = notes_en.get(p["wbs"], p["notes"]) if notes_en else p["notes"]
        parts.append('<tr class="grp"><td>%s</td><td colspan="6">%s</td></tr>' % (p["wbs"], escape(pname)))
        if note:
            parts.append('<tr class="grpnote"><td></td><td colspan="6">%s</td></tr>' % escape(note))
        for t in p["children"]:
            tname = names.get(t["name"], t["name"])
            row_cls = "mile" if t["milestone"] else "task"
            owner = txt["none"]
            if t["resource"]:
                owner = tr.get("plan_roles", {}).get(t["resource"], t["resource"])
            parts.append(
                '<tr class="%s"><td class="wbs">%s</td><td class="name">%s</td><td class="dur">%s</td>'
                '<td class="date">%s</td><td class="date">%s</td><td class="pred">%s</td><td class="owner">%s</td></tr>' % (
                    row_cls, t["wbs"], escape(tname), _fmt_days(txt, t["days"]),
                    t["start"].isoformat(), t["finish"].isoformat(),
                    escape(_pred_text(t, txt)), escape(owner)))
    parts.append("</tbody></table></div>")
    parts.append('<p class="note">%s</p>' % txt["download"].format(root=root))
    return "\n".join(parts)


# ---------------------------------------------------------------------------
# 页面骨架
# ---------------------------------------------------------------------------

def nav_html(lang, tr, active):
    items = []
    for p in NAV_ORDER:
        cls = ' class="active"' if p == active else ""
        items.append('    <li%s><a href="%s%s.html">%s</a></li>' % (cls, lang["root"], p, escape(tr["nav"][p])))
    return '<div id="mainnav">\n    <ul>\n%s\n    </ul>\n  </div>' % "\n".join(items)


def langbar_html(lang, tr, active):
    other = None
    for item in LANGS:
        if item["code"] != lang["code"]:
            other = item
            break
    if other is None:
        return ""
    if other["out"]:
        href = "%s%s/%s.html" % (lang["root"], other["out"], active)
    else:
        href = "%s%s.html" % (lang["root"], active)
    return '<div id="langbar">%s<strong>%s</strong> | <a href="%s">%s</a></div>' % (
        escape(tr["lang_label"]), escape(tr["lang_current"]), href, escape(tr["lang_other"]))


def sidebar_html(tr, page):
    sb = tr["sidebar"]
    cards = [
        (sb["status_title"], sb["status_html"]),
        (sb["repo_title"], sb["repo_html"]),
        (sb["links_title"], sb["links_html"]),
    ]
    if page == "index":
        cards.append((sb["news_title"], sb["news_html"]))
    out = ['  <div id="sidebar">']
    for title, body in cards:
        out.append('<div class="sidebar-card">\n  <h3>%s</h3>\n  %s\n</div>' % (escape(title), body))
    out.append('  </div>')
    return "\n".join(out)


def page_html(lang, tr, page, body, wide=False):
    root = lang["root"]
    html_lang = tr["html_lang"]
    title = tr["titles"][page]
    content_cls = ' class="wide"' if wide else ""
    if wide:
        main_inner = '  <div id="content" class="wide">\n%s\n  </div>' % body
    else:
        main_inner = '  <div id="content">\n%s\n  </div>\n%s' % (body, sidebar_html(tr, page))
    footer = tr["footer"]
    return """<!DOCTYPE html>
<html lang="{html_lang}">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{title}</title>
  <link rel="icon" href="data:,">
  <link rel="stylesheet" href="{root}site.css" type="text/css">
</head>
<body>
<div id="container">
  <div id="masthead">
    <h1><a href="{root}index.html">SymC++</a></h1>
    <span class="tagline">SymPy in C++14</span>
    {langbar}
    <p class="desc">{desc}</p>
  </div>
  {nav}
  <div id="main">
{main_inner}
  </div>
  <div id="footer">
    <p>{copy}</p>
    <p>{disclaimer}</p>
    <p class="credit">{credit}</p>
  </div>
</div>
</body>
</html>
""".format(
        html_lang=html_lang, title=escape(title), root=root,
        langbar=langbar_html(lang, tr, page),
        desc=escape(tr["masthead_desc"]),
        nav=nav_html(lang, tr, page),
        main_inner=main_inner,
        copy=footer["copy"], disclaimer=footer["disclaimer"], credit=footer["credit"])


def notfound_html(langs, data):
    zh = data["zh-CN"]
    en = data["en"]
    return """<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{title}</title>
  <style>
    body {{ background: #eeeeee; color: #222222; font-family: Verdana, Arial, "Microsoft YaHei", sans-serif; font-size: 13px; line-height: 1.65; margin: 0; }}
    #box {{ width: 700px; max-width: 92%; margin: 48px auto; background: #ffffff; border: 1px solid #c9c9c9; border-top: 4px solid #3B5526; padding: 10px 22px 20px 22px; }}
    h1 {{ color: #3B5526; font-family: Georgia, "Times New Roman", serif; font-size: 26px; margin: 8px 0 4px 0; }}
    h1 a {{ color: #3B5526; text-decoration: none; }}
    h2 {{ color: #3B5526; font-family: Georgia, "Times New Roman", serif; font-size: 19px; border-bottom: 1px solid #d6e2cc; padding-bottom: 4px; margin-top: 18px; }}
    a {{ color: #2F5E1E; }}
    .tag {{ color: #556644; font-family: Georgia, "Times New Roman", serif; font-style: italic; margin-left: 10px; font-size: 13px; }}
  </style>
</head>
<body>
<div id="box">
  <h1><a href="/symc3page/">SymC++</a><span class="tag">SymPy in C++14</span></h1>
  {zhbody}
  <hr style="border:0;border-top:1px solid #e0e0e0;margin:18px 0 4px 0;">
  {enbody}
  <p style="color:#3B5526;font-size:12px;margin-top:14px;">{credit}</p>
</div>
</body>
</html>
""".format(title=escape(zh["titles"]["notfound"]), zhbody=zh["notfound_body"], enbody=en["notfound_body"], credit=zh["footer"]["credit"])


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------

def write_file(path, text):
    d = os.path.dirname(path)
    if d and not os.path.isdir(d):
        os.makedirs(d)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)


def main():
    plan = load_plan()
    langs = []
    data = {}
    for spec in LANGS:
        tr = load_i18n(spec["code"])
        lang = dict(spec)
        lang["tr"] = tr
        langs.append(lang)
        data[spec["code"]] = tr

    untranslated = 0
    for lang in langs:
        code = lang["code"]
        tr = lang["tr"]
        outdir = os.path.join(ROOT, lang["out"]) if lang["out"] else ROOT
        if lang["out"] and not os.path.isdir(outdir):
            os.makedirs(outdir)
        for page in PAGES:
            if page == "plan":
                body = build_plan_body(plan, tr, lang["root"])
                if code == "en":
                    # 检查是否还有没翻的任务名
                    for p in plan["phases"]:
                        for t in [p] + p["children"]:
                            nm = tr.get("plan_names", {}).get(t["name"], t["name"])
                            if CJK_RE.search(nm):
                                untranslated += 1
                                print("untranslated plan name:", t["name"], file=sys.stderr)
                html = page_html(lang, tr, page, body, wide=True)
            else:
                body = read_fragment(code, page)
                html = page_html(lang, tr, page, body)
            write_file(os.path.join(outdir, page + ".html"), html)
            print("wrote", os.path.relpath(os.path.join(outdir, page + ".html"), ROOT))

    # 404：GitHub Pages 只使用根目录 404.html，这里做成中英双语
    for code in ("zh-CN", "en"):
        data[code]["notfound_body"] = read_fragment(code, "404")
    write_file(os.path.join(ROOT, "404.html"), notfound_html(langs, data))
    print("wrote 404.html")

    if untranslated:
        print("%d plan names still contain Chinese in English output" % untranslated, file=sys.stderr)
        return 1
    print("done: %d pages per language, %d languages" % (len(PAGES), len(langs)))
    return 0


if __name__ == "__main__":
    sys.exit(main())