/* Persist TradingView's chart and viewport across Streamlit fragment updates. */
const states = new WeakMap();
const priceFormatters = new Map();
const historyKey = Symbol.for("atlas.terminal.history.v1");
const chartHistory = window[historyKey] ||= new Map();
let library;

function loadLibrary() {
    if (window.LightweightCharts) return Promise.resolve(window.LightweightCharts);
    if (!library) {
        library = new Promise((resolve, reject) => {
            const script = document.createElement("script");
            script.src = new URL("app/static/tradingview/lightweight-charts-5.0.9.js", document.baseURI);
            script.integrity = "sha384-6/iv/tWhS2LqjhNmDWcisQfhsuS0IqxtaOo1ZnA8dzgpK1sYsn8Al1icSvt0qirp";
            script.crossOrigin = "anonymous";
            script.onload = () => resolve(window.LightweightCharts);
            script.onerror = () => reject(new Error("TradingView script failed"));
            document.head.appendChild(script);
        }).catch(error => {
            library = undefined;
            throw error;
        });
    }
    return library;
}

// The official index contains observations, not traded OHLC candles.
function indexBars(bars, mode, aggregate = 10) {
    if (mode === "area") {
        const points = [];
        for (const bar of bars) {
            const previous = points.at(-1);
            if (previous && bar.time - previous.time > 5) points.push({time: previous.time + 1});
            points.push({time: bar.time, value: bar.close});
        }
        return points;
    }
    const buckets = new Map();
    for (const bar of bars) {
        const time = Math.floor(bar.time / aggregate) * aggregate;
        const price = bar.close;
        const old = buckets.get(time);
        if (old) {
            old.high = Math.max(old.high, price);
            old.low = Math.min(old.low, price);
            old.close = price;
        } else buckets.set(time, {time, open: price, high: price, low: price, close: price});
    }
    return [...buckets.values()];
}

function initialize(shell, host, latency, api) {
    const chart = api.createChart(host, {
        autoSize: true,
        layout: { background: {color: "#100c12"}, textColor: "#b7a6b6", fontSize: 11, attributionLogo: true },
        grid: { vertLines: {color: "#241b27"}, horzLines: {color: "#2b202c"} },
        rightPriceScale: { borderColor: "#3c2b3b", minimumWidth: 66, scaleMargins: {top: .16, bottom: .14} },
        timeScale: { timeVisible: true, secondsVisible: false, borderColor: "#3c2b3b", rightOffset: 3,
            minBarSpacing: .7, fixLeftEdge: false, shiftVisibleRangeOnNewBar: true },
        crosshair: { mode: api.CrosshairMode.Normal, vertLine: {color: "#b89baa", labelBackgroundColor: "#633044"},
            horzLine: {color: "#b89baa", labelBackgroundColor: "#633044"} },
        handleScale: { pinch: true, axisPressedMouseMove: true, mouseWheel: true },
        handleScroll: { vertTouchDrag: true, horzTouchDrag: true, pressedMouseMove: true, mouseWheel: true },
    });
    const saved = readChartPreferences();
    const state = {chart, shell, host, api, latency, bars: new Map(), window: saved.window || "all",
        mode: null, choice: saved.choice || "area", source: saved.source || "index",
        aggregate: saved.aggregate || 10, auto: saved.auto !== false, following: true,
        streams: new Map(), guides: new Map(), overlays: saved.overlays || {}, events: new AbortController()};
    const listen = (element, name, fn, options = {}) =>
        element.addEventListener(name, fn, {...options, signal: state.events.signal});
    const scale = chart.timeScale();
    const live = shell.querySelector(".oracle-terminal-live");
    const auto = shell.querySelector(".oracle-terminal-auto");
    const source = shell.querySelector(".oracle-terminal-source");
    const aggregate = shell.querySelector(".oracle-terminal-aggregate");
    source.value = state.source;
    aggregate.value = String(state.aggregate);
    auto.setAttribute("aria-pressed", String(state.auto));
    chart.priceScale?.("right").applyOptions({autoScale: state.auto});
    listen(live, "click", () => {
        setFollowing(state, true);
        if (state.last !== undefined) scale.scrollToRealTime?.();
        saveViewport(state);
    });
    listen(auto, "click", () => {
        state.auto = !state.auto;
        auto.setAttribute("aria-pressed", String(state.auto));
        chart.priceScale?.("right").applyOptions({autoScale: state.auto});
        saveChartPreferences(state);
    });
    listen(shell.querySelector(".oracle-terminal-reset"), "click", () => {
        state.auto = true;
        auto.setAttribute("aria-pressed", "true");
        chart.priceScale?.("right").applyOptions({autoScale: true});
        setFollowing(state, true);
        fitWindow(state);
        saveChartPreferences(state);
        saveViewport(state);
    });
    listen(source, "change", () => {
        saveViewport(state);
        state.source = source.value;
        saveChartPreferences(state);
        if (state.data) draw(state, state.data);
    });
    listen(aggregate, "change", () => {
        saveViewport(state);
        state.aggregate = Number(aggregate.value);
        saveChartPreferences(state);
        if (state.data) draw(state, state.data);
    });
    for (const toggle of shell.querySelectorAll("[data-overlay]")) {
        if (toggle.dataset.overlay in state.overlays) toggle.checked = state.overlays[toggle.dataset.overlay];
        listen(toggle, "change", () => {
            state.overlays[toggle.dataset.overlay] = toggle.checked;
            saveChartPreferences(state);
            if (state.data) draw(state, state.data);
        });
    }
    const pointers = new Map();
    const beginGesture = () => {
        state.gestureUntil = Date.now() + 350;
        setFollowing(state, false);
    };
    listen(host, "wheel", beginGesture, {passive: true});
    listen(host, "pointerdown", event => {
        pointers.set(event.pointerId, [event.clientX, event.clientY]);
        if (pointers.size > 1) beginGesture();
    }, {passive: true});
    listen(host, "pointermove", event => {
        const origin = pointers.get(event.pointerId);
        if (origin && (pointers.size > 1 || Math.hypot(event.clientX - origin[0], event.clientY - origin[1]) > 4))
            beginGesture();
    }, {passive: true});
    for (const event of ["pointerup", "pointercancel", "lostpointercapture", "pointerleave"])
        listen(host, event, e => pointers.delete(e.pointerId), {passive: true});
    state.rangeChanged = logical => {
        if (!logical || state.drawing || state.last === undefined) return;
        // Only horizontal gestures that actually reach the right edge resume following.
        if (Date.now() <= (state.gestureUntil || 0)
            && logical.to >= state.bars.size - 1
            && (state.priorRight ?? logical.to) < state.bars.size - 1) setFollowing(state, true);
        state.priorRight = logical.to;
        saveViewport(state);
        refreshMarkers(state);
    };
    scale.subscribeVisibleLogicalRangeChange?.(state.rangeChanged);
    state.crosshair = event => {
        const bar = event.seriesData?.get(state.series);
        const values = bar && ["open", "high", "low", "close"].map(key => bar[key]);
        showReversalDetail(state, event.time);
        const time = Number.isFinite(event.time) ? new Date(event.time * 1000).toISOString().slice(11, 19) + " UTC" : "";
        shell.querySelector(".oracle-terminal-tooltip").textContent = values?.every(Number.isFinite)
            ? time + "  " + values.map((n, i) => ["O", "H", "L", "C"][i] + " " + formatValue(n, state.precision, state.unit)).join("  ")
            : Number.isFinite(bar?.value) ? time + "  " + formatValue(bar.value, state.precision, state.unit) : "";
    };
    chart.subscribeCrosshairMove?.(state.crosshair);
    const ranges = shell.querySelector(".oracle-terminal-ranges");
    const modes = shell.querySelector(".oracle-terminal-modes");
    listen(ranges, "click", event => {
        const button = event.target.closest("button[data-range]");
        if (!button || !state.data) return;
        state.window = button.dataset.range;
        for (const item of ranges.querySelectorAll("button"))
            item.setAttribute("aria-pressed", String(item === button));
        fitWindow(state);
        saveChartPreferences(state);
        saveViewport(state);
    });
    listen(modes, "click", event => {
        const button = event.target.closest("button[data-mode]");
        if (!button || !state.data || state.data.chart_type !== "index") return;
        saveViewport(state);
        state.choice = button.dataset.mode;
        saveChartPreferences(state);
        for (const item of modes.querySelectorAll("button"))
            item.setAttribute("aria-pressed", String(item === button));
        draw(state, state.data);
    });
    const expand = shell.querySelector(".oracle-terminal-expand");
    function setExpanded(expanded) {
        shell.classList.toggle("is-expanded", expanded);
        expand.setAttribute("aria-expanded", String(expanded));
        expand.setAttribute("aria-label", expanded ? "Close expanded chart" : "Expand chart");
        expand.textContent = expanded ? "×" : "⛶";
        // Lift the component above seasonal effects, and above other content when expanded.
        if (state.wrapper) state.wrapper.style.zIndex = expanded ? "9998" : "41";
    }
    const root = shell.getRootNode();
    state.wrapper = root.host?.closest('[data-testid="stElementContainer"]') || root.host || shell.closest('[data-testid="stElementContainer"]');
    if (state.wrapper) {
        state.wrapper.style.position = "relative";
        state.wrapper.style.zIndex = "41";
    }
    listen(expand, "click", () => setExpanded(!shell.classList.contains("is-expanded")));
    state.keyListener = event => { if (event.key === "Escape") setExpanded(false); };
    listen(document, "keydown", state.keyListener);
    return state;
}

function makeSeries(state, mode, precision) {
    state.guides.clear();
    if (state.series) {
        state.markerLayer?.detach?.();
        state.chart.removeSeries(state.series);
    }
    const common = { lastValueVisible: false, priceLineVisible: false,
        priceFormat: state.unit === "usd" ? {type: "price", precision, minMove: 10 ** -precision}
            : {type: "custom", minMove: 10 ** -precision, formatter: value => formatValue(value, precision, state.unit)},
        autoscaleInfoProvider: original => {
            const info = original();
            const target = state.source === "index" ? state.data?.target?.price : undefined;
            if (!info?.priceRange || !Number.isFinite(target)) return info;
            return {...info, priceRange: {
                minValue: Math.min(info.priceRange.minValue, target),
                maxValue: Math.max(info.priceRange.maxValue, target),
            }};
        },
    };
    state.series = mode === "area" ? state.chart.addSeries(state.api.AreaSeries, {
        ...common, lineColor: "#56d9b6", lineWidth: 3, topColor: "rgba(72,211,174,.29)", bottomColor: "rgba(72,211,174,.015)",
        crosshairMarkerVisible: true, crosshairMarkerRadius: 4, lastPriceAnimation: state.api.LastPriceAnimationMode.OnDataUpdate,
    }) : state.chart.addSeries(state.api.CandlestickSeries, {
        ...common, upColor: "#57cbb3", downColor: "#ed6586", wickUpColor: "#57cbb3",
        wickDownColor: "#ed6586", borderVisible: true, borderUpColor: "#57cbb3", borderDownColor: "#ed6586",
    });
    state.markerLayer = state.api.createSeriesMarkers(state.series, []);
    Object.assign(state, {mode, precision, bars: new Map(), last: undefined, targetLine: null,
        priceLine: null, targetKey: undefined, markers: undefined});
}

function fitWindow(state) {
    const bars = [...state.bars.values()];
    if (state.window === "all" || bars.length < 2) {
        state.chart.timeScale().fitContent();
        return;
    }
    const to = bars.at(-1).time;
    const from = Math.max(bars[0].time, to - Number(state.window));
    if (from < to) state.chart.timeScale().setVisibleRange({from, to});
    else state.chart.timeScale().fitContent();
}

function formatValue(value, precision, unit) {
    if (unit === "cents") return (100 * value).toFixed(1) + "¢";
    if (unit === "percent") return (100 * value).toFixed(1) + "%";
    return displayPrice(value, precision);
}

function readChartPreferences(key = "atlas.chart.preferences.v1") {
    try { return JSON.parse(sessionStorage.getItem(key)) || {}; } catch { return {}; }
}

function writeChartPreferences(key, value) {
    try { sessionStorage.setItem(key, JSON.stringify(value)); } catch { /* optional session storage */ }
}

function saveChartPreferences(state) {
    const {choice, window, source, aggregate, auto, overlays} = state;
    writeChartPreferences("atlas.chart.preferences.v1", {choice, window, source, aggregate, auto, overlays});
}

function saveViewport(state) {
    if (!state.viewKey || !state.bars.size || state.drawing) return;
    if (state.following && state.savedFollowingKey === state.viewKey) return;
    state.savedFollowingKey = state.following ? state.viewKey : null;
    const scale = state.chart.timeScale();
    const viewports = readChartPreferences("atlas.chart.viewports.v1");
    delete viewports[state.viewKey];
    viewports[state.viewKey] = {time: scale.getVisibleRange(), logical: scale.getVisibleLogicalRange?.(),
        first: state.bars.keys().next().value, following: state.following};
    writeChartPreferences("atlas.chart.viewports.v1", Object.fromEntries(Object.entries(viewports).slice(-12)));
}

function setFollowing(state, following) {
    if (state.following === following && state.followingApplied) return;
    state.following = following;
    state.followingApplied = true;
    state.chart.timeScale().applyOptions({shiftVisibleRangeOnNewBar: following});
    const button = state.shell.querySelector(".oracle-terminal-live");
    button.setAttribute("aria-pressed", String(following));
    button.textContent = following ? "Live" : "Return to live";
}

function displayPrice(value, precision) {
    if (!priceFormatters.has(precision)) {
        priceFormatters.set(precision, new Intl.NumberFormat("en-US", {
            style: "currency", currency: "USD", minimumFractionDigits: precision, maximumFractionDigits: precision,
        }));
    }
    return priceFormatters.get(precision).format(value);
}

function renderSummary(shell, data) {
    const info = data.summary;
    shell.classList.toggle("is-contract", Boolean(info));
    for (const selector of [".oracle-terminal-meta", ".oracle-terminal-overview", ".oracle-terminal-quotes", ".oracle-terminal-signal-strip"]) {
        shell.querySelector(selector).hidden = !info;
    }
    if (!info) return;
    const node = key => shell.querySelector('[data-summary="' + key + '"]');
    const put = (key, value) => { node(key).textContent = value ?? "—"; };
    const pct = n => Number.isFinite(n) ? (n * 100).toFixed(1) + "%" : "—";
    const cents = n => Number.isFinite(n) ? (n * 100).toFixed(1) + "¢" : "—";
    put("countdown", info.countdown);
    put("strike", Number.isFinite(info.strike) ? displayPrice(info.strike, data.precision ?? 2) : "—");
    const call = info.confirmed || {};
    put("call", call.side ? (call.side === "YES" ? "▲ UP" : "▼ DOWN") + " · LOCKED" : call.label);
    node("call").dataset.side = call.side || "";
    put("call-detail", (call.detail || "") + (call.remote ? " · ≤30s refresh" : ""));
    put("entry", call.side ? pct(call.confidence) + " est. · " + cents(call.entry) + " ask · " + cents(call.edge) + " edge" : "");
    put("lean", info.live_lean === "INSUFFICIENT EVIDENCE" ? "WAITING" : info.live_lean);
    const p = info.probability_yes;
    const known = Number.isFinite(p) && p >= 0 && p <= 1;
    put("yes", "YES " + pct(known ? p : null));
    put("no", "NO " + pct(known ? 1-p : null));
    const track = shell.querySelector(".oracle-prob-track");
    track.dataset.available = String(known);
    track.querySelector("i").style.width = (known ? p*100 : 0) + "%";
    track.setAttribute("aria-label", known ? "YES " + pct(p) + ", NO " + pct(1-p) : "Probability unavailable");
    put("yes-quote", cents(info.yes_bid) + " / " + cents(info.yes_ask));
    put("no-quote", cents(info.no_bid) + " / " + cents(info.no_ask));
    put("volume", Number.isFinite(info.volume) ? new Intl.NumberFormat("en-US",{notation:"compact",maximumFractionDigits:1}).format(info.volume) : "—");
    put("reversal", info.reversal);
    put("quote-status", info.quote_status);
    put("reason", info.forecast_reason || "");
    const recent = Array.isArray(call.recent) ? call.recent : [];
    shell.querySelector(".oracle-terminal-recent").hidden = !recent.length;
    put("recent", recent.map(win => win ? "✓" : "✗").join(" "));
}

function sameBar(a, b) {
    return a && a.open === b.open && a.high === b.high && a.low === b.low
        && a.close === b.close && a.value === b.value;
}

function marketPoint(data, source) {
    const info = data.summary;
    if (!info) return null;
    const research = source === "probability";
    const at = research ? info.forecast_time : info.quote_time;
    const received = research ? info.forecast_received : info.quote_received;
    if (![at, received, info.server_time].every(Number.isFinite)
        || at > received || received > info.server_time || info.server_time - at > 3) return null;
    let price = info.probability_yes;
    if (!research) {
        const bid = info[source + "_bid"], ask = info[source + "_ask"];
        if (info.quote_status !== "Live" || !Number.isFinite(bid) || !Number.isFinite(ask) || bid > ask) return null;
        price = (bid + ask) / 2;
    }
    return Number.isFinite(price) && price >= 0 && price <= 1 ? {price, received, at, status: "Live"} : null;
}

function ingestStreams(state, data) {
    const changes = new Map();
    function merge(source, samples) {
        if (!samples.length) return;
        let points = state.streams.get(source);
        if (!points) state.streams.set(source, points = new Map());
        let backfill = false, firstChanged = Infinity, dropped = false;
        let latest = state.streamEnds?.get(source);
        if (!points.size) latest = undefined;
        for (const sample of samples) {
            if (!Number.isFinite(sample.time) || !Number.isFinite(sample.close)
                || (Number.isFinite(data.contract_open_epoch) && sample.time < data.contract_open_epoch)) continue;
            if (points.get(sample.time)?.close !== sample.close) {
                firstChanged = Math.min(firstChanged, sample.time);
                if (!points.has(sample.time) && latest !== undefined && sample.time < latest) backfill = true;
            }
            points.set(sample.time, sample);
            latest = Math.max(latest ?? sample.time, sample.time);
        }
        if (backfill) state.streams.set(source, points = new Map([...points].sort(([a], [b]) => a - b)));
        while (points.size > 960) {
            dropped = true;
            points.delete(points.keys().next().value);
        }
        if (Number.isFinite(firstChanged) || dropped) changes.set(source, {firstChanged, latest, dropped});
        (state.streamEnds ||= new Map()).set(source, latest);
    }
    merge("index", data.bars);
    for (const source of ["yes", "no", "probability"]) {
        const sample = marketPoint(data, source);
        if (sample) merge(source, [{time: Math.floor(sample.at), close: sample.price}]);
    }
    return changes;
}

function indexFrame(state, source, mode, reset, change) {
    const points = state.streams.get(source) || new Map();
    const earliest = mode === "candles" && change
        ? Math.floor(change.firstChanged / state.aggregate) * state.aggregate : change?.firstChanged;
    if (reset || change?.dropped || earliest < state.last)
        return {bars: indexBars([...points.values()], mode, state.aggregate), delta: false};
    if (!change) return {bars: [], delta: true};
    const tail = [];
    if (mode === "area" && state.last < earliest) tail.push(points.get(state.last));
    if (change.latest - earliest <= 960) {
        for (let time = earliest; time <= change.latest; time++) if (points.has(time)) tail.push(points.get(time));
    } else {
        for (const point of points.values()) if (point.time >= earliest) tail.push(point);
    }
    return {bars: indexBars(tail.filter(Boolean), mode, state.aggregate).filter(bar => bar.time >= earliest
        || (mode === "area" && bar.time > state.last)), delta: true};
}

function marker(time, category, text, above = true) {
    return {time, category, position: above ? "aboveBar" : "belowBar", shape: above ? "arrowDown" : "arrowUp",
        text, color: above ? "#f788a3" : "#80e0bc"};
}

// Show only actual warnings and forecast flips. Use display-space spacing so
// nearby events never turn into a stack of labels at the current zoom level.
function compactReversals(state, rows = [], mode) {
    if (state.overlays.reversal === false) return [];
    const candidates = [];
    const scale = state.chart.timeScale();
    for (const row of rows) {
        if (!["warning", "confirmed"].includes(row.event) || !Number.isFinite(row.time)) continue;
        const bucket = mode === "candles" ? Math.floor(row.time / state.aggregate) * state.aggregate : row.time;
        const time = (mode === "candles" ? [bucket] : [bucket, bucket - 1, bucket - 2, bucket - 3])
            .find(t => Number.isFinite(state.bars.get(t)?.value ?? state.bars.get(t)?.close));
        if (time === undefined) continue;
        candidates.push({row, time, x: scale.timeToCoordinate?.(time)});
    }
    // Keep a confirmed flip over a nearby warning. For equal priority use the
    // more recent event, including when several events land in the same candle.
    candidates.sort((a, b) => Number(b.row.event === "confirmed") - Number(a.row.event === "confirmed")
        || b.row.time - a.row.time);
    const kept = [];
    for (const point of candidates) {
        if (kept.some(p => p.time === point.time || (Number.isFinite(p.x) && Number.isFinite(point.x)
            ? Math.abs(p.x - point.x) < 34 : Math.abs(p.time - point.time) < 20))) continue;
        kept.push(point);
    }
    return kept.map(({row, time}) => ({
        time, category: "reversal", eventTime: row.time, detail: row.text,
        position: row.side === "YES" ? "belowBar" : "aboveBar", shape: "circle", size: 0.65,
        color: row.event === "confirmed" ? "#d0b8ff" : "#ff9d75",
    }));
}

function showReversalDetail(state, at) {
    const detail = state.shell.querySelector(".oracle-reversal-detail");
    const rows = state.displayedReversals || [];
    const selected = rows.find(row => row.time === at) || rows.at(-1);
    detail.hidden = !selected;
    detail.textContent = selected ? "● " + selected.detail + " · " +
        new Date(selected.eventTime * 1000).toISOString().slice(11, 19) + " UTC" : "";
    if (selected) detail.style.color = selected.color;
}

function refreshMarkers(state) {
    if (!state.data || !state.markerLayer) return;
    const index = state.data.chart_type === "index";
    const markerData = chartMarkers(state, state.data, index ? state.source : "trades", state.mode);
    const serial = JSON.stringify(markerData);
    if (serial === state.markers) return;
    // Keep event details in HTML below the plot, not in the TradingView canvas.
    state.displayedReversals = markerData.filter(item => item.category === "reversal");
    state.markerLayer.setMarkers(markerData.map(({detail, eventTime, ...mark}) => mark));
    state.markers = serial;
    showReversalDetail(state);
}

function chartMarkers(state, data, source, mode) {
    if (source === "trades") return (data.markers || []).filter(item => state.bars.has(item.time));
    let events = source === "index" && state.overlays.leviathan !== false
        ? (data.markers || []).slice() : [];
    const overlays = data.overlays || {};
    events.push(...compactReversals(state, overlays.reversals, mode));
    if (state.overlays.confirmed !== false && overlays.confirmed)
        events.push(marker(overlays.confirmed.time, "confirmed", "Oracle " + overlays.confirmed.side,
            overlays.confirmed.side === "NO"));
    if (state.overlays.aegis && overlays.aegis)
        events.push(marker(overlays.aegis.time, "aegis", overlays.aegis.text));
    if (state.overlays.viper !== false)
        events.push(...(overlays.viper || []).map(row => marker(row.time, "viper", row.text, row.exit)));
    if (state.overlays.paper !== false && typeof paperStates !== "undefined") {
        const root = state.shell.querySelector(".atlas-paper");
        const rows = paperStates.get(root)?.account?.trades || [];
        for (const row of rows.filter(row => row.ticker === data.target?.id).slice(-30)) {
            if (source === "yes" && row.side !== "YES" || source === "no" && row.side !== "NO") continue;
            events.push(marker(Math.floor(Date.parse(row.at) / 1000), "paper", "Paper " + row.side + " entry", false));
            if (row.status === "sold")
                events.push(marker(Math.floor(Date.parse(row.exit_at) / 1000), "paper", "Paper exit"));
        }
    }
    return events.map(item => {
        if (item.category === "reversal") return item;
        if (!item.category && mode === "candles")
            return {...item, time: Math.floor(item.time / state.aggregate) * state.aggregate};
        if (!item.category) return item;
        const eventTime = mode === "candles" ? Math.floor(item.time / state.aggregate) * state.aggregate : item.time;
        // Place annotations on real samples near the event, never on gap placeholders.
        const existing = [eventTime, eventTime - 1, eventTime - 2, eventTime - 3]
            .find(time => Number.isFinite(state.bars.get(time)?.value ?? state.bars.get(time)?.close));
        return {...item, time: existing};
    }).filter(item => state.bars.has(item.time)).sort((a, b) => a.time - b.time).slice(-100);
}

function updateGuides(state, source) {
    const overlays = state.data.overlays || {};
    const structure = source === "index" && state.overlays.structure ? overlays.structure : null;
    const ema = source === "index" && state.overlays.ema ? overlays.ema : null;
    for (const [title, price] of [["Support", structure?.support], ["Resistance", structure?.resistance],
                                  ["EMA 12", ema?.ema12], ["EMA 26", ema?.ema26]]) {
        const current = state.guides.get(title);
        if (!Number.isFinite(price) && current) {
            state.series.removePriceLine(current.line);
            state.guides.delete(title);
        } else if (Number.isFinite(price) && current && current.price !== price) {
            current.line.applyOptions({price});
            current.price = price;
        } else if (Number.isFinite(price) && !current) {
            state.guides.set(title, {price, line: state.series.createPriceLine({title, price,
                color: "#b4a1cb", lineWidth: 1, lineStyle: state.api.LineStyle.Dotted, axisLabelVisible: true})});
        }
    }
}

function disposeChart(state) {
    state.events.abort();
    if (typeof paperStates !== "undefined") {
        const root = state.shell.querySelector(".atlas-paper");
        const paper = paperStates.get(root);
        if (paper?.visibilityListener) document.removeEventListener("visibilitychange", paper.visibilityListener);
        if (root) paperStates.delete(root);
    }
    state.chart.timeScale().unsubscribeVisibleLogicalRangeChange?.(state.rangeChanged);
    state.chart.unsubscribeCrosshairMove?.(state.crosshair);
    state.markerLayer?.detach?.();
    state.chart.remove();
}

function draw(state, data) {
    state.drawing = true;
    state.data = data;
    const index = data.chart_type === "index";
    const source = index ? state.source : "trades";
    state.unit = source === "yes" || source === "no" ? "cents" : source === "probability" ? "percent" : "usd";
    const mode = index ? state.choice : "candles";
    const precision = index && source !== "index" ? 3 :
        Math.max(0, Math.min(8, Number.isInteger(data.precision) ? data.precision : 2));
    for (const selector of [".oracle-terminal-ranges", ".oracle-terminal-modes", ".oracle-terminal-source",
                            ".oracle-terminal-aggregate", ".oracle-terminal-overlays"])
        state.shell.querySelector(selector).hidden = !index;
    for (const button of state.shell.querySelectorAll("[data-range]"))
        button.setAttribute("aria-pressed", String(button.dataset.range === state.window));
    for (const button of state.shell.querySelectorAll("[data-mode]"))
        button.setAttribute("aria-pressed", String(button.dataset.mode === state.choice));
    const instrument = JSON.stringify([data.asset, data.target?.id ?? null, index]);
    const changedAsset = state.instrument !== instrument;
    if (changedAsset) {
        state.instrument = instrument;
        const previous = index ? chartHistory.get(instrument) : null;
        state.streams = previous?.streams || new Map();
        state.streamEnds = previous?.ends || new Map();
    }
    let changes;
    if (index) {
        changes = ingestStreams(state, data);
        if (changedAsset) {
            chartHistory.delete(instrument);
            chartHistory.set(instrument, {streams: state.streams, ends: state.streamEnds});
            while (chartHistory.size > 3) chartHistory.delete(chartHistory.keys().next().value);
        }
    }
    const seconds = Boolean(data.seconds_visible);
    if (state.secondsVisible !== seconds) {
        state.secondsVisible = seconds;
        state.chart.timeScale().applyOptions({secondsVisible: seconds});
    }
    const viewKey = JSON.stringify([instrument, source, mode, mode === "candles" ? state.aggregate : null]);
    const viewChanged = state.viewKey !== viewKey;
    const changedMode = state.mode !== mode || state.precision !== precision || state.seriesSource !== source;
    const oldBars = state.bars;
    const scale = state.chart.timeScale();
    const first = oldBars.keys().next().value;
    const reset = changedMode || changedAsset || viewChanged || !oldBars.size;
    const {bars, delta: appendOnly} = index ? indexFrame(state, source, mode, reset, changes.get(source))
        : {bars: data.bars, delta: false};
    const firstFill = !oldBars.size && bars.length > 0;
    let replace = changedMode || changedAsset || viewChanged || firstFill;
    if (!replace && !appendOnly && bars.length) {
        // Find structural differences before issuing updates. A changed historical
        // slot or a missing slot needs one reconciliation, not a partial update.
        replace = oldBars.size > bars.length || bars.some(bar => bar.time < state.last &&
            !sameBar(oldBars.get(bar.time), bar)) || bars[0].time !== first;
    }
    if (changedMode) makeSeries(state, mode, precision);
    state.seriesSource = source;
    if (replace) {
        const before = {time: scale.getVisibleRange(), logical: scale.getVisibleLogicalRange?.(),
            first, following: state.following};
        state.series.setData(bars);
        state.bars = new Map(bars.map(bar => [bar.time, bar]));
        state.last = bars.at(-1)?.time;
        state.viewKey = viewKey;
        if (bars.length) {
            const priorView = viewChanged || firstFill ? readChartPreferences("atlas.chart.viewports.v1")[viewKey] : before;
            const saved = priorView || (!changedAsset && !before.following ? {time: before.time, following: false} : null);
            if (saved && !saved.following && (saved.time || saved.logical)) {
                setFollowing(state, false);
                const oldStart = bars.findIndex(bar => bar.time === saved.first);
                if (oldStart >= 0 && saved.logical && scale.getVisibleLogicalRange && !changedMode)
                    scale.setVisibleLogicalRange({from: saved.logical.from + oldStart, to: saved.logical.to + oldStart});
                else if (saved.time && saved.time.to >= bars[0].time && saved.time.from <= state.last)
                    scale.setVisibleRange(saved.time);
                else fitWindow(state);
            } else if (viewChanged || firstFill) {
                setFollowing(state, true);
                if (!index && bars.length > 180)
                    scale.setVisibleLogicalRange({from: bars.length - 180, to: bars.length + 3});
                else fitWindow(state);
            } else if (before.logical && before.first === bars[0].time) {
                const added = bars.length - oldBars.size;
                scale.setVisibleLogicalRange({from: before.logical.from + added, to: before.logical.to + added});
            }
        }
    } else {
        for (const bar of bars) {
            if (sameBar(state.bars.get(bar.time), bar)) continue;
            state.series.update(bar);
            state.bars.set(bar.time, bar);
            state.last = bar.time;
        }
    }
    const target = source === "index" ? data.target : null;
    const targetKey = target ? target.id + ":" + target.price : null;
    if (targetKey !== state.targetKey) {
        if (state.targetLine) state.series.removePriceLine(state.targetLine);
        state.targetLine = target ? state.series.createPriceLine({
            price: target.price, color: "#ff6686", title: "Target", lineWidth: 2,
            lineStyle: state.api.LineStyle.Dashed, axisLabelVisible: true,
        }) : null;
        state.targetKey = targetKey;
    }

    updateGuides(state, source);
    const pressure = state.shell.querySelector(".oracle-terminal-pressure");
    const flow = data.overlays?.pressure;
    pressure.hidden = state.overlays.leviathan === false || !Number.isFinite(flow);
    pressure.textContent = pressure.hidden ? "" : flow === 0 ? "Leviathan · Balanced Kalshi trade flow"
        : `Leviathan · ${Math.abs(flow * 100).toFixed(0)}% ${flow > 0 ? "YES" : "NO"} trade imbalance · 5s`;
    refreshMarkers(state);
    const price = state.shell.querySelector(".oracle-terminal-price");
    const delta = state.shell.querySelector(".oracle-terminal-delta");
    const status = state.shell.querySelector(".oracle-terminal-status");
    const label = state.shell.querySelector(".oracle-terminal-label");
    const sampled = source === "index" || source === "trades";
    const sample = sampled ? {price: data.price, status: data.status, received: data.received, at: data.trade_time}
        : marketPoint(data, source);
    const live = Number.isFinite(sample?.price) && sample.status === "Live";
    const last = state.bars.get(state.last);
    const displayed = Number.isFinite(sample?.price) ? sample.price : last?.value ?? last?.close;
    const names = {index: "OFFICIAL INDEX", yes: "KALSHI YES MIDPOINT", no: "KALSHI NO MIDPOINT",
        probability: "ORACLE YES PROBABILITY · RESEARCH", trades: "MARKET"};
    label.textContent = `${data.asset} / ${names[source]}`;
    price.textContent = Number.isFinite(displayed) ? formatValue(displayed, precision, state.unit) : "—";
    status.textContent = live ? "● LIVE" : sample?.status || (last ? "Historical" : "Waiting");
    status.dataset.live = String(live);
    if (Number.isFinite(displayed) && target) {
        const d = displayed - target.price;
        delta.textContent = d === 0 ? "At target" : `${displayPrice(Math.abs(d), precision)} ${d > 0 ? "above" : "below"} target`;
        delta.style.color = d > 0 ? "#56d9b6" : d < 0 ? "#ff7893" : "#c7b6c2";
    } else delta.textContent = "";
    const showLast = !live && !index;
    if (state.showLast !== showLast || changedMode) {
        state.series.applyOptions({lastValueVisible: showLast});
        state.showLast = showLast;
    }
    if (live) {
        if (state.received !== sample.received) {
            state.received = sample.received;
            const elapsed = sample.at ? Date.now() - sample.at * 1000 : -1;
            state.latency.dataset.received = String(sample.received);
            state.latency.dataset.elapsed = elapsed >= 0 && elapsed < 30000 ? String(elapsed) : "";
            state.latency.textContent = elapsed >= 0 && elapsed < 30000
                ? `${data.source_label || "Trade"} to chart · ${Math.round(elapsed)} ms` : "";
        }
        if (state.priceLine) state.priceLine.applyOptions({price: sample.price});
        else state.priceLine = state.series.createPriceLine({price: sample.price, color: "#56d9b6",
            title: "Live", lineWidth: 1, lineStyle: state.api.LineStyle.Dotted, axisLabelVisible: true});
    } else {
        state.latency.textContent = "";
        delete state.latency.dataset.received;
        delete state.latency.dataset.elapsed;
        state.received = null;
        if (state.priceLine) state.series.removePriceLine(state.priceLine);
        state.priceLine = null;
    }
    state.drawing = false;
    saveViewport(state);
}

function acknowledgeChart(pending, component) {
    const ticker = pending.data.summary && pending.data.target?.id;
    if (ticker && ticker !== pending.acknowledged && pending.chart.streams.get("index")?.size) {
        pending.acknowledged = ticker;
        component.setStateValue?.("chart_ready", ticker);
    }
}

export async function renderTerminal(component) {
    const shell = component.parentElement.querySelector(".oracle-terminal-shell");
    const host = component.parentElement.querySelector(".oracle-terminal-chart");
    renderSummary(shell, component.data);
    renderPaper(shell, component);
    const status = component.parentElement.querySelector(".oracle-terminal-error");
    let pending = states.get(host);
    if (pending) {
        if (!pending.chart && pending.data.target?.id === component.data.target?.id && component.data.chart_type === "index") {
            const combined = new Map([...pending.data.bars, ...component.data.bars].map(row => [row.time, row]));
            pending.data = {...component.data, bars: [...combined.values()].sort((a, b) => a.time - b.time).slice(-960)};
        } else pending.data = component.data;
        if (pending.chart) {
            draw(pending.chart, pending.data);
            acknowledgeChart(pending, component);
        }
        return;
    }
    pending = {data: component.data};
    states.set(host, pending);
    try {
        const api = await loadLibrary();
        if (!host.isConnected) return;
        pending.chart = initialize(shell, host, component.parentElement.querySelector(".oracle-terminal-latency"), api);
        draw(pending.chart, pending.data);
        acknowledgeChart(pending, component);
        status.textContent = "";
        const observer = new MutationObserver(() => {
            if (!host.isConnected) {
                disposeChart(pending.chart);
                states.delete(host);
                observer.disconnect();
            }
        });
        observer.observe(document.body, {subtree: true, childList: true});
        const componentRoot = host.getRootNode?.();
        if (componentRoot && componentRoot !== document)
            observer.observe(componentRoot, {subtree: true, childList: true});
    } catch (error) {
        if (pending.chart) {
            disposeChart(pending.chart);
        }
        states.delete(host);
        status.textContent = "TradingView chart unavailable.";
        console.error("Oracle terminal", error);
    }
}
