(function () {
  "use strict";

  // Set this to your GitHub repository address after you create it, for example
  // "https://github.com/your-name/counterfactual". Leave it empty to show plain text instead.
  var REPO_URL = "";

  // The upload service is part of this same site (the /api/analyze function), so leave this empty.
  // Set it only if you host the service somewhere else, for example "https://my-service.example.com".
  var API_URL = window.API_URL_OVERRIDE !== undefined ? window.API_URL_OVERRIDE : "";

  var MINUS = "\u2212";
  var DATA = null;
  var state = { ex: 0, revealed: {}, guess: {}, guessMade: {}, drift: {}, fool: 0, userEx: null, userChecks: null, file: null };

  function $(s) { return document.querySelector(s); }
  function isUserTab() { return state.ex === DATA.examples.length; }
  function cur() { return isUserTab() ? state.userEx : DATA.examples[state.ex]; }
  function sign(x, d) {
    var a = Math.abs(x).toFixed(d);
    return (Number(a) === 0 ? "" : (x > 0 ? "+" : MINUS)) + a;
  }
  function val(ex, x, d) {
    return ex.is_log ? sign(x, d == null ? 1 : d) + "%" : sign(x, d == null ? 2 : d) + " " + ex.unit_word;
  }
  function driftParts(ex) {
    var u = ex.drift_unit, k = u.indexOf(" per ");
    return { short: u.slice(0, k), per: u.slice(k), d: ex.is_log ? 1 : 2 };
  }
  function driftText(ex, x) { var p = driftParts(ex); return sign(x, p.d) + p.short + p.per; }
  function guessText(ex, g) { return ex.guess.unit === "%" ? sign(g, 0) + "%" : sign(g, 1) + " " + ex.unit_word; }
  function frac(ex, v) {
    var a = ex.grid[0].drift, b = ex.grid[ex.grid.length - 1].drift;
    return Math.min(1, Math.max(0, (v - a) / (b - a)));
  }
  function setText(sel, t) { $(sel).textContent = t; }
  function setHTML(sel, h) { $(sel).innerHTML = h; }

  /* ---------- tabs and intro ---------- */
  function renderTabs() {
    var names = DATA.examples.map(function (e) { return e.tab; }).concat(["Try your own data"]);
    setHTML("#tabs", names.map(function (t, i) {
      return '<button class="tab" data-ex="' + i + '"' + (i === state.ex ? ' aria-current="true"' : "") + ">" + t + "</button>";
    }).join(""));
  }

  function renderResult() {
    renderAnswer(); renderDriftIntro(); setupDrift(); renderChecks(); renderFool(); renderValidation(); renderAnalyst();
    drawChart(); updateDrift();
  }

  function render() {
    renderTabs();
    if (isUserTab()) return renderUserTab();
    $("#upload").hidden = true;
    var ex = cur();
    setText("#question", ex.question);
    setText("#context", ex.context);
    var revealed = !!state.revealed[state.ex];
    $("#guess").hidden = revealed;
    $("#result").hidden = !revealed;
    if (!revealed) { renderGuess(); return; }
    renderResult();
  }

  function renderUserTab() {
    var ex = state.userEx;
    setText("#question", ex ? ex.question : "Try your own data");
    setText("#context", ex ? ex.context : "Upload a table with one row per unit and period, such as a region and a year. The tool works out which columns are which, checks that the data fits, and runs the same analysis as the examples.");
    $("#guess").hidden = true;
    $("#upload").hidden = false;
    $("#result").hidden = !ex;
    state.revealed[state.ex] = !!ex;
    checkService();
    if (ex) renderResult();
  }

  /* ---------- guess ---------- */
  function renderGuess() {
    var ex = cur(), g = ex.guess, r = $("#guess-range");
    r.min = g.min; r.max = g.max; r.step = g.step;
    var v = state.guess[state.ex] == null ? 0 : state.guess[state.ex];
    r.value = v;
    setText("#guess-prompt", "By how much do you think the policy changed this outcome? Drag to your best guess, then see what the data say.");
    setText("#guess-min", guessText(ex, g.min));
    setText("#guess-max", guessText(ex, g.max));
    updateGuess();
  }
  function updateGuess() {
    var ex = cur(), v = parseFloat($("#guess-range").value);
    state.guess[state.ex] = v;
    setText("#guess-value", "My guess: " + guessText(ex, v));
    $("#guess-range").setAttribute("aria-valuetext", guessText(ex, v));
  }

  /* ---------- answer ---------- */
  function renderAnswer() {
    var ex = cur();
    setText("#verdict", ex.verdict_label);
    setText("#answer", ex.answer);
    var parts = [];
    if (state.guessMade[state.ex]) {
      parts.push("You guessed " + guessText(ex, state.guess[state.ex]) + ". The estimate is " + val(ex, ex.effect) + ".");
    }
    if (ex.truth != null) {
      var diff = ex.standard.effect - ex.truth;
      parts.push("The true effect is <strong>" + val(ex, ex.truth) + "</strong>, which we know because this data is simulated. This tool estimated <strong>" +
        val(ex, ex.effect) + "</strong>. The standard method estimated <strong>" + val(ex, ex.standard.effect) + "</strong>, which is " +
        Math.abs(diff).toFixed(2) + " too " + (diff < 0 ? "low" : "high") + ".");
    } else if (ex.standard.misleading) {
      parts.push("The standard method gives " + val(ex, ex.standard.effect) + ", which differs from this estimate because staggered adoption can bias it.");
    } else {
      parts.push("The standard method gives " + val(ex, ex.standard.effect) + ", close to this estimate.");
    }
    if (isUserTab() && state.userChecks) {
      var w = state.userChecks.filter(function (c) { return c.level === "warn"; }).length;
      if (w) parts.push("The data checks raised " + w + (w === 1 ? " warning" : " warnings") + ", listed below the result.");
    }
    setHTML("#reveal-line", parts.join(" "));
  }

  /* ---------- hidden drift ---------- */
  function renderDriftIntro() {
    var ex = cur();
    setText("#drift-intro", "Suppose the adopting " + ex.entity + " were already drifting up or down each " + ex.period +
      " for reasons unrelated to the policy. Drag the slider to try a drift and see what is left of the effect.");
    setText("#chart-caption", ex.outcome_label + ", average across the " + ex.n_treated + " " + ex.entity + " that adopted.");
  }

  // The estimate and both chart lines are linear in the drift, so interpolating between exported points is accurate.
  function at(ex, d) {
    var gr = ex.grid, n = gr.length;
    if (d <= gr[0].drift) d = gr[0].drift;
    if (d >= gr[n - 1].drift) d = gr[n - 1].drift;
    var i = 0;
    while (i < n - 2 && gr[i + 1].drift < d) i++;
    var p = gr[i], q = gr[i + 1], t = (d - p.drift) / (q.drift - p.drift);
    function L(x, y) { return x + (y - x) * t; }
    return { drift: d, est: L(p.est, q.est), lo: L(p.lo, q.lo), hi: L(p.hi, q.hi),
      actual: p.actual.map(function (v, k) { return L(v, q.actual[k]); }),
      expected: p.expected.map(function (v, k) { return L(v, q.expected[k]); }),
      compatible: !!ex.zone && d >= ex.zone[0] && d <= ex.zone[1] };
  }
  function curDrift() { var v = state.drift[state.ex]; return v == null ? 0 : v; }

  function setupDrift() {
    var ex = cur(), r = $("#drift-range"), a = ex.grid[0].drift, b = ex.grid[ex.grid.length - 1].drift;
    r.min = a; r.max = b; r.step = (b - a) / 400;
    r.value = curDrift();
    setText("#drift-min", driftText(ex, a));
    setText("#drift-max", driftText(ex, b));
    var zone = $("#zone");
    if (ex.zone) {
      zone.hidden = false;
      zone.style.setProperty("--f0", frac(ex, ex.zone[0]));
      zone.style.setProperty("--f1", frac(ex, ex.zone[1]));
    } else { zone.hidden = true; }
    var tb = $("#tick-break"), to = $("#tick-obs");
    tb.hidden = ex.breakeven == null;
    to.hidden = ex.observed_drift == null;
    if (ex.breakeven != null) {
      tb.style.setProperty("--f", frac(ex, ex.breakeven));
      setText("#tick-break-label", "Effect disappears at " + driftText(ex, ex.breakeven));
    }
    if (ex.observed_drift != null) {
      to.style.setProperty("--f", frac(ex, ex.observed_drift));
      setText("#tick-obs-label", "Earlier years suggest " + driftText(ex, ex.observed_drift));
    }
    var p = driftParts(ex);
    if (ex.zone && ex.range) {
      setHTML("#range-summary", "Across the drifts the data cannot rule out, from " + sign(ex.zone[0], p.d) + p.short + " to " +
        sign(ex.zone[1], p.d) + p.short + p.per + ", the effect could be anywhere from <strong>" + val(ex, ex.range[0]) +
        "</strong> to <strong>" + val(ex, ex.range[1]) + "</strong>.");
    } else {
      setText("#range-summary", "The data from before the policy rule out every drift we tried, which is a warning in itself.");
    }
  }

  function updateDrift() {
    var ex = cur(), d = parseFloat($("#drift-range").value);
    if (Math.abs(d) < (ex.grid[ex.grid.length - 1].drift * 0.004)) d = 0;
    state.drift[state.ex] = d;
    var g = at(ex, d), zero = d === 0;
    var head = zero ? "With no hidden drift, the effect is " : "At a drift of " + driftText(ex, d) + ", the effect is ";
    setHTML("#drift-readout", head + "<span>" + val(ex, g.est) + "</span> (range " + val(ex, g.lo) + " to " + val(ex, g.hi) + ").");
    setText("#drift-compat", zero ? "" : (g.compatible ? "The data from before the policy cannot rule this drift out."
      : "The data from before the policy argue against a drift this large."));
    $("#drift-range").setAttribute("aria-valuetext", driftText(ex, d) + ", effect " + val(ex, g.est));
    drawChart();
  }

  /* ---------- checks ---------- */
  var WORD = { pass: "Passed", warn: "Borderline", fail: "Failed" };
  function renderChecks() {
    var ex = cur(), rows = [];
    ex.checks.forEach(function (c) {
      var q, t;
      if (c.id === "pre_trend") {
        q = "Were adopting and other " + ex.entity + " moving together before the policy?";
        t = { pass: "Yes. Nothing in the earlier " + ex.period + "s suggests they were drifting apart.",
              warn: "There is a hint they were already drifting apart.",
              fail: "No. They were already drifting apart, so the estimate may be picking up that drift." }[c.status];
      } else {
        q = "Does a pretend policy two " + ex.period + "s earlier show an effect?";
        t = { pass: "No, which is what we want to see.", warn: "A faint one, which is a mild warning.",
              fail: "Yes, which suggests something other than the policy is moving the outcome." }[c.status];
      }
      rows.push('<div class="check"><p class="status ' + c.status + '">' + WORD[c.status] + '</p><div><p class="q">' + q + "</p><p>" + t + "</p></div></div>");
    });
    var s = ex.standard;
    rows.push('<div class="check"><p class="status info">' + (s.misleading ? "Misleading here" : "Agrees") + '</p><div><p class="q">Does the standard method give the same answer?</p><p>' +
      (s.misleading ? "No. It gives " + val(ex, s.effect) + " against " + val(ex, ex.effect) + " here, because policies that roll out in waves with uneven effects can bias it. The estimate above avoids that problem."
        : "Yes. It gives " + val(ex, s.effect) + ", close to the estimate above.") + "</p></div></div>");
    setHTML("#checks", rows.join(""));
  }

  /* ---------- try to fool the tool ---------- */
  function mildRow() {
    return DATA.validation.filter(function (r) { return r.label === "Mild hidden drift"; })[0];
  }
  function renderFool() {
    var ex = cur(), sec = $("#fool-section");
    sec.hidden = !ex.fool;
    if (!ex.fool) return;
    $("#fool-range").value = state.fool;
    updateFool();
    var m = mildRow();
    setText("#fool-note", "Added drift pushes the estimate up, and the checks do not always notice. In " + m.n + " simulated datasets with a mild hidden drift, the checks raised a problem " +
      m.raised + "% of the time. A clean result is not proof, so use the slider above as well.");
  }
  function updateFool() {
    var ex = cur(), i = parseInt($("#fool-range").value, 10), f = ex.fool[i];
    state.fool = i;
    var lead = f.drift === 0 ? "With nothing added" : "With " + f.drift.toFixed(0) + "% per year added";
    setText("#fool-value", f.drift === 0 ? "Drift added to adopting states: none" : "Drift added to adopting states: +" + f.drift.toFixed(0) + "% per year");
    setHTML("#fool-out",
      "<p><strong>" + lead + ",</strong> the estimate becomes <strong>" + val(ex, f.effect) + "</strong> (range " + val(ex, f.lo) + " to " + val(ex, f.hi) + ").</p>" +
      '<p>Trend check before the policy: <strong class="status ' + f.pre_status + '">' + WORD[f.pre_status] + "</strong>. Pretend-policy check: <strong class=\"status " + f.plc_status + '">' + WORD[f.plc_status] + "</strong>.</p>" +
      "<p>Verdict: <strong>" + f.verdict_label + "</strong></p>");
  }

  /* ---------- validation ---------- */
  function renderValidation() {
    var v = DATA.validation, n = v[0].n;
    setText("#validation-intro", "I tested the tool on simulated datasets where the true effect is known. Each row below is " + n + " datasets.");
    var head = '<tr><th>Situation</th><th>Real problem?</th><th class="n">Tool raised a problem</th><th class="n">Range contained the truth</th></tr>';
    var body = v.map(function (r) {
      return "<tr><td>" + r.label + "</td><td>" + (r.real ? "Yes" : "No") + '</td><td class="n">' + r.raised + '%</td><td class="n">' + r.covered + "%</td></tr>";
    }).join("");
    setHTML("#validation", head + body);
    var m = mildRow();
    setText("#validation-note", "Where there is no real problem, a raised problem is a false alarm. With a mild hidden drift the tool misses " + (100 - m.raised) +
      "% of cases, which is why the slider matters. The ranges run a little wide when effects differ across places.");
  }

  /* ---------- analyst detail ---------- */
  function renderAnalyst() {
    var ex = cur(), a = ex.analyst, p = driftParts(ex), sc = ex.is_log ? "log points" : ex.unit_word;
    var rows = [
      ["Estimated effect (" + sc + ")", a.att.toFixed(4)],
      ["Standard error", a.se.toFixed(4)],
      ["p-value", a.p.toFixed(3)],
      ["Standard method (" + sc + ")", a.twfe.toFixed(4)],
      ["Drift in the data before the policy", ex.observed_drift == null ? "not available" : sign(ex.observed_drift, p.d) + p.short + p.per + " (standard error " + ex.observed_drift_se.toFixed(p.d + 1) + ")"],
      ["Drift that erases the effect", ex.breakeven == null ? "not available" : driftText(ex, ex.breakeven)],
      ["Drifts not ruled out", ex.zone ? driftText(ex, ex.zone[0]) + " to " + driftText(ex, ex.zone[1]) : "none"]
    ].map(function (r) { return "<tr><td>" + r[0] + '</td><td class="n">' + r[1] + "</td></tr>"; }).join("");
    var es = a.event_study.map(function (e) {
      return '<tr><td>' + (e.rel > 0 ? "+" : e.rel < 0 ? MINUS : "") + Math.abs(e.rel) + '</td><td class="n">' + e.est.toFixed(4) + '</td><td class="n">' + e.se.toFixed(4) + "</td></tr>";
    }).join("");
    setHTML("#analyst-body",
      '<div class="scroll"><table><tr><th>Quantity</th><th class="n">Value</th></tr>' + rows + "</table></div>" +
      "<h3>Effect by " + ex.period + " since the policy (" + sc + ")</h3>" +
      '<div class="scroll"><table><tr><th>' + ex.period.charAt(0).toUpperCase() + ex.period.slice(1) + 's since</th><th class="n">Estimate</th><th class="n">Standard error</th></tr>' + es + "</table></div>" +
      "<h3>Method</h3><p>Effects are estimated with a two-step imputation method built for policies that start at different times, with standard errors clustered by " + ex.entity.replace(/s$/, "") + ". " +
      "The check before the policy regresses the outcome on unit and time effects plus lead indicators, using untreated observations only, and tests the leads jointly with a small-sample F test. " +
      "The pretend-policy check moves adoption two " + ex.period + "s earlier. The hidden-drift analysis removes a straight-line drift from adopting units and re-estimates. " +
      "Because the estimate is linear in the drift, the point where the effect reaches zero is exact. Drifts the data cannot rule out are those with a pre-trend p-value of at least 0.10, a rough guide and not a formal bound.</p>");
  }

  /* ---------- chart ---------- */
  function niceTicks(lo, hi, n) {
    var span = hi - lo || 1, raw = span / n, mag = Math.pow(10, Math.floor(Math.log10(raw))), f = raw / mag;
    var step = (f <= 1 ? 1 : f <= 2 ? 2 : f <= 5 ? 5 : 10) * mag;
    var t0 = Math.floor(lo / step) * step, t1 = Math.ceil(hi / step) * step, ticks = [];
    for (var v = t0; v <= t1 + step * 1e-6; v += step) ticks.push(Math.round(v * 1e6) / 1e6);
    return { ticks: ticks, lo: t0, hi: t1 };
  }

  function drawChart() {
    if (!DATA || !state.revealed[state.ex]) return;
    var ex = cur(), d = curDrift(), g = at(ex, d);
    var host = $("#chart"), W = Math.max(host.clientWidth || 800, 300), narrow = W < 560, H = narrow ? 330 : 410;
    var m = { l: narrow ? 50 : 62, r: narrow ? 84 : 172, t: 36, b: 58 };
    // Axis range: the drifts that matter (those the data cannot rule out, plus a margin), so the picture is not squeezed.
    var lo = 0, hi = 0, pad = ex.zone ? 0.35 * (ex.zone[1] - ex.zone[0]) : Infinity;
    ex.grid.forEach(function (p) {
      var near = !ex.zone || (p.drift >= ex.zone[0] - pad && p.drift <= ex.zone[1] + pad) || Math.abs(p.drift) < 1e-9;
      if (near) p.actual.concat(p.expected).forEach(function (v) { lo = Math.min(lo, v); hi = Math.max(hi, v); });
    });
    var T = niceTicks(lo, hi, 5), n = ex.rel.length;
    function X(i) { return m.l + (i / (n - 1)) * (W - m.l - m.r); }
    function Y(v) { return m.t + (1 - (v - T.lo) / (T.hi - T.lo)) * (H - m.t - m.b); }
    var unit = ex.is_log ? "%" : "";
    function tl(v) { return (v > 0 ? "+" : v < 0 ? MINUS : "") + Math.abs(v) + unit; }
    function path(arr) { return arr.map(function (v, k) { return (k ? "L" : "M") + X(k).toFixed(1) + "," + Y(v).toFixed(1); }).join(" "); }
    var off = g.actual.concat(g.expected).some(function (v) { return v < T.lo || v > T.hi; });
    var s = '<svg viewBox="0 0 ' + W + " " + H + '" role="img" aria-label="Line chart. ' + ex.outcome_label + ". At a hidden drift of " +
      driftText(ex, d) + ", the estimated effect is " + val(ex, g.est) + '.">';
    s += '<defs><clipPath id="plot"><rect x="' + m.l + '" y="' + m.t + '" width="' + (W - m.l - m.r) + '" height="' + (H - m.t - m.b) + '"/></clipPath></defs>';
    T.ticks.forEach(function (v) {
      s += '<line class="' + (v === 0 ? "zeroline" : "gridline") + '" x1="' + m.l + '" x2="' + (W - m.r) + '" y1="' + Y(v).toFixed(1) + '" y2="' + Y(v).toFixed(1) + '"/>';
      s += '<text x="' + (m.l - 10) + '" y="' + (Y(v) + 4).toFixed(1) + '" text-anchor="end">' + tl(v) + "</text>";
    });
    ex.rel.forEach(function (r, k) {
      s += '<text x="' + X(k).toFixed(1) + '" y="' + (H - m.b + 24) + '" text-anchor="middle">' + (r > 0 ? "+" : r < 0 ? MINUS : "") + Math.abs(r) + "</text>";
    });
    s += '<text x="' + ((m.l + W - m.r) / 2) + '" y="' + (H - 10) + '" text-anchor="middle">' + ex.x_title + "</text>";
    var i1 = ex.rel.indexOf(-1), lawX = (X(i1) + X(i1 + 1)) / 2;
    s += '<line class="lawline" x1="' + lawX.toFixed(1) + '" x2="' + lawX.toFixed(1) + '" y1="' + m.t + '" y2="' + (H - m.b) + '"/>';
    s += '<text class="t-event" x="' + lawX.toFixed(1) + '" y="' + (m.t - 12) + '" text-anchor="middle">' + ex.event_label + "</text>";
    var top = [], bottom = [];
    for (var k = i1; k < n; k++) { top.push(X(k).toFixed(1) + "," + Y(g.actual[k]).toFixed(1)); }
    for (var j = n - 1; j >= i1; j--) { bottom.push(X(j).toFixed(1) + "," + Y(g.expected[j]).toFixed(1)); }
    s += '<g clip-path="url(#plot)"><polygon class="gap" points="' + top.concat(bottom).join(" ") + '"/>';
    s += '<path class="line-expected" d="' + path(g.expected) + '"/><path class="line-actual" d="' + path(g.actual) + '"/>';
    g.actual.forEach(function (v, kk) { s += '<circle class="dot" cx="' + X(kk).toFixed(1) + '" cy="' + Y(v).toFixed(1) + '" r="3.5"/>'; });
    s += "</g>";
    if (off) s += '<text x="' + (m.l + 8) + '" y="' + (m.t + 16) + '">Part of the line is off the chart</text>';
    // direct labels, then the effect note in whichever corner of the right margin is clear
    var ya = Math.min(Math.max(Y(g.actual[n - 1]), m.t), H - m.b), ye = Math.min(Math.max(Y(g.expected[n - 1]), m.t), H - m.b);
    if (Math.abs(ya - ye) < 36) { var mid = (ya + ye) / 2, up = ya < ye; ya = mid + (up ? -18 : 18); ye = mid + (up ? 18 : -18); }
    var lx = X(n - 1) + 12;
    s += '<text class="t-actual" x="' + lx.toFixed(1) + '" y="' + (ya + 5).toFixed(1) + '">Actual</text>';
    if (narrow) {
      s += '<text class="t-expected" x="' + lx.toFixed(1) + '" y="' + (ye + 5).toFixed(1) + '">Expected</text>';
    } else {
      s += '<text class="t-expected" x="' + lx.toFixed(1) + '" y="' + (ye - 3).toFixed(1) + '">Expected</text>';
      s += '<text class="t-expected" x="' + lx.toFixed(1) + '" y="' + (ye + 14).toFixed(1) + '">without the ' + ex.policy_word + "</text>";
    }
    var ny = m.t + 2, best = -1;
    for (var cand = m.t + 2; cand <= H - m.b - 36; cand += 6) {
      var score = Math.min(Math.abs(cand + 17 - ya), Math.abs(cand + 17 - ye));
      if (score > best) { best = score; ny = cand; }
    }
    s += '<rect class="gap" x="' + lx.toFixed(1) + '" y="' + ny + '" width="14" height="14"/>';
    s += '<text class="t-gap" x="' + (lx + 22).toFixed(1) + '" y="' + (ny + 12) + '">' + (narrow ? "Effect" : "Estimated effect") + "</text>";
    s += '<text class="t-gap" x="' + (lx + 22).toFixed(1) + '" y="' + (ny + 30) + '">' + (narrow && !ex.is_log ? sign(g.est, 2) : val(ex, g.est)) + "</text>";
    host.innerHTML = s + "</svg>";
  }

  /* ---------- upload ---------- */
  function parseCSV(text) {
    var nl = text.indexOf("\n"), first = text.slice(0, nl === -1 ? text.length : nl);
    var count = function (ch) { return first.split(ch).length - 1; };
    var delim = ",";
    if (count(";") > count(delim)) delim = ";";
    if (count("\t") > count(delim)) delim = "\t";
    var rows = [], row = [], cell = "", q = false, i = text.charCodeAt(0) === 0xFEFF ? 1 : 0, c;
    function endRow() { row.push(cell); cell = ""; if (row.length > 1 || row[0] !== "") rows.push(row); row = []; }
    for (; i < text.length; i++) {
      c = text[i];
      if (q) { if (c === '"') { if (text[i + 1] === '"') { cell += '"'; i++; } else q = false; } else cell += c; }
      else if (c === '"') q = true;
      else if (c === delim) { row.push(cell); cell = ""; }
      else if (c === "\n" || c === "\r") { if (c === "\r" && text[i + 1] === "\n") i++; endRow(); }
      else cell += c;
    }
    if (cell !== "" || row.length) endRow();
    return { headers: (rows[0] || []).map(function (h) { return h.trim(); }), rows: rows.slice(1) };
  }

  function columnStats(headers, rows) {
    var stats = {};
    headers.forEach(function (h, j) {
      var seen = new Set(), n = 0, num = 0, intg = 0, mn = Infinity, mx = -Infinity, miss = 0;
      rows.forEach(function (r) {
        var v = r[j] === undefined ? "" : r[j].trim();
        if (v === "") { miss++; return; }
        n++;
        if (seen.size < 2000) seen.add(v);
        var x = Number(v);
        if (isFinite(x)) { num++; if (x % 1 === 0) intg++; if (x < mn) mn = x; if (x > mx) mx = x; }
      });
      stats[h] = { n: n, missing: miss, distinct: seen.size, numeric_frac: n ? num / n : 0, integer_frac: num ? intg / num : 0, min: num ? mn : null, max: num ? mx : null };
    });
    return stats;
  }

  function api(body) {
    return fetch(API_URL.replace(/\/$/, "") + "/api/analyze", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) })
      .catch(function () { throw new Error("network"); })
      .then(function (r) {
        return r.json().catch(function () { throw new Error("unavailable"); }).then(function (j) {
          if (!r.ok) throw new Error(j.error || "unavailable");
          return j;
        });
      });
  }
  function serviceError(e) {
    if (e.message === "network") return "The analysis service did not respond. Try again in a minute.";
    if (e.message === "unavailable") return "The analysis service is not available on this site right now. The two examples work without it.";
    return e.message;
  }
  var serviceChecked = false;
  function checkService() {
    if (serviceChecked) return;
    serviceChecked = true;
    var note = $("#service-status");
    function show(msg) { note.hidden = false; note.textContent = msg; }
    fetch(API_URL.replace(/\/$/, "") + "/api/analyze")
      .catch(function () { throw new Error("network"); })
      .then(function (r) {
        return r.text().then(function (txt) {
          var j = null;
          try { j = JSON.parse(txt); } catch (e) { j = null; }
          if (!j || (j.status !== "ok" && j.status !== "error")) {
            show("The analysis service is not available on this site (the server answered HTTP " + r.status + ": " +
              txt.replace(/\s+/g, " ").trim().slice(0, 90) + "). The two examples work without it.");
          } else if (j.status === "error") {
            show("The analysis service could not start (" + j.engine_error + "). Uploads will not work until this is fixed.");
          } else if (j.engine_ready === false) {
            show("The analysis service started, but its engine did not load (" + j.engine_error + "). Uploads will not work until this is fixed.");
          }
        });
      })
      .catch(function (e) { show(serviceError(e)); });
  }
  function status(msg) { setText("#upload-status", msg || ""); }
  function fillMapping(r) {
    var f = state.file, m = r.mapping;
    [["unit", "#map-unit"], ["time", "#map-time"], ["outcome", "#map-outcome"], ["treat", "#map-treat"]].forEach(function (pair) {
      var sel = $(pair[1]);
      sel.innerHTML = "";
      f.headers.forEach(function (h) { var o = document.createElement("option"); o.value = h; o.textContent = h; sel.appendChild(o); });
      sel.value = m[pair[0]];
    });
    document.querySelector('input[name="treat-kind"][value="' + m.treat_kind + '"]').checked = true;
    $("#map-source").textContent = (r.source === "ai"
      ? "Suggested by AI from the column names and 8 sample rows, then checked against your whole file by code. "
      : "Suggested by simple rules, because AI suggestions are not switched on for this service. ") + "Change any column that looks wrong." + (r.note ? " " + r.note : "");
    $("#mapping").hidden = false;
  }

  function useText(name, text) {
    var t = parseCSV(text);
    state.userEx = null;
    if (t.headers.length < 4 || t.rows.length < 10) { status("That does not look like a table with at least four columns and ten rows."); return; }
    state.file = { name: name, text: text, headers: t.headers, rows: t.rows };
    setText("#file-info", name + ": " + t.rows.length.toLocaleString("en-GB") + " rows, " + t.headers.length + " columns.");
    $("#mapping").hidden = true;
    $("#data-checks").hidden = true;
    if (isUserTab()) render();
    status("Looking at the columns...");
    api({ action: "map", headers: t.headers, sample: t.rows.slice(0, 8), stats: columnStats(t.headers, t.rows) })
      .then(function (r) { status(""); fillMapping(r); })
      .catch(function (e) { status(serviceError(e)); });
  }

  function onFile(file) {
    if (!file) return;
    if (file.size > 4000000) { status("That file is larger than 4 MB. Try reducing it to one row per unit and period."); return; }
    var reader = new FileReader();
    reader.onload = function () { useText(file.name, String(reader.result)); };
    reader.readAsText(file);
  }

  function renderDataChecks(list) {
    var host = $("#data-check-list"), word = { pass: "Passed", warn: "Warning", fail: "Failed" };
    host.innerHTML = "";
    list.forEach(function (c) {
      var row = document.createElement("div"), st = document.createElement("p"), body = document.createElement("div"), tx = document.createElement("p");
      row.className = "check"; st.className = "status " + c.level; st.textContent = word[c.level] || c.level; tx.textContent = c.text;
      body.appendChild(tx); row.appendChild(st); row.appendChild(body); host.appendChild(row);
    });
    $("#data-checks").hidden = false;
  }

  function scrollTo(sel) { var el = $(sel); if (el && el.scrollIntoView) el.scrollIntoView(); }

  function runUpload() {
    var f = state.file;
    if (!f) return;
    var btn = $("#run-upload"), kind = document.querySelector('input[name="treat-kind"]:checked');
    btn.disabled = true;
    status("Running the analysis. This can take up to a minute.");
    api({ action: "run", csv: f.text,
      mapping: { unit: $("#map-unit").value, time: $("#map-time").value, outcome: $("#map-outcome").value, treat: $("#map-treat").value, treat_kind: kind ? kind.value : "" },
      options: { log: $("#opt-log").checked, outcome: $("#name-outcome").value, policy: $("#name-policy").value, entity: $("#name-entity").value, period: $("#name-period").value } })
      .then(function (r) {
        btn.disabled = false; status("");
        renderDataChecks(r.checks || []);
        state.userEx = r.ok && r.result ? r.result : null;
        state.userChecks = r.checks || [];
        state.drift[state.ex] = 0;
        render();
        scrollTo(state.userEx ? "#result" : "#data-checks");
      })
      .catch(function (e) { btn.disabled = false; status(serviceError(e)); });
  }

  function useSample() {
    fetch("sample_panel.csv").then(function (r) { return r.text(); }).then(function (t) {
      $("#name-outcome").value = "average price"; $("#name-policy").value = "the price cap";
      $("#name-entity").value = "regions"; $("#name-period").value = "year";
      useText("sample_panel.csv", t);
    }).catch(function () { status("The sample file could not be loaded."); });
  }

  /* ---------- events ---------- */
  document.addEventListener("click", function (e) {
    var t = e.target;
    if (t.matches(".tab")) { state.ex = parseInt(t.getAttribute("data-ex"), 10); render(); return; }
    if (t.id === "reveal") { state.revealed[state.ex] = true; state.guessMade[state.ex] = true; render(); return; }
    if (t.id === "skip") { state.revealed[state.ex] = true; state.guessMade[state.ex] = false; render(); return; }
    if (t.id === "use-sample") { useSample(); return; }
    if (t.id === "run-upload") { runUpload(); return; }
    if (t.id === "reset-drift") { $("#drift-range").value = 0; updateDrift(); return; }
    if (t.id === "jump-break") {
      var e2 = cur();
      if (e2.breakeven == null) return;
      $("#drift-range").value = e2.breakeven; updateDrift();
    }
  });
  document.addEventListener("input", function (e) {
    var id = e.target.id;
    if (id === "guess-range") updateGuess();
    else if (id === "drift-range") updateDrift();
    else if (id === "fool-range") updateFool();
  });
  document.addEventListener("change", function (e) { if (e.target.id === "file") onFile(e.target.files[0]); });
  var resizeTimer = null;
  window.addEventListener("resize", function () { clearTimeout(resizeTimer); resizeTimer = setTimeout(drawChart, 150); });

  function footer() {
    $("#repo-link").innerHTML = REPO_URL ? '<a href="' + REPO_URL + '">The code, tests and methods are on GitHub.</a>'
      : "The code, tests and methods are in the GitHub repository for this project.";
  }

  fetch("data.json").then(function (r) { return r.json(); }).then(function (d) {
    DATA = d; footer(); render();
  }).catch(function () {
    setText("#question", "The results could not be loaded.");
    setText("#context", "Reload the page. If this keeps happening, check that data.json is uploaded next to index.html.");
    $("#guess").hidden = true;
  });
})();
