/* SymC++ function-level dependency DAG renderer.
 * Used by the standalone function-dag.html page (opened in a new tab from
 * progress.html).  Reads window.SYMCPP_FUNCTION_DAG (written by
 * tools/build.py from progress/function_dag.json) and renders an SVG into
 * the given container.  Plain ES5, no external libraries. */
(function () {
  "use strict";

  function esc(value) {
    return String(value)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function shortLabel(name) {
    if (name.length <= 25) return name;
    return name.slice(0, 24) + "\u2026";
  }

  function anchorFor(iface) {
    return "if-" + String(iface).replace(/[^A-Za-z0-9_-]/g, "-");
  }

  window.symcppRenderFunctionDag = function (container) {
    var data = window.SYMCPP_FUNCTION_DAG;
    if (!container) throw new Error("missing function DAG container");
    if (!data || !data.nodes || !data.edges) {
      throw new Error("missing function DAG data");
    }

    var nodes = data.nodes;
    var edges = data.edges;
    // Natural, readable card layout.  The page scrolls instead of squeezing
    // the graph into the viewport.
    var W = 208;
    var H = 30;
    var GX = 32;
    var GY = 24;
    var LGAP = 110;
    var PAD = 40;
    var MAX_COLS = 25;

    var maxLayer = 0;
    var i;
    for (i = 0; i < nodes.length; ++i) {
      if (nodes[i].layer > maxLayer) maxLayer = nodes[i].layer;
    }
    var byLayer = [];
    for (i = 0; i <= maxLayer; ++i) byLayer.push([]);
    for (i = 0; i < nodes.length; ++i) {
      var layer = nodes[i].layer;
      if (layer < 0 || layer > maxLayer) layer = 0;
      byLayer[layer].push(i);
    }
    var maxCount = 1;
    for (i = 0; i < byLayer.length; ++i) {
      if (byLayer[i].length > maxCount) maxCount = byLayer[i].length;
    }
    var colsGlobal = Math.min(MAX_COLS, maxCount);
    if (colsGlobal < 1) colsGlobal = 1;
    var contentW = colsGlobal * (W + GX) - GX;
    var positions = new Array(nodes.length);
    var y = PAD;
    for (var l = 0; l <= maxLayer; ++l) {
      var rowNodes = byLayer[l];
      var count = rowNodes.length;
      var cols = Math.min(colsGlobal, count || 1);
      var rows = Math.max(1, Math.ceil(count / cols));
      var rowW = cols * (W + GX) - GX;
      var startX = PAD + (contentW - rowW) / 2;
      for (var k = 0; k < count; ++k) {
        var idx = rowNodes[k];
        var col = k % cols;
        var row = Math.floor(k / cols);
        positions[idx] = [startX + col * (W + GX), y + row * (H + GY)];
      }
      y += rows * (H + GY) - GY + LGAP;
    }
    var svgW = contentW + 2 * PAD;
    var svgH = y - LGAP + PAD;

    var statusLabel = {
      done: container.getAttribute("data-status-done") || "done",
      active: container.getAttribute("data-status-active") || "active",
      todo: container.getAttribute("data-status-todo") || "todo"
    };
    var statusFill = {
      done: ["#3B5526", "#2c411d", "#ffffff"],
      active: ["#81B953", "#3B5526", "#ffffff"],
      todo: ["#fbfbf8", "#9aa78f", "#444444"]
    };

    var progressHref = container.getAttribute("data-progress-href") || "";
    var title = container.getAttribute("data-title") || "SymC++ function-level dependency DAG";
    var out = [];
    out.push('<svg xmlns="http://www.w3.org/2000/svg" width="' + svgW + '" height="' + svgH +
      '" viewBox="0 0 ' + svgW + ' ' + svgH + '" role="img" aria-label="' + esc(title) + '">');
    out.push('<title>' + esc(title) + '</title>');
    out.push('<rect x="0" y="0" width="' + svgW + '" height="' + svgH + '" fill="#fbfcf9"/>');

    // Edges first (background layer): dependency (top) -> caller (bottom).
    // All edges are emitted as two combined paths so the browser does not
    // have to create nearly 7000 separate SVG nodes.
    var edgeD = [];
    var arrowD = [];
    for (i = 0; i < edges.length; ++i) {
      var a = edges[i][0];
      var b = edges[i][1];
      var pa = positions[a];
      var pb = positions[b];
      if (!pa || !pb) continue;
      var x1 = pa[0] + W / 2;
      var y1 = pa[1] + H;
      var x2 = pb[0] + W / 2;
      var y2 = pb[1] - 2;
      if (y2 <= y1) continue;
      var cy = Math.max(10, (y2 - y1) * 0.5);
      edgeD.push("M" + x1.toFixed(1) + "," + y1.toFixed(1) +
        " C" + x1.toFixed(1) + "," + (y1 + cy).toFixed(1) + " " +
        x2.toFixed(1) + "," + (y2 - cy).toFixed(1) + " " +
        x2.toFixed(1) + "," + y2.toFixed(1));
      arrowD.push("M" + x2.toFixed(1) + "," + (y2 + 0.5).toFixed(1) +
        " L" + (x2 - 3.6).toFixed(1) + "," + (y2 - 6.4).toFixed(1) +
        " L" + (x2 + 3.6).toFixed(1) + "," + (y2 - 6.4).toFixed(1) + " Z");
    }
    if (edgeD.length) {
      out.push('<path class="edge" fill="none" stroke="#7a8a6a" stroke-width="0.9" stroke-opacity="0.24" d="' +
        edgeD.join(" ") + '"/>');
      out.push('<path class="edge-arrow" fill="#7a8a6a" fill-opacity="0.36" stroke="none" d="' +
        arrowD.join(" ") + '"/>');
    }

    // Nodes.
    for (i = 0; i < nodes.length; ++i) {
      var n = nodes[i];
      var pos = positions[i];
      if (!pos) continue;
      var st = n.status;
      if (!statusFill[st]) st = "done";
      var colors = statusFill[st];
      var tip = n.name + "\n" + n.file + ":" + n.line;
      if (n.sig) tip += "\n" + n.sig;
      if (n.iface) {
        tip += "\n" + n.iface + " / " + (statusLabel[st] || st);
      } else if (n.module) {
        tip += "\n" + n.module + " / " + (statusLabel[st] || st);
      }
      out.push('<g class="node node-' + st + '">');
      out.push('<title>' + esc(tip) + '</title>');
      if (n.iface) {
        var href = progressHref ? progressHref + "#" + anchorFor(n.iface) : "#" + anchorFor(n.iface);
        out.push('<a href="' + esc(href) + '">');
      }
      out.push('<rect x="' + pos[0].toFixed(1) + '" y="' + pos[1].toFixed(1) +
        '" width="' + W + '" height="' + H + '" rx="3" ry="3" fill="' + colors[0] +
        '" stroke="' + colors[1] + '" stroke-width="1"/>');
      out.push('<text x="' + (pos[0] + W / 2).toFixed(1) + '" y="' + (pos[1] + 19.5).toFixed(1) +
        '" text-anchor="middle" fill="' + colors[2] + '">' +
        esc(shortLabel(n.name)) + '</text>');
      if (n.iface) out.push('</a>');
      out.push('</g>');
    }
    out.push('</svg>');
    container.innerHTML = out.join("");
    container.setAttribute("data-rendered", "1");
    return true;
  };
})();
