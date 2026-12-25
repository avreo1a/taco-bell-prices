// Taco Bell Prices: plain JS, no build step. Reads the JSON exported by the pipeline.
"use strict";

const BASKET = "basket";
const money = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });
const fmt = (v) => (v == null ? "—" : money.format(v));
const num = (v) => (v == null ? "—" : v.toFixed(2));
const $ = (sel) => document.querySelector(sel);
const reduceMotion = matchMedia("(prefers-reduced-motion: reduce)");

// ZIP -> neighborhood, for the headline. Unknown ZIPs fall back to the street.
const NYC_HOOD = {
  10003: "the East Village", 10010: "Gramercy", 10011: "Chelsea", 10014: "the West Village",
  10018: "the Garment District", 10019: "Midtown West", 10022: "Midtown East", 10025: "the Upper West Side",
  10027: "Harlem", 10028: "the Upper East Side", 10029: "East Harlem", 10031: "Hamilton Heights",
  10032: "Washington Heights", 10033: "Washington Heights", 10034: "Inwood", 10035: "East Harlem",
  10036: "Times Square", 10038: "the Financial District", 10065: "the Upper East Side", 10128: "Yorkville",
  10302: "Port Richmond", 10305: "Rosebank", 10306: "New Dorp", 10312: "Eltingville", 10314: "New Springville",
  10451: "the Concourse", 10452: "Highbridge", 10453: "Morris Heights", 10458: "Fordham", 10459: "Longwood",
  10460: "West Farms", 10461: "Westchester Square", 10462: "Parkchester", 10463: "Kingsbridge",
  10466: "Wakefield", 10467: "Norwood", 10468: "Kingsbridge Heights", 10472: "Soundview", 10475: "Co-op City",
  11101: "Long Island City", 11105: "Astoria", 11354: "Flushing", 11358: "Auburndale", 11364: "Bayside",
  11368: "Corona", 11370: "East Elmhurst", 11372: "Jackson Heights", 11374: "Rego Park", 11377: "Woodside",
  11379: "Middle Village", 11385: "Ridgewood", 11414: "Howard Beach", 11418: "Richmond Hill",
  11419: "South Richmond Hill", 11421: "Woodhaven", 11432: "Jamaica", 11433: "Jamaica", 11691: "Far Rockaway",
  11201: "Downtown Brooklyn", 11205: "Fort Greene", 11206: "East Williamsburg", 11209: "Bay Ridge",
  11211: "Williamsburg", 11212: "Brownsville", 11214: "Bath Beach", 11216: "Bed-Stuy", 11220: "Sunset Park",
  11221: "Bushwick", 11224: "Coney Island", 11226: "Flatbush", 11234: "Marine Park",
};

// Atlanta-addressed stores get a neighborhood by ZIP; suburban stores use their own city name.
const ATL_HOOD = {
  30303: "Downtown", 30305: "Buckhead", 30306: "Virginia-Highland", 30307: "Little Five Points",
  30308: "Midtown", 30309: "Midtown", 30310: "the West End", 30311: "Cascade Heights",
  30312: "Old Fourth Ward", 30313: "Downtown", 30314: "Vine City", 30315: "Lakewood Heights",
  30316: "East Atlanta", 30317: "Kirkwood", 30318: "West Midtown", 30319: "Brookhaven",
  30320: "the airport", 30324: "Lindbergh", 30326: "Buckhead", 30327: "Buckhead",
  30329: "Buford Highway", 30331: "Southwest Atlanta", 30342: "Sandy Springs",
};

// Suburban stores are named by their own city; stores in the main city fall back to the street.
function suburb(main) { return (s) => (s.city && s.city !== main ? s.city : null); }

// Per-city settings. `areas` lists the site's area tabs (the `borough` column) in display order.
const CITIES = {
  nyc: {
    state: "NY", center: [40.71, -73.94], zoom: 11, tableHead: "Boro",
    areas: { Bronx: "BX", Brooklyn: "BK", Manhattan: "MN", Queens: "QN", "Staten Island": "SI" },
    hood: (s) => NYC_HOOD[s.zip] ?? null,
  },
  atlanta: {
    state: "GA", center: [33.80, -84.39], zoom: 10, tableHead: "Cnty",
    areas: { Fulton: "FUL", DeKalb: "DEK", Cobb: "COB", Gwinnett: "GWN", Clayton: "CLA", Hall: "HAL" },
    hood: (s) => (s.city && s.city !== "Atlanta" ? s.city : ATL_HOOD[s.zip] ?? null),
  },
  seattle: {
    state: "WA", center: [47.55, -122.25], zoom: 9, tableHead: "Cnty",
    areas: { King: "KNG", Snohomish: "SNO", Pierce: "PIE" },
    hood: suburb("Seattle"),
  },
  chicago: {
    state: "IL", center: [41.85, -87.95], zoom: 9, tableHead: "Cnty",
    areas: { Cook: "COO", DuPage: "DUP", Kane: "KAN", Lake: "LAK", McHenry: "MCH", Will: "WIL" },
    hood: suburb("Chicago"),
  },
  boston: {
    state: "MA", center: [42.40, -71.10], zoom: 10, tableHead: "Cnty",
    areas: { Suffolk: "SUF", Middlesex: "MID", Norfolk: "NOR", Essex: "ESX" },
    hood: suburb("Boston"),
  },
  la: {
    state: "CA", center: [33.95, -118.15], zoom: 9, tableHead: "Cnty",
    areas: { "Los Angeles": "LA", Orange: "OC" },
    hood: suburb("Los Angeles"),
  },
  austin: {
    state: "TX", center: [30.35, -97.75], zoom: 10, tableHead: "Cnty",
    areas: { Travis: "TRV", Williamson: "WMS", Hays: "HAY" },
    hood: suburb("Austin"),
  },
};
const FALLBACK_CITY = { state: "", center: [39.5, -98.35], zoom: 4, tableHead: "Area", areas: {}, hood: () => null };

// Map colors: five price bands (fifths of the stores, cheapest first). The two ends keep the
// site's pink and purple; the middle band is the paper color so it reads on the dark map, and
// neighbouring bands differ in lightness as well as hue.
const BANDS = ["#ff2d95", "#ff9ccd", "#ece8e1", "#c6adff", "#8a5cff"];
const MISSING_RING = "#8c8696";
const LIST_STEP = 20;      // rows shown at a time on small screens

const state = { city: "", measure: BASKET, borough: "", operator: "", search: "", sortKey: "rank", sortDir: 1,
  active: null, listAll: false, changesAll: false };
const narrow = matchMedia("(max-width: 860px)");
let data, map, markers = {}, city = FALLBACK_CITY;

// Leaflet is only fetched once the map scrolls near the screen (lazyMap below).
const LEAFLET = {
  css: "https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.9.4/leaflet.min.css",
  cssHash: "sha512-h9FcoyWjHcOcmEVkxOfTLnmZFWIH0iZhZT1H2TbOq55xssQGEJHEaIm+PgoUaZbRvQTNTluNOEfb1ZRy6D3BOw==",
  js: "https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.9.4/leaflet.min.js",
  jsHash: "sha512-puJW3E/qXDqYp9IfhAI54BJEaWIfloJ7JWs7OeD5i6ruC9JZL1gERT1wjtwXFlh7CjE7ZJ+/vcRZRkIYIb6p4g==",
};

// ---------- helpers ----------

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") node.className = v;
    else if (k === "text") node.textContent = v;
    else node.setAttribute(k, v);
  }
  for (const c of children) if (c != null) node.append(c);
  return node;
}

/** A GoatCounter event (no-op if GoatCounter didn't load, e.g. blocked). */
function track(path, title) {
  const gc = window.goatcounter;
  if (gc && typeof gc.count === "function") gc.count({ path, title: title ?? path, event: true });
}

/** The generated page for a store (built by src/build_site.py). */
const storeHref = (s) => `${state.city}/store/${encodeURIComponent(s.store_code)}/`;

const clean = (name) => name.replace(/[®™©]/g, "").replace(/\s+/g, " ").trim();
const hood = (s) => city.hood(s);
const areaCode = (name) => city.areas[name] ?? name;
const areaWord = () => (data.meta.city?.area ?? "Area").toLowerCase();           // "borough"
const areaPlural = () => areaWord().replace(/y$/, "ie") + "s";                    // "counties"
const cityShort = () => data.meta.city?.short ?? "";
/** Area names present in the data: the configured order first, then any others A-Z. */
function areaOrder() {
  const present = new Set(data.stores.map((s) => s.borough));
  const known = Object.keys(city.areas).filter((a) => present.has(a));
  return [...known, ...[...present].filter((a) => !known.includes(a)).sort()];
}
const where = (s) => (hood(s) ? `in ${hood(s)}` : `on ${s.street}`);

// ---------- operators (NYC only: who runs each store) ----------

const UNCONFIRMED = "corporate (unconfirmed)";
const hasOperators = () => Boolean(data.meta.has_operators);
/** Operator filter value: "" (all), "own:<ownership_type>", or "grp:<operator_group>". */
function opMatch(s) {
  const f = state.operator;
  if (!f) return true;
  if (f.startsWith("own:")) return s.ownership_type === f.slice(4);
  return s.operator_group === f.slice(4);
}
function opLabel() {
  if (!state.operator) return "";
  const v = state.operator.slice(4);
  return v === UNCONFIRMED ? "Corporate (unconfirmed)" : v === "franchise" ? "Franchise" : v;
}
const isUnconfirmed = (s) => s.ownership_type !== "franchise" || s.operator_confidence !== "exact";
function operatorText(s) {
  if (!s.operator_group) return "";
  if (s.ownership_type === "franchise") {
    return s.operator_group + (s.operator_confidence === "exact" ? "" : " (loose address match)");
  }
  return s.operator_entity
    ? `${s.operator_entity} · corporate (unconfirmed)`
    : "Corporate (unconfirmed) · operator not named";
}

async function getJSON(name) {
  const r = await fetch(`data/${name}.json`, { cache: "no-cache" });
  if (!r.ok) throw new Error(`${name}.json: HTTP ${r.status}`);
  return r.json();
}

async function getCityJSON(name) {
  const r = await fetch(`data/${state.city}/${name}.json`, { cache: "no-cache" });
  if (!r.ok) throw new Error(`${name}.json: HTTP ${r.status}`);
  return r.json();
}

/** Animate a dollar figure from its last shown value to `to`. */
function countTo(node, to, { prefix = "$" } = {}) {
  const from = Number(node.dataset.val ?? 0);
  node.dataset.val = to ?? 0;
  cancelAnimationFrame(Number(node.dataset.raf ?? 0));
  if (to == null) { node.textContent = "—"; return; }
  const show = (v) => { node.textContent = prefix + v.toFixed(2); };
  if (reduceMotion.matches || from === to) { show(to); return; }
  const dur = 900, t0 = performance.now();
  const step = (t) => {
    const p = Math.min(1, (t - t0) / dur);
    show(from + (to - from) * (1 - (1 - p) ** 3));
    if (p < 1) node.dataset.raf = requestAnimationFrame(step);
  };
  node.dataset.raf = requestAnimationFrame(step);
}

/** What filled basket slot i at store s: the item itself, or a same-price stand-in. */
function basketLine(s, b, i) {
  const used = s.basket_item_ids?.[i] ?? b.item_id;
  const name = used === b.item_id ? b.label : clean(data.itemsById[used]?.item_name ?? b.label);
  return { name, p: priceAt(used, s.store_code) };
}

function priceAt(itemId, code) {
  const idx = (data.priceIndex[itemId] ??= new Map((data.prices[itemId] || []).map(([c, p]) => [c, p])));
  return idx.get(code) ?? null;
}

// ---------- data shaping ----------

function measureLabel() {
  if (state.measure === BASKET) return "The basket";
  return clean(data.itemsById[state.measure]?.item_name ?? state.measure);
}

function valueAt(s, measure = state.measure) {
  return measure === BASKET ? s.basket_total : priceAt(measure, s.store_code);
}

/** One row per store for the selected measure and borough, ranked 1 = cheapest (ties share). */
function currentRows() {
  const rows = data.stores
    .filter((s) => (!state.borough || s.borough === state.borough) && opMatch(s))
    .map((s) => ({ ...s, value: valueAt(s) }));
  const values = rows.map((r) => r.value).filter((v) => v != null).sort((a, b) => a - b);
  for (const r of rows) r.rank = r.value == null ? null : 1 + values.findIndex((v) => v >= r.value);
  return rows;
}

/** Price bands for the map, legend and list dots. Up to five bands, each a fifth of the priced
 *  stores; band edges are real prices, and stores with the same price always share a band. */
function scaleFor(rows) {
  const vals = rows.map((r) => r.value).filter((v) => v != null).sort((a, b) => a - b);
  const min = vals[0], max = vals[vals.length - 1];
  const distinct = [...new Set(vals)];
  // Upper edge of each band: the price at each fifth of the sorted list.
  let uppers;
  if (distinct.length <= BANDS.length) uppers = distinct;
  else {
    uppers = [];
    for (let i = 1; i <= BANDS.length; i++) {
      const v = vals[Math.min(vals.length - 1, Math.ceil((i * vals.length) / BANDS.length) - 1)];
      if (!uppers.length || v > uppers[uppers.length - 1]) uppers.push(v);
    }
  }
  // Spread the colors over however many bands there are, keeping both ends.
  const colors = uppers.length === 1 ? [BANDS[2]]
    : uppers.map((_, i) => BANDS[Math.round((i * (BANDS.length - 1)) / (uppers.length - 1))]);
  const band = (v) => { const i = uppers.findIndex((u) => v <= u); return i < 0 ? uppers.length - 1 : i; };
  const bands = uppers.map((u, i) => {
    const lower = i === 0 ? min : vals.find((v) => v > uppers[i - 1]);
    return { lo: lower, hi: u, color: colors[i], n: vals.filter((v) => v >= lower && v <= u).length };
  });
  return { min, max, count: vals.length, bands, color: (v) => colors[band(v)] };
}

// ---------- menu board ----------

function renderBoard(rows) {
  const priced = rows.filter((r) => r.value != null).sort((a, b) => a.value - b.value || a.street.localeCompare(b.street));
  const scope = [state.borough || cityShort(), opLabel()].filter(Boolean).join(" · ");
  if (!priced.length) {
    countTo($("#h-lo"), null); countTo($("#h-hi"), null);
    $("#h-lo-where").textContent = state.borough ? `Not sold in ${state.borough}.` : "Not sold here.";
    $("#h-hi-where").textContent = "";
    $("#quip").textContent = `No store ${state.borough ? `in ${state.borough} ` : ""}sells this. Try another item or ${areaWord()}.`;
    for (const id of ["#r-lo", "#r-hi", "#r-both"]) $(id).replaceChildren();
    $("#status").textContent = `${measureLabel()}: no prices in ${scope}.`;
    return;
  }
  const lo = priced[0], hi = priced[priced.length - 1];
  const diff = Math.round((hi.value - lo.value) * 100) / 100;
  const sameSpot = lo.store_code === hi.store_code;

  countTo($("#h-lo"), lo.value);
  countTo($("#h-hi"), hi.value);
  let loWhere = where(lo), hiWhere = where(hi);
  if (loWhere === hiWhere && !sameSpot) { loWhere = `on ${lo.street}`; hiWhere = `on ${hi.street}`; }
  $("#h-lo-where").textContent = `${loWhere}.`;
  $("#h-hi-where").textContent = sameSpot ? "Same store. It's the only one." : `${hiWhere}.`;

  $("#quip").replaceChildren(...quip(lo, hi, diff, priced.length));
  $("#status").textContent =
    `${measureLabel()} in ${scope}: cheapest ${fmt(lo.value)} at ${lo.street}, ${lo.borough}; ` +
    `priciest ${fmt(hi.value)} at ${hi.street}, ${hi.borough}.`;

  receipt($("#r-lo"), lo, "cheap", scope);
  receipt($("#r-hi"), hi, "pricey", scope);
  receiptCompare($("#r-both"), lo, hi);
}

function quip(lo, hi, diff, n) {
  const d = el("strong", { text: fmt(diff) });
  if (n === 1) return ["Only one store sells this."];
  if (diff === 0) return [`Same price at all ${n} stores.`];
  if (state.measure === BASKET) {
    const extra = data.meta.basket
      .map((b, i) => basketLine(lo, b, i))
      .filter((x) => x.p != null && x.p <= diff)
      .sort((a, b) => b.p - a.p)[0];
    const tail = extra
      ? ` Enough for another ${extra.name}.`
      : ` That's ${Math.round((100 * diff) / lo.value)}% more for the same order.`;
    return [`Same ${data.meta.basket.length} items, `, d, ` apart.${tail}`];
  }
  return [`Same ${measureLabel()}, `, d, ` apart${lo.borough === hi.borough ? `, both in ${lo.borough}` : ""}.`];
}

/** Lines on a receipt: the basket's five items, or the one chosen item. */
function receiptLines(s) {
  return state.measure === BASKET
    ? data.meta.basket.map((b, i) => basketLine(s, b, i))
    : [{ name: measureLabel(), p: s.value }];
}

const shortDate = (iso) => new Date(`${iso}T12:00:00`).toLocaleDateString("en-US", { month: "2-digit", day: "2-digit", year: "2-digit" });

/** Phones: one receipt, cheapest and priciest side by side. Basket items are compared by slot,
 *  so a stand-in drink lines up with the drink it replaces. */
function receiptCompare(box, lo, hi) {
  const a = receiptLines(lo), b = receiptLines(hi);
  const cell = (l, cls) => el("span", { class: `p ${cls}${l.p == null ? " na" : ""}`, text: l.p == null ? "N/A" : num(l.p) });
  const who = (k, cls, s) => [el("span", { class: `k ${cls}`, text: k }),
    el("span", { class: "v" }, el("a", { href: storeHref(s), text: s.street }), ` · ${(hood(s) ?? s.city ?? s.borough)}`)];
  box.replaceChildren(
    el("div", { class: "r-center r-bold", text: "Same order, two stores" }),
    el("div", { class: "r-center r-dim", text: `${shortDate(data.meta.run_date)}  ·  ${state.borough || cityShort()}` }),
    el("hr", { class: "r-rule" }),
    el("div", { class: "rc-who" }, ...who("LO", "lo", lo), ...(lo.store_code === hi.store_code ? [] : who("HI", "hi", hi))),
    el("hr", { class: "r-rule" }),
    el("div", { class: "rc-grid" },
      el("span", {}), el("span", { class: "h lo", text: "Lo" }), el("span", { class: "h hi", text: "Hi" }),
      ...a.flatMap((l, i) => [el("span", { class: "n", text: l.name }), cell(l, ""), cell(b[i], "")]),
      el("span", { class: "n t", text: "Total" }),
      el("span", { class: "p t lo", text: num(lo.value) }), el("span", { class: "p t hi", text: num(hi.value) })),
    el("div", { class: "r-foot", text: "Regular menu price · tax not incl." }),
  );
}

function receipt(box, s, kind, scope) {
  const lines = receiptLines(s);
  const total = el("span", { class: "amt", "data-val": box.querySelector(".r-total .amt")?.dataset.val ?? 0 });
  const stamp = kind === "cheap" ? `Cheapest in ${scope}` : `Priciest in ${scope}`;
  box.replaceChildren(
    el("div", { class: "r-center r-bold" }, el("a", { href: storeHref(s), text: `Store #${s.store_code}` })),
    el("div", { class: "r-center", text: s.street.toUpperCase() }),
    el("div", { class: "r-center r-dim", text: `${(hood(s) ?? s.city ?? s.borough).toUpperCase()}, ${city.state} ${s.zip}` }),
    el("div", { class: "r-center r-dim", text: `${shortDate(data.meta.run_date)}  ·  RANK ${s.rank} OF ${data.rankedCount}` }),
    // replaceChildren() would print a null child as "null", so spread an empty list instead
    ...(operatorText(s) ? [el("div", { class: "r-center r-dim",
      text: (s.ownership_type === "franchise" ? `RUN BY ${operatorText(s)}` : operatorText(s)).toUpperCase() })] : []),
    el("hr", { class: "r-rule" }),
    ...lines.map((l) => el("div", { class: `r-line${l.p == null ? " missing" : ""}` },
      el("span", { class: "name", text: `1 ${l.name}` }),
      el("span", { class: "dots", "aria-hidden": "true" }),
      el("span", { class: "amt", text: l.p == null ? "N/A" : num(l.p) }))),
    el("hr", { class: "r-rule" }),
    el("div", { class: "r-total" }, el("span", { text: "TOTAL" }), total),
    el("div", { class: "r-stamp", text: stamp }),
    el("div", { class: "r-foot", text: "Regular menu price · tax not incl." }),
  );
  countTo(total, s.value);
}

// ---------- controls ----------

/** Price range of an item across the city's stores, for the item picker: "$2.49–$3.19". */
function itemRange(itemId) {
  const ps = (data.prices[itemId] || []).map(([, p]) => p);
  if (!ps.length) return "";
  const lo = Math.min(...ps), hi = Math.max(...ps);
  return lo === hi ? fmt(lo) : `${fmt(lo)}–${fmt(hi)}`;
}

/** The item picker: a text box that filters the menu as you type (ARIA combobox pattern). */
function renderItemPicker() {
  const input = $("#item-input"), list = $("#item-list");
  const basketRange = () => {
    const v = data.stores.map((s) => s.basket_total).filter((x) => x != null);
    return v.length ? `${fmt(Math.min(...v))}–${fmt(Math.max(...v))}` : "";
  };
  const catName = (c) => c.replace(/-/g, " ").replace(/^\w/, (x) => x.toUpperCase());
  const entries = [{ id: BASKET, name: `The basket (${data.meta.basket.length} items)`, cat: "", range: basketRange(), search: "basket" }];
  for (const it of [...data.items].sort((a, b) => a.category.localeCompare(b.category) || a.item_name.localeCompare(b.item_name))) {
    const name = clean(it.item_name);
    entries.push({ id: it.item_id, name, cat: catName(it.category), range: itemRange(it.item_id), search: `${name} ${it.category}`.toLowerCase() });
  }
  let shown = [], active = -1;

  const optionId = (i) => `item-opt-${i}`;
  const setActive = (i) => {
    active = i;
    for (const li of list.querySelectorAll("[role=option]")) li.setAttribute("aria-selected", String(Number(li.dataset.i) === i));
    const li = list.querySelector(`[data-i="${i}"]`);
    if (li) { input.setAttribute("aria-activedescendant", li.id); li.scrollIntoView({ block: "nearest" }); }
    else input.removeAttribute("aria-activedescendant");
  };
  const fill = (q) => {
    const words = q.toLowerCase().split(/\s+/).filter(Boolean);
    shown = words.length ? entries.filter((x) => words.every((w) => x.search.includes(w) || x.name.toLowerCase().includes(w))) : entries;
    const nodes = [];
    let lastCat = null;
    shown.forEach((x, i) => {
      if (!words.length && x.cat !== lastCat && x.cat) nodes.push(el("li", { class: "group", role: "presentation", text: x.cat }));
      lastCat = x.cat;
      const li = el("li", { role: "option", id: optionId(i), "data-i": String(i), "aria-selected": "false",
        class: x.id === state.measure ? "current" : "" },
        el("span", { class: "t", text: x.name }), el("span", { class: "p", text: x.range }));
      li.addEventListener("mousedown", (e) => e.preventDefault());   // keep focus in the box
      li.addEventListener("click", () => choose(x));
      nodes.push(li);
    });
    if (!shown.length) nodes.push(el("li", { class: "none", role: "presentation", text: `Nothing on the menu matches "${q.trim()}"` }));
    list.replaceChildren(...nodes);
    setActive(words.length && shown.length ? 0 : shown.findIndex((x) => x.id === state.measure));
  };
  const open = () => { fill(input.value === labelFor(state.measure) ? "" : input.value); list.hidden = false; input.setAttribute("aria-expanded", "true"); };
  const close = () => { list.hidden = true; input.setAttribute("aria-expanded", "false"); input.removeAttribute("aria-activedescendant"); };
  const labelFor = (id) => entries.find((x) => x.id === id)?.name ?? "";
  const choose = (x) => {
    close();
    input.value = x.name;
    if (x.id === state.measure) return;
    state.measure = x.id;
    state.changesAll = false;
    track("item-filter", `Item filter: ${measureLabel()}`);
    render();
  };
  input.value = labelFor(state.measure);
  input.addEventListener("focus", () => { input.select(); open(); });
  input.addEventListener("click", () => { if (list.hidden) open(); });
  input.addEventListener("input", () => { fill(input.value); list.hidden = false; input.setAttribute("aria-expanded", "true"); });
  input.addEventListener("blur", () => { close(); input.value = labelFor(state.measure); });
  input.addEventListener("keydown", (e) => {
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      if (list.hidden) { open(); return; }
      const n = shown.length;
      if (n) setActive(e.key === "ArrowDown" ? (active + 1 + n) % n : (active - 1 + n) % n);
    } else if (e.key === "Enter") {
      if (!list.hidden && shown[active]) { e.preventDefault(); choose(shown[active]); }
    } else if (e.key === "Escape") {
      if (!list.hidden) { e.preventDefault(); close(); input.value = labelFor(state.measure); input.select(); }
    }
  });
}

function renderControls() {
  renderItemPicker();

  const search = $("#store-search");
  let lastTracked = "";
  search.addEventListener("input", () => { state.search = search.value; render(); });
  search.addEventListener("change", () => {
    const q = search.value.trim();
    if (q && q !== lastTracked) { lastTracked = q; track("store-search", "Store search"); }
  });

  if (hasOperators()) renderOperatorSelect();

  $("#area-label").textContent = data.meta.city?.area ?? "Area";
  const tabs = $("#boro-tabs");
  const opts = [["", "All", `All ${areaPlural()}`], ...areaOrder().map((b) => [b, areaCode(b), b])];
  for (const [value, short, full] of opts) {
    const b = el("button", { type: "button", "aria-pressed": String(value === state.borough), title: full, "aria-label": full, text: short });
    b.addEventListener("click", () => {
      state.borough = value;
      state.listAll = false;
      state.changesAll = false;
      for (const x of tabs.children) x.setAttribute("aria-pressed", String(x === b));
      render(true);
    });
    tabs.append(b);
  }
}

function renderOperatorSelect() {
  const select = $("#operator");
  $("#op-pick").hidden = false;
  const groups = [...new Set(data.stores.map((s) => s.operator_group).filter(Boolean))].sort();
  const ownTypes = [...new Set(data.stores.map((s) => s.ownership_type).filter(Boolean))].sort().reverse();
  const unconfirmedGroup = (g) => data.stores.some((s) => s.operator_group === g && isUnconfirmed(s));
  select.replaceChildren(
    el("option", { value: "", text: "All operators" }),
    el("optgroup", { label: "Ownership" }, ...ownTypes.map((o) =>
      el("option", { value: `own:${o}`, text: o === "franchise" ? "Franchise" : "Corporate (unconfirmed)" }))),
    el("optgroup", { label: "Operator group" }, ...groups.map((g) =>
      el("option", { value: `grp:${g}`, text: unconfirmedGroup(g) ? `${g} (unconfirmed)` : g }))));
  select.value = state.operator;
  select.addEventListener("change", () => { state.operator = select.value; render(true); });
}

function setOperator(value) {
  state.operator = value;
  if (hasOperators()) $("#operator").value = value;
  render(true);
}

const joinAnd = (xs) => (xs.length < 2 ? xs.join("") : `${xs.slice(0, -1).join(", ")} and ${xs[xs.length - 1]}`);
const plural = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

function renderNote(rows) {
  const have = rows.filter((r) => r.value != null).length;
  const box = $("#basket-note");
  if (state.measure !== BASKET) {
    box.replaceChildren(`Sold at ${have} of ${plural(rows.length, "store")}${state.borough ? ` in ${state.borough}` : ""}. Regular menu price, before tax.`);
    return;
  }
  const parts = [el("b", { text: "The basket" }),
    ` is one of each: ${joinAnd(data.meta.basket.map((b) => b.label))}, added up at regular menu prices before tax. ` +
    "Same order at every store."];
  const swaps = data.meta.basket.filter((b) => b.alternates?.length).map((b) => b.label);
  if (swaps.length) parts.push(` A store without the ${joinAnd(swaps)} gets a same-price drink of the same size instead.`);
  if (have < rows.length) parts.push(` ${plural(rows.length - have, "store")} ${rows.length - have === 1 ? "doesn't" : "don't"} sell one of the items, so ${rows.length - have === 1 ? "it has" : "they have"} no total and no rank.`);
  box.replaceChildren(...parts);
}

// ---------- map ----------

function loadLeaflet() {
  if (window.L) return Promise.resolve();
  document.head.append(el("link", { rel: "stylesheet", href: LEAFLET.css, integrity: LEAFLET.cssHash,
    crossorigin: "anonymous", referrerpolicy: "no-referrer" }));
  return new Promise((resolve, reject) => {
    const s = el("script", { src: LEAFLET.js, integrity: LEAFLET.jsHash, crossorigin: "anonymous", referrerpolicy: "no-referrer" });
    s.onload = resolve;
    s.onerror = () => reject(new Error("the map library didn't load"));
    document.head.append(s);
  });
}

/** Start the map when it comes within 300px of the screen; the rest of the page doesn't wait for it. */
function lazyMap() {
  const box = $("#map");
  const start = () => loadLeaflet().then(() => {
    box.replaceChildren();
    initMap();
    const rows = currentRows();
    renderMap(rows, scaleFor(rows), true);
  }).catch((e) => { box.replaceChildren(el("p", { class: "map-wait", text: `Couldn't load the map: ${e.message}` })); });
  if (!("IntersectionObserver" in window)) { start(); return; }
  const io = new IntersectionObserver((entries) => {
    if (entries.some((en) => en.isIntersecting)) { io.disconnect(); start(); }
  }, { rootMargin: "300px" });
  io.observe(box);
}

function initMap() {
  map = L.map("map", { renderer: L.canvas({ tolerance: 6 }), scrollWheelZoom: true, zoomControl: true })
    .setView(city.center, city.zoom);
  // Esri's Dark Gray canvas: free with attribution, no API key. Labels are a separate layer on top.
  const esri = "https://server.arcgisonline.com/ArcGIS/rest/services/Canvas";
  L.tileLayer(`${esri}/World_Dark_Gray_Base/MapServer/tile/{z}/{y}/{x}`, {
    maxZoom: 16,
    attribution: "Tiles &copy; Esri &mdash; Esri, HERE, Garmin, &copy; OpenStreetMap contributors",
  }).addTo(map);
  L.tileLayer(`${esri}/World_Dark_Gray_Reference/MapServer/tile/{z}/{y}/{x}`, { maxZoom: 16, opacity: 0.7 }).addTo(map);
  // Bigger dots once zoomed in to street level.
  map.on("zoomend", () => {
    const r = map.getZoom() >= 13 ? 8 : 6.5;
    for (const m of Object.values(markers)) m.setRadius(m.options.color === MISSING_RING ? r - 2 : r);
  });
}

function tooltipFor(r) {
  return el("div", {},
    el("div", { class: "t-where", text: r.street }),
    el("div", { class: "t-dim", text: `${hood(r) ?? r.city ?? r.borough} · ${areaCode(r.borough)} ${r.zip}` }),
    el("div", {}, el("strong", { text: fmt(r.value) }),
      r.rank != null ? ` · #${r.rank} cheapest` : state.measure === BASKET ? " · missing a basket item" : " · not sold here"));
}

function renderMap(rows, scale, refit) {
  if (!map) return;   // not loaded yet: lazyMap draws it when it arrives
  for (const m of Object.values(markers)) m.remove();
  markers = {};
  // Missing first, then priciest -> cheapest, so the cheapest dots sit on top where stores overlap.
  // All dots are the same size: price is in the color, and every store is equally easy to click.
  const ordered = [...rows].sort((a, b) => (b.value ?? Infinity) - (a.value ?? Infinity));
  const radius = map.getZoom() >= 13 ? 8 : 6.5;
  for (const r of ordered) {
    const m = L.circleMarker([r.latitude, r.longitude], r.value == null
      ? { radius: radius - 2, weight: 2, color: MISSING_RING, fill: true, fillColor: "#0e0e10", fillOpacity: 0.9 }
      : { radius, weight: 1.5, color: "#0b0a0d", fillColor: scale.color(r.value), fillOpacity: 1 });
    m.bindTooltip(tooltipFor(r), { className: "tip", direction: "top", offset: [0, -6] });
    m.on("click", () => { track("map-click", "Map click"); selectStore(r.store_code, "map"); });
    m.addTo(map);
    markers[r.store_code] = m;
  }
  if (refit && rows.length) {
    map.fitBounds(L.latLngBounds(rows.map((r) => [r.latitude, r.longitude])), { padding: [28, 28], maxZoom: 15 });
  }
}

function renderLegend(scale, rows) {
  const box = $("#legend");
  box.replaceChildren();
  if (!scale.count) return;
  const dot = (c) => el("span", { class: "dot", style: `background:${c}`, "aria-hidden": "true" });
  if (scale.min === scale.max) {
    box.append(el("span", { class: "sw" }, dot(scale.color(scale.min)), `${fmt(scale.min)} everywhere`));
  } else {
    box.append(el("span", { class: "steps", role: "list", "aria-label": "Map colors, cheapest to priciest" },
      ...scale.bands.map((b) => el("span", { class: "sw", role: "listitem", title: plural(b.n, "store") },
        dot(b.color), b.lo === b.hi ? fmt(b.lo) : `${fmt(b.lo)}–${num(b.hi)}`))));
  }
  if (rows.some((r) => r.value == null)) {
    box.append(el("span", {}, el("span", { class: "ring", "aria-hidden": "true" }),
      state.measure === BASKET ? "missing a basket item" : "not sold"));
  }
}

// ---------- long receipt ----------

function sortRows(rows) {
  const { sortKey: k, sortDir: d } = state;
  return [...rows].sort((a, b) => {
    const x = a[k], y = b[k];
    if (x == null && y == null) return a.street.localeCompare(b.street);
    if (x == null) return 1;      // missing values always last
    if (y == null) return -1;
    const c = typeof x === "number" ? x - y : String(x).localeCompare(String(y));
    return c * d || a.street.localeCompare(b.street);
  });
}

function renderTable(rows, scale) {
  const have = rows.filter((r) => r.value != null).length;
  $("#list-title").textContent = [measureLabel(), state.borough || `All ${areaPlural()}`, opLabel(), `${have} stores`]
    .filter(Boolean).join(" · ");
  for (const th of document.querySelectorAll("#store-table th")) {
    th.setAttribute("aria-sort", th.dataset.key === state.sortKey ? (state.sortDir > 0 ? "ascending" : "descending") : "none");
  }
  const q = state.search.trim().toLowerCase();
  const matches = (r) => [r.street, r.city, r.zip, r.borough, areaCode(r.borough), hood(r)]
    .filter(Boolean).join(" ").toLowerCase().includes(q);
  const shown = q ? rows.filter(matches) : rows;
  // Small screens: the list isn't a scroll box, so show 20 at a time (all when searching).
  const sorted = sortRows(shown);
  const limit = narrow.matches && !q && !state.listAll ? LIST_STEP : Infinity;
  const visible = sorted.slice(0, limit);
  const more = $("#list-more");
  more.hidden = visible.length >= sorted.length;
  more.textContent = `Show all ${sorted.length} stores`;
  $("#store-table tbody").replaceChildren(...visible.map((r) => {
    const price = el("td", { class: "num" });
    if (r.value == null) price.append(el("span", { class: "na", text: state.measure === BASKET ? "no total" : "not sold" }));
    else price.append(el("span", { class: "pip", style: `background:${scale.color(r.value)}`, "aria-hidden": "true" }), num(r.value));
    const tr = el("tr", { "data-code": r.store_code, tabindex: "0" },
      el("td", { class: "num", text: r.rank == null ? "—" : String(r.rank).padStart(2, "0") }),
      el("td", { class: "street" }, el("a", { href: storeHref(r), text: r.street }), el("span", { class: "sub", text: `${hood(r) ?? ""} ${r.zip}`.trim() }),
        operatorText(r) ? el("span", { class: "sub op", text: operatorText(r) }) : null),
      el("td", { text: areaCode(r.borough), title: r.borough }),
      price);
    if (r.store_code === state.active) tr.classList.add("active");
    tr.addEventListener("click", (e) => { if (!e.target.closest("a")) selectStore(r.store_code, "table"); });
    tr.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); selectStore(r.store_code, "table"); } });
    return tr;
  }));
  const missing = rows.length - have;
  if (q) {
    $("#list-foot").textContent = shown.length ? `${shown.length} of ${plural(rows.length, "store")} match "${state.search.trim()}"` : `No store matches "${state.search.trim()}"`;
    return;
  }
  $("#list-foot").textContent = missing
    ? `${plural(missing, "store")} ${state.measure === BASKET ? "missing a basket item" : "not selling it"}, listed last`
    : "";
}

// ---------- fine print ----------

function renderSpread() {
  $("#spread-title").textContent = `${measureLabel()}: the cheapest and priciest store in each ${areaWord()}, and the gap between them.`;
  $("#spread-heading").textContent = `Prices by ${areaWord()}`;
  const by = {};
  for (const s of data.stores) {
    if (!opMatch(s)) continue;
    const v = valueAt(s);
    if (v == null) continue;
    const b = (by[s.borough] ??= { n: 0, min: Infinity, max: -Infinity });
    b.n++; b.min = Math.min(b.min, v); b.max = Math.max(b.max, v);
  }
  const boros = areaOrder().filter((b) => by[b]);
  const tbody = $("#spread-table tbody");
  if (!boros.length) {
    tbody.replaceChildren(el("tr", {}, el("td", { colspan: "4", text: "No store sells it." })));
    return;
  }
  const allMin = Math.min(...boros.map((b) => by[b].min)), allMax = Math.max(...boros.map((b) => by[b].max));
  tbody.replaceChildren(...boros.map((name) => {
    const b = by[name];
    const tr = el("tr", {},
      el("td", { title: name }, name, el("span", { class: "area-n", text: `${b.n}` })),
      el("td", { class: `num${b.min === allMin ? " lo" : ""}`, text: num(b.min) }),
      el("td", { class: `num${b.max === allMax ? " hi" : ""}`, text: num(b.max) }),
      el("td", { class: "num", text: num(b.max - b.min) }));
    if (name === state.borough) tr.classList.add("active");
    return tr;
  }));
}

function renderChanges() {
  const box = $("#changes");
  const prev = data.meta.previous_run_date;
  if (!prev) {
    box.replaceChildren(el("p", { class: "empty", text: "This is the first week of prices for this city, so there's nothing to compare with yet." }));
    return;
  }
  const shownStores = new Set(data.stores.filter(opMatch).map((s) => s.store_code));
  let rows = data.changes.filter((c) => (!state.borough || c.borough === state.borough) && shownStores.has(c.store_code));
  if (state.measure !== BASKET) rows = rows.filter((c) => c.item_id === state.measure);
  if (!rows.length) {
    box.replaceChildren(el("p", { class: "empty",
      text: `No price changes${state.measure !== BASKET ? " for this item" : ""}${state.borough ? ` in ${state.borough}` : ""} between ${longDate(prev)} and ${longDate(data.meta.run_date)}.` }));
    return;
  }
  // One row per menu item; open it for the stores. Items that changed at the most stores first.
  const groups = new Map();
  for (const c of rows) {
    const g = groups.get(c.item_id) ?? { name: clean(c.item_name), rows: [] };
    g.rows.push(c);
    groups.set(c.item_id, g);
  }
  const list = [...groups.values()].sort((a, b) => b.rows.length - a.rows.length || a.name.localeCompare(b.name));
  const signed = (v) => `${v > 0 ? "+" : "−"}${fmt(Math.abs(v))}`;
  const GROUPS_SHOWN = 10;
  const shown = state.changesAll ? list : list.slice(0, GROUPS_SHOWN);
  const items = shown.map((g) => {
    const ch = g.rows.map((c) => c.change);
    const lo = Math.min(...ch), hi = Math.max(...ch);
    const ups = ch.filter((v) => v > 0).length;
    const dir = ups === ch.length ? "up" : ups === 0 ? "down" : "";
    const range = lo === hi ? signed(lo) : `${signed(lo)} to ${signed(hi)}`;
    const sortedRows = [...g.rows].sort((a, b) => Math.abs(b.change) - Math.abs(a.change) || a.street.localeCompare(b.street));
    return el("details", { class: "change-group" },
      el("summary", {},
        el("span", { class: "cg-name" }, g.name,
          el("span", { class: "cg-n", text: `${plural(g.rows.length, "store")}${dir === "" ? `, ${ups} up and ${ch.length - ups} down` : ""}` })),
        el("span", { class: `cg-d ${dir}`, text: range })),
      el("table", { class: "slip" },
        el("thead", {}, el("tr", {}, el("th", { text: "Store" }), el("th", { class: "num", text: "Was" }), el("th", { class: "num", text: "Now" }))),
        el("tbody", {}, ...sortedRows.map((c) => el("tr", {},
          el("td", {}, el("a", { href: storeHref(c), text: c.street }), ` `, el("span", { class: "area-n", text: areaCode(c.borough) })),
          el("td", { class: "num", text: num(c.old_price) }),
          el("td", { class: `num ${c.change > 0 ? "up" : "down"}`, text: num(c.new_price) }))))));
  });
  const meta = el("p", { class: "change-meta" },
    el("b", { text: plural(rows.length, "price change") }), ` across ${plural(list.length, "item")}, `,
    `prices checked ${longDate(data.meta.run_date)} compared with ${longDate(prev)}.`);
  const nodes = [meta, el("div", { class: "changes-list" }, ...items)];
  if (list.length > GROUPS_SHOWN) {
    const btn = el("button", { type: "button", class: "change-more",
      text: state.changesAll ? `Show the top ${GROUPS_SHOWN} only` : `Show all ${list.length} items` });
    btn.addEventListener("click", () => { state.changesAll = !state.changesAll; renderChanges(); });
    nodes.push(btn);
  }
  box.replaceChildren(...nodes);
}

const longDate = (iso) => new Date(`${iso}T12:00:00`).toLocaleDateString("en-US", { month: "long", day: "numeric", year: "numeric" });

// ---------- operators chart ----------

/** Dot plot, one row per operator group: dot = average basket, line = the group's cheapest
 *  to priciest store. Hollow dot + "unconfirmed" tag where any store is unconfirmed. Always
 *  the basket (the comparable measure), whatever item is picked above. */
function renderOperators() {
  const section = $("#operators");
  const groups = (data.operators || [])
    .filter((r) => r.dimension === "operator_group" && r.avg_basket != null)
    .sort((a, b) => b.avg_basket - a.avg_basket || a.name.localeCompare(b.name));
  section.hidden = !groups.length;
  if (!groups.length) return;

  const total = groups.reduce((n, g) => n + g.stores_with_basket, 0);
  $("#ops-sub").textContent =
    `Average basket total for each company that runs stores here (${total} stores with a basket total). ` +
    "The dot is the average; the line runs from the group's cheapest store to its priciest. A hollow dot means " +
    "at least one of its stores is unconfirmed. Select a row to show only that group's stores.";

  const own = Object.fromEntries((data.operators || [])
    .filter((r) => r.dimension === "ownership_type").map((r) => [r.name, r]));
  const fr = own.franchise, co = own[UNCONFIRMED];
  $("#ops-own").replaceChildren(...(fr?.avg_basket != null && co?.avg_basket != null ? [
    "Franchise stores average ", el("strong", { text: fmt(fr.avg_basket) }), ` (${fr.stores_with_basket} stores). `,
    "Stores not on the franchise list (corporate, unconfirmed) average ", el("strong", { text: fmt(co.avg_basket) }),
    ` (${co.stores_with_basket}).`] : []));

  const lo = Math.floor(Math.min(...groups.map((g) => g.min_basket)));
  const hi = Math.ceil(Math.max(...groups.map((g) => g.max_basket)));
  const pct = (v) => `${(100 * (v - lo)) / (hi - lo || 1)}%`;
  const step = hi - lo > 12 ? 4 : 2;
  const ticks = [];
  for (let t = Math.ceil(lo / step) * step; t <= hi; t += step) ticks.push(t);

  const tip = $("#ops-tip");
  const showTip = (row, g) => {
    tip.replaceChildren(
      el("div", { class: "t-where", text: g.name }),
      el("div", { class: "t-dim", text: g.ownership_type === "franchise" ? "Franchise" : "Corporate (unconfirmed)" }),
      el("div", {}, el("strong", { text: fmt(g.avg_basket) }), ` average · ${g.stores_with_basket} store(s)`),
      el("div", { class: "t-dim", text: `Range ${fmt(g.min_basket)} – ${fmt(g.max_basket)}` +
        (g.avg_item_spread != null ? ` · items vary ${fmt(g.avg_item_spread)} on avg` : "") }),
      ...(g.unconfirmed_stores ? [el("div", { class: "t-dim", text: `${g.unconfirmed_stores} of ${g.stores} store(s) unconfirmed` })] : []));
    tip.hidden = false;
    const box = section.getBoundingClientRect(), r = row.getBoundingClientRect();
    tip.style.top = `${r.bottom - box.top + 4}px`;
    tip.style.left = `${Math.max(0, Math.min(r.left - box.left + r.width / 2 - tip.offsetWidth / 2, box.width - tip.offsetWidth))}px`;
  };
  const hideTip = () => { tip.hidden = true; };

  const rows = groups.map((g) => {
    const unconf = g.unconfirmed_stores > 0;
    const value = `grp:${g.name}`;
    const n = g.stores_with_basket;
    const label = `${g.name}: average basket ${fmt(g.avg_basket)} across ${n} stores, ` +
      `from ${fmt(g.min_basket)} to ${fmt(g.max_basket)}${unconf ? `; ${g.unconfirmed_stores} unconfirmed` : ""}. Filter to this group.`;
    const row = el("div", { class: `ops-row${state.operator === value ? " active" : ""}`, role: "button", tabindex: "0",
      "aria-pressed": String(state.operator === value), "aria-label": label },
      el("div", { class: "ops-name" },
        el("span", { class: "n", text: g.name }),
        el("span", { class: "meta", text: `${n} store${n === 1 ? "" : "s"}${g.ownership_type === "franchise" ? "" : " · corporate"}` }),
        unconf ? el("span", { class: "tag", text: "unconfirmed" }) : null),
      el("div", { class: "ops-track", "aria-hidden": "true" },
        ...ticks.map((t) => el("span", { class: "grid", style: `left:${pct(t)}` })),
        g.max_basket > g.min_basket
          ? el("span", { class: "range", style: `left:${pct(g.min_basket)};width:calc(${pct(g.max_basket)} - ${pct(g.min_basket)})` })
          : null,
        el("span", { class: `dot${unconf ? " hollow" : ""}`, style: `left:${pct(g.avg_basket)}` })),
      el("div", { class: "ops-val", text: fmt(g.avg_basket) }));
    const toggle = () => setOperator(state.operator === value ? "" : value);
    row.addEventListener("click", toggle);
    row.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); toggle(); } });
    row.addEventListener("pointerenter", () => showTip(row, g));
    row.addEventListener("pointerleave", hideTip);
    row.addEventListener("focus", () => showTip(row, g));
    row.addEventListener("blur", hideTip);
    return row;
  });
  const axis = el("div", { class: "ops-row ops-axis", "aria-hidden": "true" },
    el("div", { class: "ops-name" }),
    el("div", { class: "ops-track" }, ...ticks.map((t) => el("span", { class: "tick", style: `left:${pct(t)}`, text: `$${t}` }))),
    el("div", { class: "ops-val" }));
  $("#ops-chart").replaceChildren(...rows, axis);

  $("#ops-table tbody").replaceChildren(...groups.map((g) => el("tr", {},
    el("td", { text: g.name + (g.unconfirmed_stores ? " (unconfirmed)" : "") }),
    el("td", { text: g.ownership_type === "franchise" ? "Franchise" : "Corporate (unconfirmed)" }),
    el("td", { class: "num", text: String(g.stores_with_basket) }),
    el("td", { class: "num", text: num(g.avg_basket) }),
    el("td", { class: "num", text: num(g.min_basket) }),
    el("td", { class: "num", text: num(g.max_basket) }),
    el("td", { class: "num", text: num(g.avg_item_spread) }))));
}

// ---------- interaction ----------

function selectStore(code, from) {
  state.active = code;
  for (const tr of document.querySelectorAll("#store-table tbody tr")) tr.classList.toggle("active", tr.dataset.code === code);
  const m = map ? markers[code] : null;
  if (m) {
    if (from === "table") map.setView(m.getLatLng(), Math.max(map.getZoom(), 14));
    m.openTooltip();
  }
  if (from === "map") {
    const find = () => document.querySelector(`#store-table tbody tr[data-code="${CSS.escape(code)}"]`);
    // On small screens the row may be past the first 20: show the whole list first.
    if (!find() && !state.listAll) { state.listAll = true; render(); }
    const tr = find();
    // Big screens scroll inside the list; small screens leave the page where it is (the
    // tooltip on the map already names the store).
    if (tr && !narrow.matches) {
      const box = tr.closest(".list-scroll");
      box.scrollTo({ top: tr.offsetTop - box.clientHeight / 2, behavior: reduceMotion.matches ? "auto" : "smooth" });
    }
  }
}

function wireList() {
  $("#list-more").addEventListener("click", () => { state.listAll = true; render(); });
  narrow.addEventListener("change", () => render());
}

function wireSorting() {
  for (const th of document.querySelectorAll("#store-table th")) {
    th.querySelector("button").addEventListener("click", () => {
      const k = th.dataset.key;
      state.sortDir = state.sortKey === k ? -state.sortDir : 1;
      state.sortKey = k;
      render();
    });
  }
}

function render(refit = false) {
  const rows = currentRows();
  data.rankedCount = rows.filter((r) => r.value != null).length;
  const scale = scaleFor(rows);
  renderBoard(rows);
  renderNote(rows);
  renderMap(rows, scale, refit);
  renderLegend(scale, rows);
  renderTable(rows, scale);
  renderSpread();
  renderChanges();
  renderOperators();
}

/** Pick the city from ?city=, falling back to the first one with data. */
function chooseCity(cities) {
  const want = new URLSearchParams(location.search).get("city");
  return cities.find((c) => c.id === want) ?? cities[0];
}

function renderCityTabs(cities) {
  const nav = $("#city-tabs");
  if (cities.length < 2) { nav.hidden = true; return; }
  nav.replaceChildren(...cities.map((c) => {
    const a = el("a", { href: `?city=${encodeURIComponent(c.id)}`, title: c.name, text: c.short });
    if (c.id === state.city) a.setAttribute("aria-current", "page");
    return a;
  }));
}

let chosenIsDefault = true;

async function main() {
  try {
    const cities = await getJSON("cities");
    if (!cities.length) throw new Error("no cities have data yet");
    const chosen = chooseCity(cities);
    chosenIsDefault = chosen.id === cities[0].id;
    state.city = chosen.id;
    city = CITIES[chosen.id] ?? FALLBACK_CITY;
    renderCityTabs(cities);
    const [meta, stores, items, prices, changes] = await Promise.all(
      ["meta", "stores", "items", "prices", "price_changes"].map(getCityJSON));
    const operators = meta.has_operators ? await getCityJSON("operator_summary").catch(() => []) : [];
    data = { meta, stores, items, prices, changes, operators, priceIndex: {},
      itemsById: Object.fromEntries(items.map((i) => [i.item_id, i])) };
  } catch (e) {
    $("#h-lo").textContent = "No prices.";
    $("#h-lo-where").textContent = "";
    $("#h-hi").textContent = "";
    $("#quip").textContent = `Couldn't load this week's prices (${e.message}). Try reloading.`;
    return;
  }
  const name = data.meta.city?.name ?? "";
  document.title = `${name} Taco Bell Prices`.trim();
  $("#brand-city").textContent = cityShort();
  for (const h of document.querySelectorAll(".area-head")) h.textContent = city.tableHead;
  const run = new Date(`${data.meta.run_date}T12:00:00`);
  $("#run-info").replaceChildren(
    "Prices checked ", el("time", { datetime: data.meta.run_date, text: run.toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" }) }),
    ` · ${data.meta.store_count} stores · ${data.meta.item_count} items`);
  // The homepage HTML already answers for the first city; say the same for any other.
  const ranked = data.stores.filter((s) => s.basket_total != null).sort((a, b) => a.basket_total - b.basket_total);
  if (chosenIsDefault === false && ranked.length) {
    const lo = ranked[0], hi = ranked[ranked.length - 1];
    $("#answer").textContent =
      `The cheapest Taco Bell in ${name} is ${lo.street}, where the basket costs ${fmt(lo.basket_total)}; ` +
      `the priciest is ${hi.street} at ${fmt(hi.basket_total)}.`;
  }
  renderControls();
  wireSorting();
  wireList();
  render(true);
  lazyMap();
}

main();
