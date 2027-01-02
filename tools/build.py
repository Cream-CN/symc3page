#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Static site builder for the SymC++ homepage (symc3page).

Reads page fragments from content/<lang>/, shared strings from i18n/<lang>.json
and interface progress from progress/interfaces.json, then writes static HTML:
Chinese pages at the repository root, other languages under their language code
(en/).  Python 3 standard library only; nothing needs to be installed.

Usage:  python3 tools/build.py
"""
import json
import os
import re
import sys
from html import escape

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROGRESS_JSON = os.path.join(ROOT, "progress", "interfaces.json")
FUNCTION_DAG_JSON = os.path.join(ROOT, "progress", "function_dag.json")
REPO_URL = "https://github.com/Cream-CN/symcpp"

# 语言表：第一项是默认语言（写在仓库根目录），其余写在 <out>/ 子目录。
# 新增语言时：复制 i18n/zh-CN.json 与 content/zh-CN/，翻译后在下面加一行。
LANGS = [
    {"code": "zh-CN", "out": "", "root": ""},
    {"code": "en", "out": "en", "root": "../"},
]
PAGES = ["index", "features", "download", "docs", "roadmap", "progress", "development"]
NAV_ORDER = ["index", "features", "download", "docs", "roadmap", "progress", "development"]

STATUS_ORDER = ["done", "active", "todo"]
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


def load_interfaces():
    """Load progress/interfaces.json, validate it and return DAG-ordered items.

    The returned list is in a stable topological order (dependencies before
    dependants).  Each item gets two extra computed fields: "layer" (longest
    dependency chain length, 0 for roots) and "seq" (1-based position).
    """
    with open(PROGRESS_JSON, "r", encoding="utf-8") as fh:
        data = json.load(fh)

    items = data.get("interfaces")
    if not isinstance(items, list) or not items:
        raise SystemExit("progress/interfaces.json: 'interfaces' must be a non-empty list")

    known = set(STATUS_ORDER)
    by_id = {}
    for idx, it in enumerate(items):
        if not isinstance(it, dict):
            raise SystemExit("progress/interfaces.json: item %d is not an object" % idx)
        iid = it.get("id")
        if not isinstance(iid, str) or not iid:
            raise SystemExit("progress/interfaces.json: item %d has no id" % idx)
        if iid in by_id:
            raise SystemExit("progress/interfaces.json: duplicate id %r" % iid)
        if it.get("status") not in known:
            raise SystemExit("progress/interfaces.json: %s has invalid status %r" % (iid, it.get("status")))
        deps = it.get("depends")
        if not isinstance(deps, list) or any(not isinstance(d, str) for d in deps):
            raise SystemExit("progress/interfaces.json: %s has invalid depends list" % iid)
        for field in ("name", "summary"):
            loc = it.get(field)
            if not isinstance(loc, dict) or not loc:
                raise SystemExit("progress/interfaces.json: %s is missing %s" % (iid, field))
        by_id[iid] = it

    for it in items:
        for dep in it["depends"]:
            if dep not in by_id:
                raise SystemExit("progress/interfaces.json: %s depends on unknown interface %r" % (it["id"], dep))
            if dep == it["id"]:
                raise SystemExit("progress/interfaces.json: %s depends on itself" % it["id"])
        subs = it.get("submodules")
        if not isinstance(subs, list) or not subs:
            raise SystemExit("progress/interfaces.json: %s must define a non-empty submodules list" % it["id"])
        seen_subs = set()
        for sidx, sub in enumerate(subs):
            if not isinstance(sub, dict):
                raise SystemExit("progress/interfaces.json: %s submodule %d is not an object" % (it["id"], sidx))
            sid = sub.get("id")
            if not isinstance(sid, str) or not re.match(r"^[A-Za-z0-9_.-]+$", sid):
                raise SystemExit("progress/interfaces.json: %s has invalid submodule id %r" % (it["id"], sid))
            if sid in seen_subs:
                raise SystemExit("progress/interfaces.json: %s has duplicate submodule id %r" % (it["id"], sid))
            seen_subs.add(sid)
            name = sub.get("name")
            if not isinstance(name, dict) or not name:
                raise SystemExit("progress/interfaces.json: %s/%s is missing name" % (it["id"], sid))

    # Stable Kahn topological sort: always take the first ready item in file order.
    indeg = {it["id"]: len(set(it["depends"])) for it in items}
    ordered = []
    remaining = list(items)
    while remaining:
        ready = None
        for it in remaining:
            if indeg[it["id"]] == 0:
                ready = it
                break
        if ready is None:
            cycle = ", ".join(it["id"] for it in remaining)
            raise SystemExit("progress/interfaces.json: dependency cycle among: " + cycle)
        remaining.remove(ready)
        ordered.append(ready)
        for it in remaining:
            if ready["id"] in it["depends"]:
                indeg[it["id"]] -= 1

    layers = {}
    for it in ordered:
        deps = it["depends"]
        layers[it["id"]] = 0 if not deps else 1 + max(layers[d] for d in deps)

    for seq, it in enumerate(ordered, 1):
        it["seq"] = seq
        it["layer"] = layers[it["id"]]
        it["anchor"] = "if-" + re.sub(r"[^A-Za-z0-9_-]", "-", it["id"])

    # Submodule graph.  Each interface lists its submodules in execution order:
    # by default the first one depends on the exit submodule of every interface
    # dependency, and each later one depends on its predecessor.  A submodule
    # may give an explicit "depends" list using local ids, "iface/sub" ids or
    # interface ids (which expand to that interface's exit submodule).
    all_subs = {}
    local_subs = {}
    exit_sub = {}
    for it in ordered:
        local = set()
        for sub in it["submodules"]:
            full = it["id"] + "/" + sub["id"]
            sub["full_id"] = full
            sub["parent"] = it["id"]
            local.add(sub["id"])
            all_subs[full] = sub
        local_subs[it["id"]] = local
        exit_sub[it["id"]] = it["id"] + "/" + it["submodules"][-1]["id"]
        it["exit_sub"] = exit_sub[it["id"]]

    graph_nodes = []
    for it in ordered:
        for sidx, sub in enumerate(it["submodules"]):
            raw_deps = sub.get("depends")
            if raw_deps is None:
                raw_deps = list(it["depends"]) if sidx == 0 else [it["submodules"][sidx - 1]["id"]]
            if not isinstance(raw_deps, list) or any(not isinstance(d, str) for d in raw_deps):
                raise SystemExit("progress/interfaces.json: %s/%s has invalid depends list" % (it["id"], sub["id"]))
            deps = []
            for tok in raw_deps:
                if tok in local_subs[it["id"]]:
                    full = it["id"] + "/" + tok
                elif tok in all_subs:
                    full = tok
                elif tok in exit_sub:
                    full = exit_sub[tok]
                else:
                    raise SystemExit("progress/interfaces.json: %s/%s depends on unknown submodule %r" % (it["id"], sub["id"], tok))
                if full == sub["full_id"]:
                    raise SystemExit("progress/interfaces.json: %s depends on itself" % full)
                if full not in deps:
                    deps.append(full)
            sub["depends_full"] = deps
            graph_nodes.append(sub["full_id"])

    # Validate the submodule graph is acyclic and compute submodule layers.
    sub_indeg = {nid: 0 for nid in graph_nodes}
    for it in ordered:
        for sub in it["submodules"]:
            for dep in sub["depends_full"]:
                if dep not in sub_indeg:
                    raise SystemExit("progress/interfaces.json: unknown submodule dependency %r" % dep)
                sub_indeg[sub["full_id"]] += 1
    queue = [nid for nid in graph_nodes if sub_indeg[nid] == 0]
    visited = []
    while queue:
        nid = queue.pop(0)
        visited.append(nid)
        for other in graph_nodes:
            if nid in all_subs[other]["depends_full"]:
                sub_indeg[other] -= 1
                if sub_indeg[other] == 0:
                    queue.append(other)
    if len(visited) != len(graph_nodes):
        raise SystemExit("progress/interfaces.json: submodule dependency cycle detected")
    sub_layers = {}
    for it in ordered:
        for sub in it["submodules"]:
            deps = sub["depends_full"]
            sub_layers[sub["full_id"]] = 0 if not deps else 1 + max(sub_layers[d] for d in deps)
            sub["layer"] = sub_layers[sub["full_id"]]
    for it in ordered:
        it["submodule_count"] = len(it["submodules"])

    return ordered


def load_function_dag():
    """Load and validate progress/function_dag.json (generated separately)."""
    if not os.path.isfile(FUNCTION_DAG_JSON):
        raise SystemExit(
            "progress/function_dag.json is missing; run python3 tools/gen_function_dag.py")
    with open(FUNCTION_DAG_JSON, "r", encoding="utf-8") as fh:
        data = json.load(fh)
    if data.get("schema") != 1:
        raise SystemExit("progress/function_dag.json: unsupported schema")
    nodes = data.get("nodes")
    edges = data.get("edges")
    stats = data.get("stats")
    if not isinstance(nodes, list) or not nodes:
        raise SystemExit("progress/function_dag.json: nodes must be a non-empty list")
    if not isinstance(edges, list):
        raise SystemExit("progress/function_dag.json: edges must be a list")
    if not isinstance(stats, dict):
        raise SystemExit("progress/function_dag.json: stats must be an object")
    for idx, node in enumerate(nodes):
        if not isinstance(node, dict):
            raise SystemExit("progress/function_dag.json: node %d is not an object" % idx)
        for field in ("name", "file", "line", "sig", "iface", "module", "status", "layer"):
            if field not in node:
                raise SystemExit("progress/function_dag.json: node %d missing %s" % (idx, field))
        if node["status"] not in STATUS_ORDER:
            raise SystemExit("progress/function_dag.json: node %d has invalid status %r" % (idx, node["status"]))
        if not isinstance(node["layer"], int) or node["layer"] < 0:
            raise SystemExit("progress/function_dag.json: node %d has invalid layer" % idx)
    for idx, edge in enumerate(edges):
        if (not isinstance(edge, list) or len(edge) != 2 or
                not isinstance(edge[0], int) or not isinstance(edge[1], int)):
            raise SystemExit("progress/function_dag.json: edge %d is not a pair of indices" % idx)
        a, b = edge
        if a < 0 or b < 0 or a >= len(nodes) or b >= len(nodes):
            raise SystemExit("progress/function_dag.json: edge %d out of range" % idx)
        if a == b:
            raise SystemExit("progress/function_dag.json: edge %d is a self-loop" % idx)
        if nodes[a]["layer"] >= nodes[b]["layer"]:
            raise SystemExit("progress/function_dag.json: edge %d is not acyclic by layer" % idx)
    return data


def pick_loc(obj, code):
    if not isinstance(obj, dict):
        return str(obj)
    if code in obj:
        return obj[code]
    return next(iter(obj.values()))


# ---------------------------------------------------------------------------
# 接口进度页：DAG 依赖图（内联 SVG）与接口列表
# ---------------------------------------------------------------------------

def build_progress_svg(items, tr, code, title):
    """Render the dependency DAG at submodule granularity.

    Each interface is a labelled container; every submodule is a small box
    inside it, and arrows connect submodule boxes (never just interface
    containers).  Interfaces still provide the vertical layering so the graph
    stays readable top to bottom.
    """
    txt = tr["progress"]
    CLUSTER_W = 174
    HEADER_H = 22
    PAD = 8
    SUB_W = 74
    SUB_H = 22
    SUB_GAP_X = 10
    SUB_GAP_Y = 5
    COLS = 2
    TOP = 18
    LAYER_GAP = 52
    MIN_W = 960

    def cluster_height(it):
        n = len(it["submodules"])
        rows = (n + COLS - 1) // COLS
        return HEADER_H + PAD + rows * SUB_H + (rows - 1) * SUB_GAP_Y + PAD

    max_layer = max(it["layer"] for it in items)
    by_layer = [[] for _ in range(max_layer + 1)]
    for it in items:
        by_layer[it["layer"]].append(it)

    layer_heights = [max(cluster_height(it) for it in row) for row in by_layer]
    layer_y = []
    ycur = TOP
    for h in layer_heights:
        layer_y.append(ycur)
        ycur += h + LAYER_GAP
    height = ycur - LAYER_GAP + 14

    max_row_w = max(len(row) * CLUSTER_W + (len(row) - 1) * 14 for row in by_layer)
    svg_w = max(MIN_W, max_row_w + 28)

    def cluster_x(it):
        row = by_layer[it["layer"]]
        n = len(row)
        if n == 1:
            return (svg_w - CLUSTER_W) / 2.0
        gap = (svg_w - 28 - n * CLUSTER_W) / float(n - 1)
        gap = max(14.0, min(48.0, gap))
        total = n * CLUSTER_W + (n - 1) * gap
        start = (svg_w - total) / 2.0
        return start + row.index(it) * (CLUSTER_W + gap)

    cluster_pos = {it["id"]: (cluster_x(it), layer_y[it["layer"]]) for it in items}

    def sub_rect(it, idx):
        cx, cy = cluster_pos[it["id"]]
        col = idx % COLS
        row = idx // COLS
        return (cx + PAD + col * (SUB_W + SUB_GAP_X),
                cy + HEADER_H + PAD + row * (SUB_H + SUB_GAP_Y), SUB_W, SUB_H)

    sub_rects = {}
    for it in items:
        for idx, sub in enumerate(it["submodules"]):
            sub_rects[sub["full_id"]] = sub_rect(it, idx)

    out = []
    out.append('<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" aria-label="{label}">'.format(
        w=svg_w, h=height, label=escape(title, quote=True)))
    out.append('<title>%s</title>' % escape(title, quote=False))
    out.append('<defs><marker id="dag-arrow" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="6" markerHeight="6" orient="auto">'
               '<path d="M0,0 L8,4 L0,8 z" fill="#7a8a6a"/></marker></defs>')

    # Interface containers first (background layer).
    for it in items:
        cx, cy = cluster_pos[it["id"]]
        h = cluster_height(it)
        out.append('<g class="cluster cluster-%s">' % it["status"])
        out.append('<rect x="%.1f" y="%.1f" width="%d" height="%d" rx="4" ry="4" fill="#f7f8f4" stroke="#c3cdb8" stroke-width="1"/>' % (
            cx, cy, CLUSTER_W, h))
        out.append('</g>')

    # Submodule-to-submodule dependency arrows (behind the submodule boxes).
    for it in items:
        for sub in it["submodules"]:
            sid = sub["full_id"]
            sx, sy, sw, sh = sub_rects[sid]
            s_parent = sub["parent"]
            for dep in sub["depends_full"]:
                dx, dy, dw, dh = sub_rects[dep]
                d_parent = dep.split("/", 1)[0]
                same_cluster = (s_parent == d_parent)
                same_row = abs(sy - dy) < 0.5
                if same_cluster and same_row:
                    x1 = dx + dw
                    y1 = dy + dh / 2.0
                    x2 = sx - 2
                    y2 = sy + sh / 2.0
                    bx = max(8.0, (x2 - x1) * 0.5)
                    out.append('<path class="edge" d="M %.1f %.1f C %.1f %.1f, %.1f %.1f, %.1f %.1f" marker-end="url(#dag-arrow)"/>' % (
                        x1, y1, x1 + bx, y1, x2 - bx, y2, x2, y2))
                else:
                    x1 = dx + dw / 2.0
                    y1 = dy + dh
                    x2 = sx + sw / 2.0
                    y2 = sy - 2
                    cy_off = max(14.0, (y2 - y1) * 0.5)
                    out.append('<path class="edge" d="M %.1f %.1f C %.1f %.1f, %.1f %.1f, %.1f %.1f" marker-end="url(#dag-arrow)"/>' % (
                        x1, y1, x1, y1 + cy_off, x2, y2 - cy_off, x2, y2))

    status_fill = {
        "done": ("#3B5526", "#2c411d", "#ffffff"),
        "active": ("#81B953", "#3B5526", "#ffffff"),
        "todo": ("#fbfbf8", "#9aa78f", "#444444"),
    }
    status_label = txt["status"]

    for it in items:
        cx, cy = cluster_pos[it["id"]]
        fill, stroke, text_fill = status_fill[it["status"]]
        out.append('<g class="cluster-head">')
        out.append('<text x="%.1f" y="%.1f" fill="#2c411d" font-weight="bold">%s</text>' % (
            cx + PAD, cy + 15.5, escape(it["id"])))
        out.append('<circle cx="%.1f" cy="%.1f" r="3.4" fill="%s" stroke="#2c411d" stroke-width="0.8"/>' % (
            cx + CLUSTER_W - 10, cy + 11.5, fill))
        out.append('</g>')
        for idx, sub in enumerate(it["submodules"]):
            x, y, w, h = sub_rects[sub["full_id"]]
            label = pick_loc(sub["name"], code)
            tooltip = "%s — %s\n%s" % (sub["full_id"], status_label[it["status"]], label)
            out.append('<g class="node node-%s">' % it["status"])
            out.append('<title>%s</title>' % escape(tooltip, quote=False))
            out.append('<rect x="%.1f" y="%.1f" width="%d" height="%d" rx="3" ry="3" fill="%s" stroke="%s" stroke-width="1"/>' % (
                x, y, w, h, fill, stroke))
            out.append('<a href="#%s">' % it["anchor"])
            out.append('<text x="%.1f" y="%.1f" text-anchor="middle" fill="%s">%s</text>' % (
                x + w / 2.0, y + 15.0, text_fill, escape(sub["id"])))
            out.append('</a>')
            if it["status"] == "active" and idx == 0:
                out.append('<circle cx="%.1f" cy="%.1f" r="2.8" fill="#ffffff" stroke="#3B5526" stroke-width="1"/>' % (
                    x + 7, y + h / 2.0))
            out.append('</g>')

    out.append('</svg>')
    return "\n".join(out)

def build_progress_body(items, tr, root, code):
    txt = tr["progress"]
    counts = {s: 0 for s in STATUS_ORDER}
    for it in items:
        counts[it["status"]] += 1
    total = len(items)
    sub_total = sum(len(it["submodules"]) for it in items)

    parts = []
    parts.append(txt["intro"].format(root=root, total=total, sub_total=sub_total))

    # 维护约定（醒目提示）
    parts.append('<p class="rule">%s</p>' % txt["rule"])

    # 进度概览
    parts.append("<h2>%s</h2>" % escape(txt["summary_h2"]))
    parts.append('<p class="note">%s</p>' % txt["summary_note"])
    parts.append('<table class="progress-stats"><tr>')
    parts.append('<th>%s</th><td class="p-done">%d</td>' % (escape(txt["status"]["done"]), counts["done"]))
    parts.append('<th>%s</th><td class="p-active">%d</td>' % (escape(txt["status"]["active"]), counts["active"]))
    parts.append('<th>%s</th><td class="p-todo">%d</td>' % (escape(txt["status"]["todo"]), counts["todo"]))
    parts.append('<th>%s</th><td>%d</td>' % (escape(txt["col"]["total"]), total))
    parts.append('</tr></table>')
    parts.append('<p class="progress-count">%s</p>' % txt["count"].format(total=total, sub_total=sub_total, done=counts["done"], active=counts["active"], todo=counts["todo"]))

    # 依赖图（自上而下）
    parts.append("<h3>%s</h3>" % escape(txt["graph_h3"]))
    parts.append('<p class="note">%s</p>' % txt["graph_note"])
    parts.append('<div class="dag">')
    parts.append(build_progress_svg(items, tr, code, txt["graph_title"]))
    parts.append("</div>")

    # 函数粒度 DAG：在新标签页打开独立的 function-dag.html。
    parts.append('<div class="dag-fn-load">')
    parts.append(
        '<a id="load-function-dag" class="dag-button" href="function-dag.html" '
        'target="_blank" rel="noopener">%s</a>' % escape(txt["fn_graph_button"]))
    parts.append('</div>')

    # 接口列表
    parts.append("<h3>%s</h3>" % escape(txt["list_h3"]))
    parts.append('<p class="note">%s</p>' % txt["list_note"])
    c = txt["col"]
    parts.append('<div class="scroll"><table class="progress-table">')
    parts.append('<colgroup><col style="width:40px"><col style="width:62px"><col style="width:158px">'
                 '<col style="width:172px"><col style="width:182px"><col style="width:130px">'
                 '<col></colgroup>')
    parts.append("<thead><tr><th>%s</th><th>%s</th><th>%s</th><th>%s</th><th>%s</th><th>%s</th><th>%s</th></tr></thead>" % (
        c["seq"], c["status"], c["interface"], c["source"], c["target"], c["deps"], c["summary"]))
    parts.append("<tbody>")
    for it in items:
        st = it["status"]
        deps = "<br>".join(escape(d) for d in it["depends"]) if it["depends"] else txt["none"]
        labels = [escape(c["seq"]), escape(c["status"]), escape(c["interface"]),
                  escape(c["source"]), escape(c["target"]), escape(c["deps"]),
                  escape(c["summary"])]
        parts.append(
            '<tr id="%s" class="prow-%s"><td class="seq" data-label="%s">%d</td>'
            '<td data-label="%s"><span class="badge badge-%s">%s</span></td>'
            '<td class="ident" data-label="%s"><code>%s</code><br><span class="iname">%s</span></td>'
            '<td class="path" data-label="%s"><code>%s</code></td>'
            '<td class="path" data-label="%s"><code>%s</code></td>'
            '<td class="deps" data-label="%s">%s</td>'
            '<td class="summary" data-label="%s">%s</td></tr>' % (
                it["anchor"], st, labels[0], it["seq"],
                labels[1], st, escape(txt["status"][st]),
                labels[2], escape(it["id"]), escape(pick_loc(it["name"], code)),
                labels[3], escape(it["source"]),
                labels[4], escape(it["target"]),
                labels[5], deps,
                labels[6], escape(pick_loc(it["summary"], code))))
    parts.append("</tbody></table></div>")
    parts.append('<p class="note">%s</p>' % txt["no_dates"])
    return "\n".join(parts)


# ---------------------------------------------------------------------------
# 主页进度概览
# ---------------------------------------------------------------------------

def build_function_dag_html(lang, tr, fn_dag):
    """Build the standalone full-page function-level DAG document.

    This page intentionally does not use the site masthead/navigation/sidebar/
    footer shell: it is a single-purpose graph viewer with its own compact
    toolbar and a scrollable natural-size canvas.
    """
    code = lang["code"]
    root = lang["root"]
    txt = tr["progress"]
    fn_stats = fn_dag.get("stats", {})
    fn_total = len(fn_dag.get("nodes", []))
    fn_edges = len(fn_dag.get("edges", []))
    other = None
    for item in LANGS:
        if item["code"] != code:
            other = item
            break
    if other is not None:
        if other["out"]:
            other_href = "%s%s/function-dag.html" % (root, other["out"])
        else:
            other_href = "%sfunction-dag.html" % root
        lang_html = '<a href="%s">%s</a>' % (
            escape(other_href, quote=True), escape(tr["lang_other"]))
    else:
        lang_html = ""
    stats_text = txt["fn_graph_stats"].format(
        total=fn_total, edges=fn_edges, files=fn_stats.get("files", 0),
        groups=fn_stats.get("nontrivial_sccs", 0),
        omitted=fn_stats.get("omitted_cycle_edges", 0))
    parts = []
    parts.append("""<!DOCTYPE html>
<html lang="%s">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>%s</title>
  <link rel="icon" href="data:,">
  <link rel="stylesheet" href="%sfunction-dag.css" type="text/css">
</head>
<body>
<header class="fdb-bar">
  <h1 class="fdb-title">%s</h1>
  <span class="fdb-back"><a href="progress.html">&larr; %s</a></span>
  <span class="fdb-stats">%s</span>
  <span class="fdb-legend">%s</span>
  <span class="fdb-spacer"></span>
  <span class="fdb-zoom" role="group" aria-label="%s">
    <button type="button" id="fdb-zoom-out" title="%s" aria-label="%s">&minus;</button>
    <span id="fdb-zoom-label">100%%</span>
    <button type="button" id="fdb-zoom-in" title="%s" aria-label="%s">+</button>
    <button type="button" id="fdb-zoom-reset" title="%s">%s</button>
  </span>
  <span class="fdb-lang">%s</span>
</header>
<main class="fdb-wrap" id="fdb-wrap">
  <div class="dag dag-fn" id="function-dag" role="region" aria-label="%s" data-title="%s" data-progress-href="progress.html" data-status-done="%s" data-status-active="%s" data-status-todo="%s">%s</div>
  <div id="function-dag-error" class="fdb-error" hidden>%s</div>
  <noscript><p class="fdb-error">%s</p></noscript>
</main>
<div class="fdb-foot">%s</div>
<script src="%sfunction-dag-data.js"></script>
<script src="%sfunction-dag.js"></script>
<script>
(function () {
  var box = document.getElementById("function-dag");
  var err = document.getElementById("function-dag-error");
  var wrap = document.getElementById("fdb-wrap");
  var scale = 1, baseW = 0, baseH = 0;
  function applyZoom() {
    if (!box) return;
    var svg = box.querySelector("svg");
    if (!svg) return;
    if (!baseW) {
      baseW = parseFloat(svg.getAttribute("width")) || 1;
      baseH = parseFloat(svg.getAttribute("height")) || 1;
    }
    var drawW = Math.round(baseW * scale);
    var drawH = Math.round(baseH * scale);
    svg.setAttribute("width", drawW);
    svg.setAttribute("height", drawH);
    if (wrap) {
      var cs = window.getComputedStyle(wrap);
      var avail = wrap.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight);
      box.style.marginLeft = Math.max(0, Math.floor((avail - drawW) / 2)) + "px";
    }
    var lab = document.getElementById("fdb-zoom-label");
    if (lab) lab.textContent = Math.round(scale * 100) + "%%";
  }
  try {
    if (!box) throw new Error("missing function DAG container");
    if (!window.symcppRenderFunctionDag) throw new Error("renderer missing");
    window.symcppRenderFunctionDag(box);
    if (box.getAttribute("data-rendered") !== "1") throw new Error("renderer failed");
    applyZoom();
  } catch (e) {
    if (box) box.textContent = "";
    if (err) err.hidden = false;
  }
  function bind(id, fn) {
    var el = document.getElementById(id);
    if (el) el.onclick = fn;
  }
  bind("fdb-zoom-out", function () { scale = Math.max(0.25, scale - 0.25); applyZoom(); });
  bind("fdb-zoom-in", function () { scale = Math.min(4, scale + 0.25); applyZoom(); });
  bind("fdb-zoom-reset", function () { scale = 1; applyZoom(); });
  if (wrap) {
    wrap.addEventListener("wheel", function (ev) {
      if (!ev.ctrlKey) return;
      ev.preventDefault();
      scale = ev.deltaY < 0 ? Math.min(4, scale + 0.1) : Math.max(0.25, scale - 0.1);
      applyZoom();
    }, { passive: false });
  }
})();
</script>
</body>
</html>
""" % (
        escape(tr["html_lang"], quote=True),
        escape(tr["titles"]["function-dag"]),
        escape(root, quote=True),
        escape(txt["fn_graph_title"]),
        escape(txt["fn_graph_back"]),
        escape(stats_text),
        txt["fn_graph_legend"],
        escape(txt["fn_graph_zoom_aria"], quote=True),
        escape(txt["fn_graph_zoom_out"], quote=True),
        escape(txt["fn_graph_zoom_out"], quote=True),
        escape(txt["fn_graph_zoom_in"], quote=True),
        escape(txt["fn_graph_zoom_in"], quote=True),
        escape(txt["fn_graph_zoom_reset"], quote=True),
        escape(txt["fn_graph_zoom_reset"]),
        lang_html,
        escape(txt["fn_graph_title"], quote=True),
        escape(txt["fn_graph_title"], quote=True),
        escape(txt["status"]["done"], quote=True),
        escape(txt["status"]["active"], quote=True),
        escape(txt["status"]["todo"], quote=True),
        escape(txt["fn_graph_loading"]),
        escape(txt["fn_graph_error"]),
        escape(txt["fn_graph_error"]),
        escape(tr["footer"]["credit"]),
        escape(root, quote=True),
        escape(root, quote=True)))
    return "".join(parts)

def build_home_progress(items, tr, code):
    home = tr["home"]
    counts = {s: 0 for s in STATUS_ORDER}
    for it in items:
        counts[it["status"]] += 1
    total = len(items)
    sub_total = sum(len(it["submodules"]) for it in items)
    done_ids = {it["id"] for it in items if it["status"] == "done"}

    active_items = [it for it in items if it["status"] == "active"]
    ready_items = [
        it for it in items
        if it["status"] == "todo" and all(dep in done_ids for dep in it["depends"])
    ]
    if active_items:
        next_items = active_items[:4]
        next_title = home["active_h3"]
    else:
        next_items = ready_items[:4]
        next_title = home["next_h3"]

    def pct(n):
        return "%.2f%%" % (n * 100.0 / total) if total else "0%"

    legend = []
    for status, cls in (("done", "hp-done"), ("active", "hp-active"), ("todo", "hp-todo")):
        legend.append(
            '<span class="hp-legend-item"><i class="hp-dot %s"></i>%s <b>%d</b></span>' % (
                cls, escape(tr["progress"]["status"][status]), counts[status]))

    if next_items:
        rows = []
        for it in next_items:
            rows.append(
                '<li><a href="progress.html#%s"><code>%s</code></a> '
                '<span class="hp-item-name">%s</span></li>' % (
                    it["anchor"], escape(it["id"]), escape(pick_loc(it["name"], code))))
        next_html = '<ol class="hp-next-list">%s</ol>' % "".join(rows)
    else:
        next_html = '<p class="hp-empty">%s</p>' % escape(home["none"])

    return """<section class="home-progress" aria-labelledby="home-progress-title">
  <div class="hp-head">
    <h2 id="home-progress-title">{title}</h2>
    <a class="hp-all-link" href="progress.html">{all_link}</a>
  </div>
  <div class="hp-bar" role="img" aria-label="{aria}">
    <span class="hp-seg hp-done" style="width:{done_pct}"></span><span class="hp-seg hp-active" style="width:{active_pct}"></span><span class="hp-seg hp-todo" style="width:{todo_pct}"></span>
  </div>
  <div class="hp-legend">{legend}</div>
  <p class="hp-count">{count}</p>
  <div class="hp-next">
    <h3>{next_title}</h3>
    {next_html}
  </div>
</section>""".format(
        title=escape(home["title"]),
        all_link=escape(home["all_link"]),
        aria=escape(home["count"].format(total=total, sub_total=sub_total, **counts)),
        done_pct=pct(counts["done"]),
        active_pct=pct(counts["active"]),
        todo_pct=pct(counts["todo"]),
        legend="".join(legend),
        count=escape(home["count"].format(total=total, sub_total=sub_total, **counts)),
        next_title=escape(next_title),
        next_html=next_html)


# ---------------------------------------------------------------------------
# 页面骨架
# ---------------------------------------------------------------------------

def nav_html(lang, tr, active):
    # Navigation targets are sibling pages in the current language directory.
    # Only shared assets (site.css, function-dag*.js/css) use lang["root"] to
    # climb back to the repository root for non-default languages.
    items = []
    for p in NAV_ORDER:
        cls = ' class="active"' if p == active else ""
        items.append('    <li%s><a href="%s.html">%s</a></li>' % (cls, p, escape(tr["nav"][p])))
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
    <h1><a href="index.html">SymC++</a></h1>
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
    interfaces = load_interfaces()
    fn_dag = load_function_dag()
    write_file(os.path.join(ROOT, "function-dag-data.js"),
               "window.SYMCPP_FUNCTION_DAG = " +
               json.dumps(fn_dag, ensure_ascii=False, separators=(",", ":")) + ";\n")
    print("wrote function-dag-data.js")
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
            if page == "progress":
                body = build_progress_body(interfaces, tr, lang["root"], code)
                if code == "en":
                    for it in interfaces:
                        for field in ("name", "summary"):
                            val = pick_loc(it[field], code)
                            if CJK_RE.search(val):
                                untranslated += 1
                                print("untranslated progress field:", it["id"], field, file=sys.stderr)
                        for sub in it["submodules"]:
                            val = pick_loc(sub["name"], code)
                            if CJK_RE.search(val):
                                untranslated += 1
                                print("untranslated progress field:", sub["full_id"], "name", file=sys.stderr)
                html = page_html(lang, tr, page, body, wide=True)
            else:
                body = read_fragment(code, page)
                if page == "index":
                    body = body.replace(
                        "<!--HOME_PROGRESS-->",
                        build_home_progress(interfaces, tr, code))
                html = page_html(lang, tr, page, body)
            write_file(os.path.join(outdir, page + ".html"), html)
            print("wrote", os.path.relpath(os.path.join(outdir, page + ".html"), ROOT))
        dag_html = build_function_dag_html(lang, tr, fn_dag)
        dag_path = os.path.join(outdir, "function-dag.html")
        write_file(dag_path, dag_html)
        print("wrote", os.path.relpath(dag_path, ROOT))

    # 404：GitHub Pages 只使用根目录 404.html，这里做成中英双语
    for code in ("zh-CN", "en"):
        data[code]["notfound_body"] = read_fragment(code, "404")
    write_file(os.path.join(ROOT, "404.html"), notfound_html(langs, data))
    print("wrote 404.html")

    if untranslated:
        print("%d progress strings still contain Chinese in English output" % untranslated, file=sys.stderr)
        return 1
    print("done: %d pages per language, %d languages, %d interfaces" % (len(PAGES), len(langs), len(interfaces)))
    return 0


if __name__ == "__main__":
    sys.exit(main())