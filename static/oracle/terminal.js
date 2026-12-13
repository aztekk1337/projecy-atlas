/* Persist TradingView's chart and viewport across Streamlit fragment updates. */
const states = new WeakMap();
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
function indexBars(bars, mode) {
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
        const time = Math.floor(bar.time / 10) * 10;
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
            minBarSpacing: .7, fixLeftEdge: false },
        crosshair: { mode: api.CrosshairMode.Normal, vertLine: {color: "#b89baa", labelBackgroundColor: "#633044"},
            horzLine: {color: "#b89baa", labelBackgroundColor: "#633044"} },
        handleScale: { pinch: true, axisPressedMouseMove: true, mouseWheel: true },
        handleScroll: { vertTouchDrag: false, horzTouchDrag: true, pressedMouseMove: true, mouseWheel: true },
    });
    const state = {chart, shell, host, api, latency, bars: new Map(), window: "all", mode: null, choice: "area"};
    const ranges = shell.querySelector(".oracle-terminal-ranges");
    const modes = shell.querySelector(".oracle-terminal-modes");
    ranges.addEventListener("click", event => {
        const button = event.target.closest("button[data-range]");
        if (!button || !state.data) return;
        state.window = button.dataset.range;
        for (const item of ranges.querySelectorAll("button"))
            item.setAttribute("aria-pressed", String(item === button));
        fitWindow(state);
    });
    modes.addEventListener("click", event => {
        const button = event.target.closest("button[data-mode]");
        if (!button || !state.data || state.data.chart_type !== "index") return;
        state.choice = button.dataset.mode;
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
    expand.addEventListener("click", () => setExpanded(!shell.classList.contains("is-expanded")));
    state.keyListener = event => { if (event.key === "Escape") setExpanded(false); };
    document.addEventListener("keydown", state.keyListener);
    return state;
}

function makeSeries(state, mode, precision) {
    if (state.series) {
        state.markerLayer?.detach?.();
        state.chart.removeSeries(state.series);
    }
    const common = { lastValueVisible: false, priceLineVisible: false,
        priceFormat: {type: "price", precision, minMove: 10 ** -precision},
        autoscaleInfoProvider: original => {
            const info = original();
            const target = state.data?.target?.price;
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

function displayPrice(value, precision) {
    return new Intl.NumberFormat("en-US", {
        style: "currency", currency: "USD", minimumFractionDigits: precision, maximumFractionDigits: precision,
    }).format(value);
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

function draw(state, data) {
    state.data = data;
    const index = data.chart_type === "index";
    const mode = index ? state.choice : "candles";
    const precision = Math.max(0, Math.min(8, Number.isInteger(data.precision) ? data.precision : 2));
    state.shell.querySelector(".oracle-terminal-ranges").hidden = !index;
    state.shell.querySelector(".oracle-terminal-modes").hidden = !index;
    const changedMode = state.mode !== mode || state.precision !== precision;
    if (changedMode) makeSeries(state, mode, precision);
    const bars = index ? indexBars(data.bars, mode) : data.bars;
    const seconds = Boolean(data.seconds_visible);
    if (state.secondsVisible !== seconds) {
        state.secondsVisible = seconds;
        state.chart.timeScale().applyOptions({secondsVisible: seconds});
    }
    const changedAsset = state.asset !== data.asset || state.range !== data.range ||
        state.contract !== data.target?.id;
    if (changedMode || changedAsset) {
        state.series.setData(bars);
        state.bars = new Map(bars.map(bar => [bar.time, bar]));
        state.asset = data.asset;
        state.range = data.range;
        state.contract = data.target?.id;
        state.last = bars.at(-1)?.time;
        if (!index && bars.length > 180) {
            state.chart.timeScale().setVisibleLogicalRange({from: bars.length - 180, to: bars.length + 3});
        } else fitWindow(state);
    } else {
        // Backfill and rolling eviction replace data only when necessary; preserve viewport.
        let replace = false;
        for (const bar of bars) {
            const previous = state.bars.get(bar.time);
            if (previous && previous.open === bar.open && previous.high === bar.high
                && previous.low === bar.low && previous.close === bar.close && previous.value === bar.value) continue;
            if (!previous && state.last !== undefined && bar.time < state.last) { replace = true; break; }
            state.series.update(bar, state.last !== undefined && bar.time < state.last);
            state.bars.set(bar.time, bar);
            state.last = Math.max(state.last ?? bar.time, bar.time);
        }
        if (replace || state.bars.size > Math.max(data.range, bars.length) + 120 ||
            (index && state.bars.size > bars.length + 12)) {
            const visible = state.chart.timeScale().getVisibleRange();
            state.series.setData(bars);
            state.bars = new Map(bars.map(bar => [bar.time, bar]));
            state.last = bars.at(-1)?.time;
            if (visible) state.chart.timeScale().setVisibleRange(visible);
        }
    }
    const target = data.target;
    const targetKey = target ? target.id + ":" + target.price : null;
    if (targetKey !== state.targetKey) {
        if (state.targetLine) state.series.removePriceLine(state.targetLine);
        state.targetLine = target ? state.series.createPriceLine({
            price: target.price, color: "#ff6686", title: "Target", lineWidth: 2,
            lineStyle: state.api.LineStyle.Dashed, axisLabelVisible: true,
        }) : null;
        state.targetKey = targetKey;
    }

    const markerData = (data.markers || []).map(marker => index && mode === "candles"
        ? {...marker, time: Math.floor(marker.time / 10) * 10} : marker)
        .filter(marker => state.bars.has(marker.time));
    const markers = JSON.stringify(markerData);
    if (markers !== state.markers) {
        state.markerLayer.setMarkers(markerData);
        state.markers = markers;
    }
    const price = state.shell.querySelector(".oracle-terminal-price");
    const delta = state.shell.querySelector(".oracle-terminal-delta");
    const status = state.shell.querySelector(".oracle-terminal-status");
    const label = state.shell.querySelector(".oracle-terminal-label");
    const live = Number.isFinite(data.price) && data.status === "Live";
    const last = bars.at(-1);
    const displayed = Number.isFinite(data.price) ? data.price : last?.value ?? last?.close;
    label.textContent = index ? `${data.asset} / INDEX` : `${data.asset} / MARKET`;
    price.textContent = Number.isFinite(displayed) ? displayPrice(displayed, precision) : "—";
    status.textContent = live ? "● LIVE" : data.status || "Waiting";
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
        if (state.received !== data.received) {
            state.received = data.received;
            const elapsed = data.trade_time ? Date.now() - data.trade_time * 1000 : -1;
            state.latency.dataset.received = String(data.received);
            state.latency.dataset.elapsed = elapsed >= 0 && elapsed < 30000 ? String(elapsed) : "";
            state.latency.textContent = elapsed >= 0 && elapsed < 30000
                ? `${data.source_label || "Trade"} to chart · ${Math.round(elapsed)} ms` : "";
        }
        if (state.priceLine) state.priceLine.applyOptions({price: data.price});
        else state.priceLine = state.series.createPriceLine({price: data.price, color: "#56d9b6",
            title: "Live", lineWidth: 1, lineStyle: state.api.LineStyle.Dotted, axisLabelVisible: true});
    } else {
        state.latency.textContent = "";
        delete state.latency.dataset.received;
        delete state.latency.dataset.elapsed;
        state.received = null;
        if (state.priceLine) state.series.removePriceLine(state.priceLine);
        state.priceLine = null;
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
        pending.data = component.data;
        if (pending.chart) draw(pending.chart, pending.data);
        return;
    }
    pending = {data: component.data};
    states.set(host, pending);
    try {
        const api = await loadLibrary();
        if (!host.isConnected) return;
        pending.chart = initialize(shell, host, component.parentElement.querySelector(".oracle-terminal-latency"), api);
        draw(pending.chart, pending.data);
        status.textContent = "";
        const observer = new MutationObserver(() => {
            if (!host.isConnected) {
                document.removeEventListener("keydown", pending.chart.keyListener);
                pending.chart.chart.remove();
                observer.disconnect();
            }
        });
        observer.observe(document.body, {subtree: true, childList: true});
    } catch (error) {
        if (pending.chart) {
            document.removeEventListener("keydown", pending.chart.keyListener);
            pending.chart.chart.remove();
        }
        states.delete(host);
        status.textContent = "TradingView chart unavailable.";
        console.error("Oracle terminal", error);
    }
}
