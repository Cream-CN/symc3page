#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Generate progress/function_dag.json from the SymC++ C++ sources.

The function-level DAG is a static direct-call dependency graph of every
function/method definition found in include/ and src/ of a symcpp checkout.
An edge points from the called function to the caller (the called function is
the dependency), matching the top-to-bottom dependency direction of the
interface/submodule graph on the progress page.

Cycles (mutually recursive function groups, i.e. nontrivial strongly connected
components) are detected; their internal call edges are omitted so the emitted
graph is guaranteed to be acyclic while every function stays an individual
node.  Nodes inherit the status of their owning interface when it can be mapped
from progress/interfaces.json (otherwise "done" for the remaining core/helper
files).

Usage:
    python3 tools/gen_function_dag.py [--symcpp ../symcpp]
                                      [--out progress/function_dag.json]
"""
import argparse
import json
import os
import re
import sys
from collections import Counter, defaultdict, deque

HERE = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(HERE)
DEFAULT_SYMCPP = os.path.normpath(os.path.join(REPO_ROOT, "..", "symcpp"))
DEFAULT_OUT = os.path.join(REPO_ROOT, "progress", "function_dag.json")
INTERFACES_JSON = os.path.join(REPO_ROOT, "progress", "interfaces.json")

CONTROL = {
    "if", "for", "while", "switch", "catch", "else", "try", "namespace",
    "class", "struct", "union", "enum", "extern", "template", "requires",
}
SKIP_CALLS = {
    "if", "for", "while", "switch", "catch", "return", "sizeof", "alignof",
    "decltype", "static_cast", "dynamic_cast", "const_cast", "reinterpret_cast",
    "typeid", "throw", "new", "delete", "operator", "noexcept", "requires",
    "template", "co_await", "co_return", "co_yield", "assert", "static_assert",
}
BUILTIN_PREFIXES = ("std", "boost", "__builtin", "__sync", "__atomic", "va_", "wcs")
QUALIFIERS = re.compile(
    r"^(?:const|volatile|noexcept|override|final|mutable|constexpr|inline|"
    r"__attribute__\s*\(\([^)]*\)\))\b\s*"
)


def strip_cpp(s):
    """Remove comments and string/char literals while preserving newlines."""
    out = []
    i = 0
    n = len(s)
    while i < n:
        c = s[i]
        if c == "/" and i + 1 < n and s[i + 1] == "/":
            j = s.find("\n", i)
            if j < 0:
                j = n
            out.append(" " * (j - i))
            i = j
        elif c == "/" and i + 1 < n and s[i + 1] == "*":
            j = s.find("*/", i + 2)
            if j < 0:
                j = n - 2
            j += 2
            seg = s[i:j]
            out.append("".join("\n" if ch == "\n" else " " for ch in seg))
            i = j
        elif c == '"' or c == "'":
            q = c
            j = i + 1
            while j < n:
                if s[j] == "\\":
                    j += 2
                    continue
                if s[j] == q:
                    j += 1
                    break
                j += 1
            out.append("".join("\n" if ch == "\n" else " " for ch in s[i:j]))
            i = j
        else:
            out.append(c)
            i += 1
    return "".join(out)


def match_brace(s, pos):
    depth = 0
    i = pos
    n = len(s)
    while i < n:
        if s[i] == "{":
            depth += 1
        elif s[i] == "}":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return n - 1


def find_top_level_colon(text):
    """Find a single ':' outside parentheses/brackets, not part of '::'."""
    depth_p = depth_b = depth_a = 0
    i = 0
    n = len(text)
    while i < n:
        c = text[i]
        if c == "(":
            depth_p += 1
        elif c == ")":
            depth_p = max(0, depth_p - 1)
        elif c == "[":
            depth_b += 1
        elif c == "]":
            depth_b = max(0, depth_b - 1)
        elif c == "<":
            depth_a += 1
        elif c == ">":
            depth_a = max(0, depth_a - 1)
        elif c == ":" and depth_p == 0 and depth_b == 0 and depth_a == 0:
            prev = text[i - 1] if i > 0 else ""
            nxt = text[i + 1] if i + 1 < n else ""
            if prev != ":" and nxt != ":":
                return i
        i += 1
    return -1


def strip_access_labels(header):
    return re.sub(r"(?<![A-Za-z0-9_])(?:public|private|protected)\s*:", " ", header)


def parse_header(header):
    """Return (name, param_open, param_close, signature, before_name) or None."""
    h = strip_access_labels(header).strip()
    if not h:
        return None
    head_token = re.match(r"(?:template\s*<[^>]*>\s*)?([A-Za-z_]\w*)", h)
    if head_token and head_token.group(1) in CONTROL:
        return None
    if re.search(r"\b(?:namespace|class|struct|union|enum)\b\s*[A-Za-z0-9_:]*\s*$", h):
        return None
    if "]" in h:
        last_rb = h.rfind("]")
        first_p = h.find("(")
        if first_p >= 0 and last_rb < first_p:
            return None
    colon = find_top_level_colon(h)
    sig = h[:colon].strip() if colon >= 0 else h
    if not sig:
        return None
    candidates = []
    for m in re.finditer(r"\(", sig):
        op = m.start()
        depth = 0
        cp = -1
        for i in range(op, len(sig)):
            if sig[i] == "(":
                depth += 1
            elif sig[i] == ")":
                depth -= 1
                if depth == 0:
                    cp = i
                    break
        if cp < 0:
            continue
        tail = sig[cp + 1:].strip()
        ok = True
        t = tail
        while t:
            mq = QUALIFIERS.match(t)
            if mq:
                t = t[mq.end():]
                continue
            if t.startswith("noexcept("):
                d = 0
                end = -1
                for j, ch in enumerate(t):
                    if ch == "(":
                        d += 1
                    elif ch == ")":
                        d -= 1
                        if d == 0:
                            end = j
                            break
                if end < 0:
                    ok = False
                    break
                t = t[end + 1:].lstrip()
                continue
            ok = False
            break
        if not ok:
            continue
        before = sig[:op].rstrip()
        if not before:
            continue
        mname = re.search(
            r"(?:(?:[A-Za-z_]\w*::)*operator\s*\(\s*\)|"
            r"(?:[A-Za-z_]\w*::)*operator\s*[^\s(]+|"
            r"(?:[A-Za-z_]\w*::)*~?[A-Za-z_]\w*)\s*$",
            before,
        )
        if not mname:
            continue
        name = mname.group(0).strip()
        bare = name.split("::")[-1].replace(" ", "")
        if bare in CONTROL or bare in (
            "decltype", "sizeof", "alignof", "typeid", "return", "operator",
        ):
            continue
        candidates.append((name, op, cp, before))
    if not candidates:
        return None
    name, op, cp, before = candidates[-1]
    if "operator" in name:
        name = re.sub(r"\s+", "", name)
    return name, op, cp, sig, before


def extract_functions(path):
    """Extract function/method definitions with brace ranges and namespace context."""
    raw = open(path, encoding="utf-8", errors="ignore").read()
    s = strip_cpp(raw)
    funcs = []
    i = 0
    n = len(s)
    last_delim = 0
    ns_stack = []
    block_stack = []
    while i < n:
        c = s[i]
        if c == "{":
            header = s[last_delim:i]
            parsed = parse_header(header)
            if parsed:
                name, op, cp, sig, before = parsed
                body_start = i
                body_end = match_brace(s, body_start)
                ns_parts = [p for p in ns_stack if p]
                if ns_parts and ns_parts[0] == "symcpp":
                    ns_parts = ns_parts[1:]
                if "::" not in name and ns_parts:
                    name = "::".join(ns_parts + [name])
                headers_clean = " ".join(sig.split())
                params = " ".join(sig[op + 1:cp].split())
                line = s.count("\n", 0, body_start) + 1
                funcs.append({
                    "name": name,
                    "header": headers_clean,
                    "params": params,
                    "file": path,
                    "start": body_start,
                    "end": body_end,
                    "line": line,
                })
                i = body_end + 1
                last_delim = body_end + 1
                continue
            mns = re.search(r"(?:inline\s+)?namespace\s*([A-Za-z_]\w*(?:::)?)?\s*$", header)
            if mns:
                ns_name = mns.group(1) or ""
                ns_stack.append(ns_name)
                block_stack.append(("ns", ns_name))
            else:
                block_stack.append(("block", None))
            last_delim = i + 1
            i += 1
        elif c == "}":
            if block_stack:
                kind, nm = block_stack.pop()
                if kind == "ns" and ns_stack:
                    ns_stack.pop()
            last_delim = i + 1
            i += 1
        elif c == ";":
            last_delim = i + 1
            i += 1
        else:
            i += 1
    return s, funcs


def norm_name(name):
    while name.startswith("::"):
        name = name[2:]
    return name


def collect_functions(root):
    files = []
    for sub in ("include", "src"):
        base = os.path.join(root, sub)
        for dp, dn, fs in os.walk(base):
            for f in sorted(fs):
                if f.endswith((".cpp", ".hpp")):
                    files.append(os.path.join(dp, f))
    files.sort()
    texts = {}
    funcs = []
    for path in files:
        s, fs = extract_functions(path)
        rel = os.path.relpath(path, root).replace("\\", "/")
        texts[rel] = s
        for f in fs:
            f["file"] = rel
            f["name"] = norm_name(f["name"])
            f["bare"] = f["name"].split("::")[-1]
            f["cls"] = "::".join(f["name"].split("::")[:-1]) if "::" in f["name"] else ""
            f["id"] = "%s:%d:%s" % (rel, f["line"], f["name"])
            funcs.append(f)
    id_counts = Counter(f["id"] for f in funcs)
    for f in funcs:
        if id_counts[f["id"]] > 1:
            f["id"] += ":%d" % f["start"]
    return files, texts, funcs


def load_interface_map():
    with open(INTERFACES_JSON, "r", encoding="utf-8") as fh:
        data = json.load(fh)
    interfaces = data.get("interfaces", [])
    exact = {}
    prefix = {}
    status = {}
    for it in interfaces:
        iid = it["id"]
        status[iid] = it.get("status", "done")
        target = it.get("target", "").strip()
        if not target:
            continue
        if target.endswith("/"):
            prefix[target] = iid
        else:
            exact[target] = iid
    return exact, prefix, status


SRC_BASENAME_HINTS = {
    "coreerrors": "core.errors",
    "basic": "core.basic",
    "singleton": "core.singleton",
    "symbol": "core.symbol",
    "numbers": "core.numbers",
    "float": "core.numbers",
    "mpf": "core.numbers",
    "mpfc": "core.numbers",
    "numval": "core.numbers",
    "numeric_sign": "core.numbers",
    "expr": "core.expr",
    "add": "core.add",
    "mul": "core.mul",
    "power": "core.power",
    "evalf": "core.evalf",
    "expand": "expand",
}


def map_file(file_rel, exact, prefix):
    """Map a source/header path to (interface id or "", package label)."""
    if file_rel in exact:
        iid = exact[file_rel]
        return iid, iid
    if file_rel.startswith("include/symcpp/"):
        best = ""
        for pref in prefix:
            if file_rel.startswith(pref) and len(pref) > len(best):
                best = pref
        if best:
            iid = prefix[best]
            return iid, iid
        rest = file_rel[len("include/symcpp/"):]
        pkg = "/".join(rest.split("/")[:2]) if "/" in rest else rest
        return "", pkg
    if file_rel.startswith("src/"):
        rest = file_rel[len("src/"):]
        if rest.startswith("capi/"):
            return "capi", "capi"
        cand_header = "include/symcpp/" + rest[:-4] + ".hpp" if rest.endswith(".cpp") else ""
        if cand_header and cand_header in exact:
            iid = exact[cand_header]
            return iid, iid
        # directory-based targets (functions/elementary/, ntheory/, simplify/, ...)
        cdir = cand_header.rsplit("/", 1)[0] + "/" if "/" in cand_header else ""
        best = ""
        for pref in prefix:
            if cdir.startswith(pref) and len(pref) > len(best):
                best = pref
        if best:
            iid = prefix[best]
            return iid, iid
        base = os.path.splitext(os.path.basename(rest))[0]
        if rest.startswith("core/"):
            if base.startswith("assumptions"):
                return "core.assumptions", "core.assumptions"
            if base in SRC_BASENAME_HINTS:
                iid = SRC_BASENAME_HINTS[base]
                return iid, iid
            return "", "core"
        pkg_parts = rest.split("/")[:-1]
        pkg = ".".join(pkg_parts[:2]) if len(pkg_parts) > 1 else (pkg_parts[0] if pkg_parts else "")
        return "", pkg
    return "", ""


def build_graph(root):
    files, texts, funcs = collect_functions(root)
    exact, prefix, iface_status = load_interface_map()
    by_name = defaultdict(list)
    by_bare = defaultdict(list)
    for idx, f in enumerate(funcs):
        by_name[f["name"]].append(idx)
        by_bare[f["bare"]].append(idx)

    call_re = re.compile(
        r"(?<![A-Za-z0-9_])(?:::)?([A-Za-z_]\w*(?:\s*::\s*[A-Za-z_]\w*)*)\s*\("
    )

    def package_of(file_rel):
        rel = file_rel
        if rel.startswith("include/symcpp/"):
            rel = rel[len("include/symcpp/"):]
        elif rel.startswith("src/"):
            rel = rel[len("src/"):]
        parts = rel.split("/")
        return parts[0] if len(parts) > 1 else ""

    def resolve(name, caller_idx):
        if name.startswith("::"):
            name = name[2:]
        if name.startswith("symcpp::"):
            name = name[len("symcpp::"):]
        parts = name.split("::")
        if parts[0] in BUILTIN_PREFIXES or name in SKIP_CALLS:
            return []
        caller = funcs[caller_idx]
        if len(parts) > 1:
            cand = by_name.get(name)
            if cand:
                if len(cand) > 1:
                    same_file = [i for i in cand if funcs[i]["file"] == caller["file"]]
                    if same_file:
                        cand = same_file
                    else:
                        same_pkg = [i for i in cand if package_of(funcs[i]["file"]) == package_of(caller["file"])]
                        if same_pkg:
                            cand = same_pkg
                return cand
            suffix_matches = [i for i, f in enumerate(funcs) if f["name"].endswith("::" + name)]
            if len(suffix_matches) == 1:
                return suffix_matches
            return []
        cand = by_bare.get(name, [])
        if not cand:
            return []
        if len(cand) == 1:
            return cand
        caller_cls = caller["cls"]
        if caller_cls:
            same_cls = [i for i in cand if funcs[i]["cls"] == caller_cls]
            if same_cls:
                return same_cls
        same_file = [i for i in cand if funcs[i]["file"] == caller["file"]]
        if same_file:
            return same_file
        cpkg = package_of(caller["file"])
        same_pkg = [i for i in cand if package_of(funcs[i]["file"]) == cpkg]
        if len(same_pkg) == 1:
            return same_pkg
        if same_pkg and all(funcs[i]["cls"] == funcs[same_pkg[0]]["cls"] for i in same_pkg):
            return same_pkg
        return []

    edges = set()
    unresolved_calls = 0
    for idx, f in enumerate(funcs):
        body = texts[f["file"]][f["start"] + 1:f["end"]]
        for m in call_re.finditer(body):
            raw = re.sub(r"\s*", "", m.group(1))
            if not raw or raw in SKIP_CALLS:
                continue
            if raw.split("::")[0] in BUILTIN_PREFIXES:
                continue
            targets = resolve(raw, idx)
            if not targets:
                unresolved_calls += 1
                continue
            for j in targets:
                if j != idx:
                    edges.add((j, idx))  # dependency (callee) -> caller

    # Strongly connected components over the raw call graph (Kosaraju).
    n = len(funcs)
    adj = defaultdict(list)
    radj = defaultdict(list)
    for a, b in sorted(edges):
        adj[a].append(b)
        radj[b].append(a)
    seen = [False] * n
    order = []
    for s in range(n):
        if seen[s]:
            continue
        stack = [(s, 0)]
        seen[s] = True
        while stack:
            v, i = stack[-1]
            if i < len(adj[v]):
                w = adj[v][i]
                stack[-1] = (v, i + 1)
                if not seen[w]:
                    seen[w] = True
                    stack.append((w, 0))
            else:
                order.append(v)
                stack.pop()
    comp = [-1] * n
    comps = []
    for s in reversed(order):
        if comp[s] != -1:
            continue
        cid = len(comps)
        nodes = []
        st = [s]
        comp[s] = cid
        while st:
            v = st.pop()
            nodes.append(v)
            for w in radj[v]:
                if comp[w] == -1:
                    comp[w] = cid
                    st.append(w)
        comps.append(nodes)

    acyclic_edges = []
    omitted_cycle_edges = 0
    for a, b in sorted(edges):
        if comp[a] == comp[b]:
            omitted_cycle_edges += 1
        else:
            acyclic_edges.append((a, b))

    # Longest-path layers on the acyclic dependency -> caller graph.
    dag_adj = [[] for _ in range(n)]
    indeg = [0] * n
    for a, b in acyclic_edges:
        dag_adj[a].append(b)
        indeg[b] += 1
    q = deque(i for i in range(n) if indeg[i] == 0)
    layers = [0] * n
    processed = 0
    while q:
        u = q.popleft()
        processed += 1
        for v in dag_adj[u]:
            if layers[v] < layers[u] + 1:
                layers[v] = layers[u] + 1
            indeg[v] -= 1
            if indeg[v] == 0:
                q.append(v)
    if processed != n:
        raise SystemExit("gen_function_dag: graph still contains a cycle")

    # Build final node records, map interface/status/module, sort deterministically.
    records = []
    for idx, f in enumerate(funcs):
        iface, module = map_file(f["file"], exact, prefix)
        status = iface_status.get(iface, "done") if iface else "done"
        if not status:
            status = "done"
        sig = f["header"]
        if len(sig) > 160:
            sig = sig[:157] + "..."
        records.append({
            "name": f["name"],
            "file": f["file"],
            "line": f["line"],
            "sig": sig,
            "iface": iface,
            "module": module,
            "status": status,
            "layer": layers[idx],
            "_old": idx,
        })
    records.sort(key=lambda r: (r["layer"], r["module"], r["file"], r["line"], r["name"], r["_old"]))
    old_to_new = {}
    for new_idx, r in enumerate(records):
        old_to_new[r.pop("_old")] = new_idx
    new_edges = sorted(
        [min(old_to_new[a], old_to_new[b]), max(old_to_new[a], old_to_new[b])]
        for a, b in acyclic_edges
    )
    # Re-check edge direction/layer invariant after sorting.
    for a, b in new_edges:
        if records[a]["layer"] >= records[b]["layer"]:
            raise SystemExit("gen_function_dag: edge violates layer order")
    stats = {
        "files": len(files),
        "functions": len(records),
        "edges": len(new_edges),
        "omitted_cycle_edges": omitted_cycle_edges,
        "nontrivial_sccs": sum(1 for c in comps if len(c) > 1),
        "layers": max(layers) + 1 if layers else 0,
        "unresolved_calls": unresolved_calls,
    }
    return {
        "schema": 1,
        "generator": "tools/gen_function_dag.py",
        "source": "symcpp include/ + src/ (C++ function/method definitions)",
        "stats": stats,
        "nodes": records,
        "edges": new_edges,
    }


def write_json(data, path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("{\n")
        fh.write('  "schema": %d,\n' % data["schema"])
        fh.write('  "generator": %s,\n' % json.dumps(data["generator"], ensure_ascii=False))
        fh.write('  "source": %s,\n' % json.dumps(data["source"], ensure_ascii=False))
        fh.write('  "stats": %s,\n' % json.dumps(data["stats"], ensure_ascii=False, sort_keys=True))
        fh.write('  "nodes": [\n')
        for i, node in enumerate(data["nodes"]):
            comma = "," if i + 1 < len(data["nodes"]) else ""
            fh.write("    %s%s\n" % (json.dumps(node, ensure_ascii=False, separators=(",", ":")), comma))
        fh.write("  ],\n")
        fh.write('  "edges": [\n')
        edges = data["edges"]
        for i in range(0, len(edges), 12):
            chunk = edges[i:i + 12]
            text = ",".join("[%d,%d]" % (a, b) for a, b in chunk)
            comma = "," if i + 12 < len(edges) else ""
            fh.write("    %s%s\n" % (text, comma))
        fh.write("  ]\n")
        fh.write("}\n")


def main():
    parser = argparse.ArgumentParser(description="Generate the function-level DAG JSON for symc3page.")
    parser.add_argument("--symcpp", default=DEFAULT_SYMCPP, help="path to the symcpp checkout")
    parser.add_argument("--out", default=DEFAULT_OUT, help="output JSON path")
    args = parser.parse_args()
    root = os.path.abspath(args.symcpp)
    if not os.path.isdir(os.path.join(root, "include")) or not os.path.isdir(os.path.join(root, "src")):
        raise SystemExit("gen_function_dag: %s does not look like a symcpp checkout" % root)
    data = build_graph(root)
    write_json(data, os.path.abspath(args.out))
    st = data["stats"]
    print("wrote %s: %d functions, %d edges, %d files, %d layers "
          "(omitted %d cycle edges in %d SCCs)" % (
              os.path.relpath(os.path.abspath(args.out), REPO_ROOT),
              st["functions"], st["edges"], st["files"], st["layers"],
              st["omitted_cycle_edges"], st["nontrivial_sccs"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
