/* Relief page: renders data/snapshot.json. All text from data goes through esc(). */
(function () {
  "use strict";

  var T = window.TicTime;

  function esc(v) {
    return String(v === null || v === undefined ? "" : v).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }
  function when(iso) {
    // House rule: the viewer's own zone by default, the zone always named, changed from the Time menu.
    if (!iso) { return ""; }
    if (T) { try { return T.format(iso, { year: true }); } catch (e) { /* fall through */ } }
    try { return new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short", timeZoneName: "short" }); } catch (e) { return iso; }
  }
  // Publisher dates with no time of day are shown as dates, never shifted into the viewer's zone.
  function day(d) { return d ? String(d).slice(0, 10) : ""; }
  function num(n) { return Number(n || 0).toLocaleString("en-US"); }
  function chf(n) { return "CHF " + Number(n || 0).toLocaleString("en-US", { maximumFractionDigits: 0 }); }
  function usd(n) {
    n = Number(n || 0);
    if (n >= 1e9) { return "USD " + (n / 1e9).toFixed(2) + " bn"; }
    if (n >= 1e6) { return "USD " + (n / 1e6).toFixed(1) + " m"; }
    return "USD " + n.toLocaleString("en-US", { maximumFractionDigits: 0 });
  }
  function chfShort(n) {
    n = Number(n || 0);
    if (n >= 1e9) { return "CHF " + (n / 1e9).toFixed(2) + " bn"; }
    if (n >= 1e6) { return "CHF " + (n / 1e6).toFixed(1) + " m"; }
    return chf(n);
  }
  function change(x) { return x === null || x === undefined ? "" : (x >= 0 ? "+" : "") + Math.round(x * 100) + "%"; }
  function pct(x) { return x === null || x === undefined ? "–" : Math.round(x * 100) + "%"; }
  function link(url, label) { return '<a href="' + esc(url) + '" rel="noopener">' + esc(label) + "</a>"; }

  // How far each row is checked, in plain words, from the row's own lane (as in relief/feed.py): an IFRC appeal,
  // a WHO notice or an OCHA plan is the publisher's own record (status reported, source grade A2); a ReliefWeb
  // disaster is ReliefWeb's listing; counts of appeals or posts are Relief's own measurement (status assessed).
  var CHECKED = {
    ifrc: ["Official record", "IFRC's own record of its appeal. Feed: status reported, source grade A2; event ladder verified, basis official."],
    who: ["Official record", "WHO's own notice, published after WHO verified the event. Feed: status reported, source grade A2; event ladder verified, basis official."],
    hapi: ["Official record", "OCHA's own plan figures (FTS and HPC); funding is what donors and agencies report to OCHA. Status reported, source grade A2; outside the event ladder."],
    reliefweb: ["Listed by ReliefWeb", "A disaster as ReliefWeb lists it, with its status. Status reported, source grade A2; outside the event ladder."],
    count: ["Measured", "Relief's own count, set against the place's own past. Status assessed; outside the event ladder."],
    price: ["Measured", "Relief's own medians of WFP's market prices, against the month before. Status assessed; outside the event ladder."],
    ecdc: ["Official listing", "ECDC's own entry for an outbreak it follows, often relaying a national authority's or WHO's report. Status reported, source grade A2; outside the event ladder."],
    index: ["Published index", "ACAPS's own INFORM Severity score, set by Relief against the country's past year. Status reported, source grade A2; outside the event ladder."]
  };
  function checked(kind) {
    var c = CHECKED[kind];
    return '<span class="badge" title="' + esc(c[1]) + '">' + esc(c[0]) + "</span>";
  }
  var CHECK_TH = "<th scope='col' title='How far the row is checked: Official record, Listed by ReliefWeb or Measured'>How checked</th>";
  // A measurement of the past, not a forecast: how often the place's own past rate would give a count this high.
  var CHANCE_TH = "<th scope='col' title='The chance of at least this many at the place&#39;s own past average (tail probability). The lower, the rarer. Not a forecast'>How rare at its past rate</th>";
  function rare(p) { return p < 0.001 ? "under 0.1%" : (p * 100).toFixed(1) + "%"; }
  function plural(n, one, many) { return num(n) + " " + (n === 1 ? one : many); }

  // A table of counts against the place's own past shows the rows marked unusual; the rest (the closest to the
  // threshold first) sit in a closed <details> under it, so a reader is not left to pick the one unusual row out
  // of fifteen. `rows` are already ordered and `row(r, hit)` draws one.
  function split(ids, head, rows, isHit, row, cap) {
    var hits = rows.filter(isHit), near = rows.filter(function (r) { return !isHit(r); }).slice(0, cap);
    function body(list, hit) { return head + "<tbody>" + list.map(function (r) { return row(r, hit); }).join("") + "</tbody>"; }
    document.getElementById(ids.none).hidden = hits.length > 0;
    document.getElementById(ids.box).hidden = !hits.length;
    document.getElementById(ids.table).innerHTML = hits.length ? body(hits, true) : "";
    document.getElementById(ids.rest).hidden = !near.length;
    document.getElementById(ids.sum).textContent = near.length ?
      "Not unusual, closest to the threshold first: " + plural(near.length, "country", "countries") : "";
    document.getElementById(ids.near).innerHTML = near.length ? body(near, false) : "";
  }

  var S, NAMES, appeals = [], notices = [], events = [], plans = [], disasters = [], prices = [], scores = [], filtered = [];
  function cname(c) { return NAMES[c] || c; }

  // "Current": IFRC marks it Active and its end date has not passed. IFRC keeps many appeals Active long after
  // their end date; those are listed in the table, marked, but left out of the totals and the funding chart.
  function current(a) { return a.status === "Active" && !a.past_end_date; }

  // A regional or global appeal (IFRC code with no country in it) is placed in its emergency's countries, as GO lists
  // them; GO's own country for it is where it is recorded, shown as such and never as the place it serves.
  function places(a) { return a.regional ? (a.countries || []) : [a.country]; }
  function placeCell(a) {
    if (a.country_from_code) {
      return esc(cname(a.country)) + ' <span class="muted small">' +
        esc(a.recorded_country ? "from its code; recorded under " + cname(a.recorded_country) : "from its code; no country recorded") + "</span>";
    }
    if (!a.regional) { return esc(cname(a.country)); }
    var ccs = places(a).map(cname);
    return esc(ccs.length || a.country ? "Multi-country: " + (ccs.join(", ") || "no country listed") : "No country listed") +
      ' <span class="muted small">' + esc("recorded under " + (a.country ? cname(a.country) : a.country_name_ifrc || "no country")) + "</span>";
  }

  function tiles() {
    var ea = appeals.filter(function (a) { return a.appeal_type === "Emergency Appeal" && current(a); });
    var req = 0, fund = 0;
    ea.forEach(function (a) { req += a.amount_requested_chf || 0; fund += a.amount_funded_chf || 0; });
    var recent = appeals.filter(function (a) { return a.start_date >= S.recent_from; }).length;
    var past = appeals.filter(function (a) { return a.past_end_date; }).length;
    var pr = 0, pf = 0;
    plans.forEach(function (p) { pr += p.requirements_usd || 0; pf += p.funding_usd || 0; });
    // Label, figure, and a note under the label. The appeals IFRC still marks active after their end date are
    // said on the tile they are left out of, not on a tile of their own beside it.
    document.getElementById("tiles").innerHTML = [
      ["Current IFRC appeals", num(appeals.filter(current).length),
        past ? num(past) + " more are marked active but past their end date, and not counted" : ""],
      ["IFRC appeals started in the last 90 days", num(recent)],
      ["Funded, of " + chfShort(req) + " asked in current Emergency Appeals", pct(req ? fund / req : null)],
      ["WHO notices, last 12 months", num(notices.length)],
      ["Funded, of " + usd(pr) + " required by " + (mixedYears() ? "each country's latest UN-coordinated plans" : "UN-coordinated plans this year"), pct(pr ? pf / pr : null),
        (fundingDay() ? "OCHA's file of " + fundingDay() + ". " : "") + "Leaves out what regional plans require for a whole region without naming a country's share"],
      ["Disasters ReliefWeb tracks now", num(disasters.length)]
    ].map(function (t) {
      return '<div class="tile"><span class="k">' + esc(t[0]) + '</span><span class="v">' + esc(t[1]) + "</span>" +
        (t[2] ? '<span class="n">' + esc(t[2]) + "</span>" : "") + "</div>";
    }).join("");
  }

  // What this collection marks as unusual, one sentence for each rule that was met, naming its countries. The text
  // and the list under the first tab are written at build by relief/marks.py from relief/feed.py's rules.
  function reading() {
    document.getElementById("reading").innerHTML = '<span class="tic-reading-k">Today’s reading</span>' +
      (S.reading || []).map(function (r) { return '<a href="#' + esc(r.section) + '">' + esc(r.text) + "</a>"; }).join(" ");
  }

  function markedTable() {
    var rows = S.marked || [];
    document.getElementById("marked-none").hidden = rows.length > 0;
    document.getElementById("marked-box").hidden = !rows.length;
    document.getElementById("marked").innerHTML = rows.length ? "<thead><tr><th scope='col' title='The publisher&#39;s own date for the record or its file'>Date</th>" +
      "<th scope='col'>Country</th><th scope='col'>What was measured</th><th scope='col'>Source</th></tr></thead><tbody>" + rows.map(function (m) {
        var ccs = m.countries.map(cname), where = ccs.slice(0, 3).join(", ") + (ccs.length > 3 ? " and " + (ccs.length - 3) + " more" : "");
        return '<tr><td class="nw">' + esc(day(m.day) || "–") + "</td><td>" + esc(where || "no country stated") + "</td><td>" + esc(m.what) +
          ' <a class="nw" href="#' + esc(m.row ? m.id : m.section) + '">See the row</a></td><td>' + link(m.url, m.source) + "</td></tr>";
      }).join("") + "</tbody>" : "";
  }

  function unusual() {
    var by = {};
    appeals.forEach(function (a) {
      var pc = a.place_context;
      if (!pc || !count(pc)) { return; }
      by[a.country] = pc;
    });
    // The count RL-IND-1 rests on, as in relief/feed.py ind1_count: emergencies with a first appeal in the window
    // (a copy kept from before relief-0.5 has only the appeal count).
    function count(pc) { return pc.emergencies_last_90_days === undefined ? pc.appeals_last_90_days : pc.emergencies_last_90_days; }
    // Relief's threshold (RL-IND-1, 16 Nov 2026), as in relief/feed.py: under 1% with at least 2 emergencies.
    function hit(pc) { return count(pc) >= 2 && pc.tail_probability < 0.01; }
    var rows = Object.keys(by).map(function (c) { return [c, by[c]]; })
      .sort(function (x, y) { return x[1].tail_probability - y[1].tail_probability || count(y[1]) - count(x[1]); });
    var head = "<thead><tr><th scope='col'>Country</th><th scope='col' title='Emergencies that drew their first IFRC appeal in the last 90 days; one emergency with several appeals counts once'>Emergencies, last 90 days</th>" +
      "<th scope='col'>Appeals for them</th><th scope='col' title='Emergencies with only anticipatory allocations so far: early action, imminent, readiness'>Ahead of a hazard</th>" +
      "<th scope='col'>Average per 90 days before</th>" + CHANCE_TH + CHECK_TH + "</tr></thead>";
    split({ none: "unusual-none", box: "unusual-box", table: "unusual", rest: "unusual-rest", sum: "unusual-rest-sum", near: "unusual-near" },
      head, rows, function (r) { return hit(r[1]); }, function (r, isHit) {
        return "<tr><td>" + esc(cname(r[0])) + "</td><td>" + esc(count(r[1])) + "</td><td>" + esc(r[1].appeals_last_90_days) + "</td><td>" +
          esc(r[1].anticipatory_last_90_days === undefined ? "–" : r[1].anticipatory_last_90_days) + "</td><td>" + esc(r[1].mean_per_90_days.toFixed(2)) +
          "</td><td>" + (isHit ? '<span class="badge badge-warn">unusual, ' : "<span>") + esc(rare(r[1].tail_probability)) + "</span></td><td>" + checked("count") + "</td></tr>";
      }, 15);
  }

  function funding() {
    var ea = appeals.filter(function (a) { return a.appeal_type === "Emergency Appeal" && current(a) && a.amount_requested_chf > 0; })
      .sort(function (x, y) { return (x.funded_share || 0) - (y.funded_share || 0); });
    document.getElementById("funding").innerHTML = ea.map(function (a) {
      var w = Math.max(0, Math.min(1, a.funded_share || 0)) * 100;
      // Each date is one unbroken piece: the label wraps anywhere it must, and used to break inside a date.
      return '<div class="bar-row"><div class="bar-label">' + link(a.url, a.name) + ' <span class="muted small"><span class="nw">' + esc(day(a.start_date)) +
        '</span> to <span class="nw">' + esc(day(a.end_date)) + '</span></span></div>' +
        '<div class="bar" role="img" aria-label="' + esc(pct(a.funded_share) + " funded of " + chf(a.amount_requested_chf)) + '"><span data-w="' + w.toFixed(1) + '"></span></div>' +
        '<div class="bar-val small">' + esc(pct(a.funded_share)) + " of " + esc(chf(a.amount_requested_chf)) + "</div></div>";
    }).join("") || '<p class="muted">No active Emergency Appeal.</p>';
    // The CSP (style-src 'self') blocks style attributes in markup; widths set through the CSSOM are allowed.
    Array.prototype.forEach.call(document.querySelectorAll("#funding .bar span[data-w]"), function (el) {
      el.style.width = el.getAttribute("data-w") + "%";
    });
  }

  function whoTable() {
    var head = "<thead><tr><th scope='col'>Published</th><th scope='col'>Disease</th><th scope='col'>Place</th><th scope='col'>Notices on this country, two years before</th>" + CHECK_TH + "</tr></thead>";
    document.getElementById("who").innerHTML = head + "<tbody>" + notices.map(function (n) {
      var where = (n.countries || []).map(cname).concat(n.regions || []).join(", ") || n.place || "no place stated";
      var prior = n.prior_notices_730_days;
      var pr = prior ? Object.keys(prior).map(function (c) {
        return prior[c] === 0 ? '<span class="badge badge-warn">' + esc(cname(c)) + ": first</span>" : esc(cname(c) + ": " + prior[c]);
      }).join(" ") : '<span class="muted">–</span>';
      return '<tr id="' + esc(n.id) + '"><td class="nw">' + esc(day(n.published_day)) + "</td><td>" + link(n.url, n.disease) + "</td><td>" + esc(where) + "</td><td>" + pr + "</td><td>" + checked("who") + "</td></tr>";
    }).join("") + "</tbody>";
  }

  // ECDC's public health events, type Outbreaks: one row per event, its latest update first. No indicator.
  function ecdcTable() {
    // What the list covers (tools/relief.py _lane_ecdc): a short read with no full one to keep has active events only.
    var ex = (S.extra || {}).ecdc || {};
    if (ex.list === "short") { document.getElementById("ecdc-h").textContent = "Active outbreaks ECDC is following"; }
    document.getElementById("ecdc-cover").textContent = ex.coverage ? "This list covers " + ex.coverage + "." : "";
    var head = "<thead><tr><th scope='col'>Latest update</th><th scope='col'>Outbreak</th><th scope='col'>Place</th>" +
      "<th scope='col' title='ECDC marks an event Active; others show no status'>Status</th>" +
      "<th scope='col' title='Updates on ECDC&#39;s listing, and the first one read'>Updates</th>" + CHECK_TH + "</tr></thead>";
    document.getElementById("ecdc").innerHTML = head + "<tbody>" + events.map(function (e) {
      var where = (e.countries || []).map(cname).concat(e.regions || []).join(", ") || e.place || "no place stated";
      var since = e.updates > 1 ? " <span class='muted small'>since <span class='nw'>" + esc(day(e.first_update_day)) + "</span>" + (e.first_update_complete ? "" : " or before") + "</span>" : "";
      return '<tr id="' + esc(e.id) + '"><td class="nw">' + esc(day(e.latest_update_day)) + "</td><td>" + link(e.url, e.disease) + "</td><td>" + esc(where) +
        "</td><td>" + esc(e.status || "") + "</td><td>" + esc(num(e.updates)) + since + "</td><td>" + checked("ecdc") + "</td></tr>";
    }).join("") + "</tbody>";
  }

  // In January a plan for the year before stays until its successor is listed (relief/hapi.py), so a sum can hold both.
  function mixedYears() { return plans.some(function (p) { return p.carried; }); }

  // The date of the OCHA file the funding figures come from. FTS's live pages move on between files.
  function fundingDay() {
    return plans.map(function (p) { return day((p.funding_source || {}).updated); }).sort().pop() || "";
  }

  // Plans FTS lists for a country with no required amount for that country alone (relief/hapi.py `without_amount`).
  function unpriced() { return ((S.extra || {}).hapi || {}).without_amount || []; }

  function planTable() {
    var head = "<thead><tr><th scope='col'>Country</th><th scope='col'>Plan</th><th scope='col'>Required</th><th scope='col'>Funded</th><th scope='col'>Last year's plan funded</th><th scope='col'>People in need</th><th scope='col'>Change on last year's plan</th>" + CHECK_TH + "</tr></thead>";
    document.getElementById("plans").innerHTML = plans.length ? head + "<tbody>" + plans.map(function (p) {
      var n = p.needs, pp = p.prior_year_plan;
      var ch = n && n.people_in_need_change !== null && n.people_in_need_change !== undefined ? n.people_in_need_change : null;
      // RL-IND-3 (18 Nov 2026), as in relief/feed.py: at least 25% more people in need than last year's plan.
      var hit = n && n.people_in_need !== null && n.people_in_need_prior_year && n.people_in_need >= n.people_in_need_prior_year * 1.25;
      return '<tr id="' + esc(p.id) + '"><td>' + esc(cname(p.country)) + "</td><td>" + esc(p.appeal_name || p.appeal_code) +
        ' <span class="muted small">' + esc(p.appeal_type) + (p.carried ? ", " + esc(p.year) + " plan" : "") + "</span></td><td>" + esc(usd(p.requirements_usd)) + "</td><td>" + esc(pct(p.funded_share)) +
        "</td><td>" + esc(pp ? pct(pp.funded_share) : "–") + "</td><td>" + esc(n && n.people_in_need !== null ? num(n.people_in_need) : "–") +
        (n && n.carried ? ' <span class="muted small">(' + esc(n.year) + "; " + esc(p.year) + " not published yet)</span>" : "") + "</td><td>" +
        (ch === null ? '<span class="muted">–</span>' : (hit ? '<span class="badge badge-warn">unusual, ' : "<span>") + esc(change(ch)) + "</span>") + "</td><td>" + checked("hapi") + "</td></tr>";
    }).join("") + "</tbody>" : "<tbody><tr><td class='muted'>No plan read yet.</td></tr></tbody>";
    var by = {};
    unpriced().forEach(function (p) { (by[p.country] = by[p.country] || []).push((p.appeal_name || p.appeal_code) + ", " + usd(p.funding_usd) + " funded"); });
    var names = Object.keys(by).sort(function (x, y) { return cname(x) < cname(y) ? -1 : 1; });
    document.getElementById("plan-asof").textContent = fundingDay() ?
      "The funding figures come from OCHA's file dated " + fundingDay() + ". OCHA's live Financial Tracking Service can show newer amounts." : "";
    document.getElementById("plan-unpriced").textContent = names.length ?
      "Not shown above: " + plural(names.length, "country is", "countries are") + " in a plan that states no required amount for the country alone, so no funded share can be given. " +
      names.map(function (c) { return cname(c) + " (" + by[c].join("; ") + ")"; }).join("; ") + "." : "";
    // RL-ASM-1's test: UN plans where the IFRC has no current appeal.
    var ifrcCountries = {};
    appeals.forEach(function (a) { if (!a.past_end_date) { places(a).forEach(function (c) { ifrcCountries[c] = true; }); } });
    var gap = {};
    plans.concat(unpriced()).forEach(function (p) { if (!ifrcCountries[p.country]) { gap[p.country] = true; } });
    var g = Object.keys(gap).map(cname).sort();
    document.getElementById("plan-gap").textContent = g.length ?
      "Countries with a UN-coordinated plan" + (mixedYears() ? "" : " this year") + " and no current IFRC appeal (" + g.length + "): " + g.join(", ") + "." : "";
  }

  function rwTables() {
    var cap = 3;
    function where(ccs) {
      var names = (ccs || []).map(cname);
      return names.length <= cap ? names.join(", ") : names.slice(0, cap).join(", ") + " and " + (names.length - cap) + " more";
    }
    // RL-IND-4 (18 Nov 2026), as in relief/feed.py: at least 10 reports in 7 days and under 1% at the own mean.
    function hit(r) { return r && r.reports_last_7_days >= 10 && r.tail_probability < 0.01; }
    function cnt(r) {
      return (hit(r) ? '<span class="badge badge-warn">unusual, ' : "<span>") + esc(r.reports_last_7_days) + "</span>" +
        ' <span class="muted small">average ' + esc(r.mean_per_week.toFixed(1)) + " a week</span>";
    }
    var head = "<thead><tr><th scope='col'>Event date</th><th scope='col'>Type</th><th scope='col'>Countries</th><th scope='col' title='GLIDE number: the shared global id for one disaster'>GLIDE</th><th scope='col'>Status</th><th scope='col' title='Measured: Relief&#39;s own count of the reports ReliefWeb posted'>Reports, last 7 days</th>" + CHECK_TH + "</tr></thead>";
    var list = disasters.slice().sort(function (x, y) { return y.reports.reports_last_7_days - x.reports.reports_last_7_days || (y.event_day || "").localeCompare(x.event_day || ""); });
    document.getElementById("rw").innerHTML = head + "<tbody>" + list.map(function (d) {
      return '<tr id="' + esc(d.id) + '"><td class="nw">' + esc(day(d.event_day)) + "</td><td>" + link(d.url, d.hazard || "disaster") + "</td><td>" + esc(where(d.countries)) +
        '</td><td class="small">' + esc(d.glide || "–") + "</td><td>" + esc(d.status) + "</td><td>" + cnt(d.reports) + "</td><td>" + checked("reliefweb") + "</td></tr>";
    }).join("") + "</tbody>";
    var rc = ((S.extra || {}).reliefweb || {}).countries || [];
    rc = rc.slice().sort(function (x, y) { return x.tail_probability - y.tail_probability || y.reports_last_7_days - x.reports_last_7_days; }).filter(function (c) { return c.reports_last_7_days > 0; });
    var h2 = "<thead><tr><th scope='col'>Country</th><th scope='col'>Reports, last 7 days</th>" + CHANCE_TH + CHECK_TH + "</tr></thead>";
    split({ none: "rwc-none", box: "rwc-box", table: "rwc", rest: "rwc-rest", sum: "rwc-rest-sum", near: "rwc-near" },
      h2, rc, hit, function (c) {
        return "<tr><td>" + esc(cname(c.country)) + "</td><td>" + cnt(c) + "</td><td>" + esc(rare(c.tail_probability)) + "</td><td>" + checked("count") + "</td></tr>";
      }, 15);
  }

  // WFP's retail food prices, one row per country: the median month-on-month change of its series in its own latest
  // pair of months. RL-IND-5 (23 Dec 2026), as in relief/feed.py ind5: from 10% to 25% is high, over 25% severe.
  // A held-back record (relief/foodprices.py hold) has no change, so no level.
  function level(fp) { return fp.held ? null : fp.change > 0.25 ? "severe" : fp.change >= 0.10 ? "high" : null; }
  function monthText(m) { return m ? new Date(Date.UTC(+m.slice(0, 4), +m.slice(5, 7) - 1, 1)).toLocaleDateString("en-GB", { month: "short", year: "numeric", timeZone: "UTC" }) : ""; }
  function foodTable() {
    var head = "<thead><tr><th scope='col'>Country</th><th scope='col' title='The country&#39;s latest month with a price for at least 3 series in it and the month before'>Month</th>" +
      "<th scope='col' title='Series: one food in one unit and currency, priced in both months'>Series</th>" +
      "<th scope='col' title='Median of the series&#39; month-on-month changes, each over the markets priced in both months'>Median change</th>" +
      "<th scope='col'>Largest rises</th>" + CHECK_TH + "</tr></thead>";
    var held = prices.filter(function (r) { return r.food_prices.held; });
    var hp = document.getElementById("fp-held");
    hp.hidden = !held.length;
    hp.innerHTML = held.map(function (r) {
      var fp = r.food_prices, q = fp.held.median_ratio;
      return '<span id="' + esc(r.id) + '"><strong>Held back: ' + esc(cname(r.country)) + ", " + esc(monthText(fp.month)) + ".</strong> In WFP's file the median food costs " +
        esc(q >= 1 ? Math.round(q) + " times" : Math.round(q * 100) + "% of") + " what it did the month before. A move that large in at least half of the foods at once is more likely a new unit or currency in the file than a change in prices, so no change is given.</span>";
    }).join("<br>");
    var rows = prices.filter(function (r) { return !r.food_prices.held; }).sort(function (x, y) { return y.food_prices.change - x.food_prices.change; });
    split({ none: "fp-none", box: "fp-box", table: "fp", rest: "fp-rest", sum: "fp-rest-sum", near: "fp-near" },
      head, rows, function (r) { return level(r.food_prices) !== null; }, function (r, isHit) {
        var fp = r.food_prices, lv = level(fp);
        var up = (fp.largest_rises || []).filter(function (s) { return s.change > 0; }).map(function (s) {
          return esc(s.commodity) + ' <span class="muted small">' + esc(change(s.change)) + "</span>";
        }).join("; ") || '<span class="muted">–</span>';
        return '<tr id="' + esc(r.id) + '"><td>' + esc(cname(r.country)) + "</td><td>" + esc(monthText(fp.month)) + "</td><td>" + esc(fp.series) + "</td><td>" +
          (isHit ? '<span class="badge badge-warn">' + esc(lv) + ", " : "<span>") + esc(change(fp.change)) + "</span></td><td class='small'>" + up + "</td><td>" + checked("price") + "</td></tr>";
      }, 80);
  }

  // ACAPS's INFORM Severity Index, one row per country. RL-IND-6 (23 Dec 2026), as in relief/feed.py ind6: at least
  // 6 and higher than every score in the year before (same scale, at least 6 months scored).
  function sevHit(sv) {
    var past = Object.keys(sv.past || {}).map(function (k) { return sv.past[k]; });
    return sv.scale === "1-10" && sv.score >= 6 && past.length >= 6 && sv.score > Math.max.apply(null, past);
  }
  function severityTable() {
    var head = "<thead><tr><th scope='col'>Country</th><th scope='col'>Crisis</th><th scope='col'>Month</th>" +
      "<th scope='col' title='INFORM Severity Index, 1 to 10'>Score</th>" +
      "<th scope='col' title='The highest score in the twelve months before, on the same scale'>Year's high before</th>" +
      "<th scope='col' title='ACAPS&#39;s trend over the last three months'>Trend</th>" + CHECK_TH + "</tr></thead>";
    // Closest to the threshold first: the score against the year's high before, then the score.
    function margin(sv) { return sv.past_max === null || sv.past_max === undefined ? -99 : Math.min(sv.score - 6, sv.score - sv.past_max); }
    var rows = scores.slice().sort(function (x, y) { return margin(y.severity) - margin(x.severity) || y.severity.score - x.severity.score; });
    split({ none: "sv-none", box: "sv-box", table: "sv", rest: "sv-rest", sum: "sv-rest-sum", near: "sv-near" },
      head, rows, function (r) { return sevHit(r.severity); }, function (r, isHit) {
        var sv = r.severity;
        var hi = sv.past_max === null || sv.past_max === undefined ? '<span class="muted">–</span>' :
          esc(sv.past_max.toFixed(1)) + ' <span class="muted small">(' + esc(sv.past_months) + " months)</span>";
        return '<tr id="' + esc(r.id) + '"><td>' + esc(cname(r.country)) + "</td><td class='small'>" + esc((r.crisis || {}).name || "") + "</td><td>" +
          esc(monthText(sv.month)) + "</td><td>" + (isHit ? '<span class="badge badge-warn">' : "<span>") + esc(sv.score.toFixed(1)) +
          (sv.category_name ? ' <span class="small">' + esc(sv.category_name) + "</span>" : "") + "</span>" +
          // a rise is often 0.1 while ACAPS calls the trend stable, so a marked row says both (relief/marks.py rise)
          (isHit ? ' <span class="muted small nw">up ' + esc((sv.score - sv.past_max).toFixed(1)) + (sv.trend ? ", ACAPS trend " + esc(sv.trend.toLowerCase()) : "") + "</span>" : "") + "</td><td>" + hi + "</td><td>" +
          esc(sv.trend || "") + "</td><td>" + checked("index") + "</td></tr>";
      }, 80);
  }

  // The map above the sections: what each country's UN-coordinated plans require and have had funded, summed
  // over its plans, and the WHO notices naming it. Drawn once the outlines (data/world.json) have loaded.
  var WORLD = null, NO_MAP = false;
  function mapData() {
    var p = {}, w = {}, u = {};
    unpriced().forEach(function (x) { (u[x.country] = u[x.country] || []).push({ name: x.appeal_name || x.appeal_code, fund: x.funding_usd }); });
    plans.forEach(function (x) {
      var c = p[x.country] || (p[x.country] = { req: 0, fund: 0, n: 0 });
      c.req += x.requirements_usd || 0; c.fund += x.funding_usd || 0; c.n += 1;
    });
    notices.forEach(function (n) {
      (n.countries || []).forEach(function (cc) {
        var c = w[cc] || (w[cc] = { n: 0, first: false, day: "", disease: "" });
        c.n += 1;
        if ((n.prior_notices_730_days || {})[cc] === 0) { c.first = true; }
        if (String(n.published_day) > c.day) { c.day = String(n.published_day); c.disease = n.disease; }
      });
    });
    return { names: NAMES, plans: p, unpriced: u, notices: w, usd: usd, day: day, mixed: mixedYears() };
  }
  function drawMap() {
    // The card opens with the data and holds the map's height, so the figures under it stay put when it is drawn.
    document.getElementById("map-card").hidden = NO_MAP;
    if (!WORLD || !window.ReliefMap) { return; }
    var d = mapData(), on = {};
    WORLD.countries.forEach(function (c) { on[c.cc] = true; });
    var off = Object.keys(d.plans).concat(Object.keys(d.unpriced), Object.keys(d.notices)).filter(function (cc, i, a) { return !on[cc] && a.indexOf(cc) === i; });
    var noPlace = notices.filter(function (n) { return !(n.countries || []).length; }).length;
    window.ReliefMap.draw(document.getElementById("map"), WORLD, d);
    document.getElementById("map-note").textContent =
      (noPlace ? plural(noPlace, "WHO notice names", "WHO notices name") + " no single country and " + (noPlace === 1 ? "is" : "are") + " not on the map. " : "") +
      (off.length ? "Not drawn at this scale: " + off.map(cname).sort().join(", ") + ". " : "") +
      "Country outlines: Natural Earth, public domain, in the Equal Earth projection. They are Natural Earth's and take no position on any border.";
  }

  function applyFilters() {
    var t = document.getElementById("f-type").value, q = document.getElementById("f-q").value.trim().toLowerCase();
    var hidePast = document.getElementById("f-past").checked;
    filtered = appeals.filter(function (a) {
      if (t && a.appeal_type !== t) { return false; }
      if (hidePast && a.past_end_date) { return false; }
      if (!q) { return true; }
      return [a.name, a.code, a.hazard, cname(a.country), a.country].concat(places(a).map(cname), places(a))
        .join(" ").toLowerCase().indexOf(q) >= 0;
    });
    appealTable();
  }

  function appealTable() {
    var head = "<thead><tr><th scope='col'>Started</th><th scope='col'>Appeal</th><th scope='col'>Type</th><th scope='col'>Country</th><th scope='col'>Requested</th><th scope='col'>Funded</th><th scope='col' title='People targeted'>People</th><th scope='col'>Ends</th>" + CHECK_TH + "</tr></thead>";
    document.getElementById("appeals").innerHTML = head + "<tbody>" + filtered.map(function (a) {
      return '<tr id="' + esc(a.id) + '"><td class="nw">' + esc(day(a.start_date)) + "</td><td>" + link(a.url, a.name) + ' <span class="muted small">' + esc(a.code) + "</span></td><td>" +
        esc(a.appeal_type) + (a.anticipatory ? ' <span class="badge" title="Made ahead of a forecast or expected hazard, read from IFRC&#39;s appeal type and name">anticipatory</span>' : "") + "</td><td>" + placeCell(a) + "</td><td>" + esc(chf(a.amount_requested_chf)) + "</td><td>" + esc(pct(a.funded_share)) + "</td><td>" +
        esc(a.people_targeted ? num(a.people_targeted) : "–") + "</td><td><span class='nw'>" + esc(day(a.end_date)) + "</span>" + (a.past_end_date ? ' <span class="badge badge-warn" title="IFRC still marks it active">end date passed</span>' : "") + "</td><td>" + checked("ifrc") + "</td></tr>";
    }).join("") + "</tbody>";
    document.getElementById("f-count").textContent = filtered.length + " of " + appeals.length;
  }

  function lanes() {
    var label = { ifrc: "IFRC GO appeals", who: "WHO Disease Outbreak News", hapi: "HDX HAPI (OCHA FTS funding, OCHA HPC needs)", reliefweb: "ReliefWeb disasters and report counts", foodprices: "HDX HAPI (WFP market food prices)", severity: "INFORM Severity Index (ACAPS, on HDX)", ecdc: "ECDC public health events" };
    document.getElementById("lanes").innerHTML = "<ul class='small'>" + Object.keys(S.lanes).map(function (k) {
      var l = S.lanes[k];
      var st = l.status === "ok" ? "read " + when(l.fetched_at) + ", " + num(l.items) + " items" :
        l.status === "failed" ? "<strong>not read</strong> on the last run (" + esc(l.error_text || "the source could not be read") + ")" + (l.from_previous ? "; showing the last good copy from " + esc(when(l.fetched_at)) : "; nothing to show") : esc(l.status);
      return "<li>" + esc(label[k] || k) + ": " + st + "</li>";
    }).join("") + "</ul>";
  }

  function render() {
    tiles(); reading(); markedTable(); drawMap(); unusual(); funding(); whoTable(); ecdcTable(); planTable(); rwTables(); foodTable(); severityTable(); applyFilters(); lanes();
    document.getElementById("asof").textContent = "Collected " + when(S.generated_at) + " · method " + S.method_version;
    if (location.hash) { var el = document.getElementById(location.hash.slice(1)); if (el) { el.scrollIntoView(); } }
  }

  fetch("data/snapshot.json", { cache: "no-cache" }).then(function (r) { return r.json(); }).then(function (data) {
    S = data; NAMES = data.country_names || {};
    var g = new Date(S.generated_at); g.setUTCDate(g.getUTCDate() - 90);
    S.recent_from = g.toISOString().slice(0, 10);
    appeals = S.items.filter(function (i) { return i.lane === "ifrc"; });
    notices = S.items.filter(function (i) { return i.lane === "who"; });
    events = S.items.filter(function (i) { return i.lane === "ecdc"; });
    plans = S.items.filter(function (i) { return i.lane === "hapi"; });
    disasters = S.items.filter(function (i) { return i.lane === "reliefweb" && i.record === "disaster"; });
    prices = S.items.filter(function (i) { return i.lane === "foodprices"; });
    scores = S.items.filter(function (i) { return i.lane === "severity"; });
    ["f-type", "f-q", "f-past"].forEach(function (id) { document.getElementById(id).addEventListener("input", applyFilters); });
    if (T && T.mountSettings) { T.mountSettings(document.getElementById("time-settings")); }
    if (T && T.onChange) { T.onChange(render); }
    render();
    // The map is an extra: if its outlines do not load, the page is whole without it.
    fetch("data/world.json").then(function (r) { return r.json(); }).then(function (w) { WORLD = w; drawMap(); })
      .catch(function () { NO_MAP = true; drawMap(); });
  }).catch(function (e) {
    document.getElementById("asof").textContent = "Could not load the data: " + e;
  });
})();
