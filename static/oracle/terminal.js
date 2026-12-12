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

function initialize(host, latency, api) {
    const chart = api.createChart(host, {
        autoSize: true,
        layout: { background: {color: "#100912"}, textColor: "#efdeea", attributionLogo: true },
        grid: { vertLines: {color: "#2c1828"}, horzLines: {color: "#2c1828"} },
        timeScale: { timeVisible: true, secondsVisible: false },
    });
    const series = chart.addSeries(api.CandlestickSeries, {
        upColor: "#57cbb3", downColor: "#e75f86", wickUpColor: "#57cbb3",
        wickDownColor: "#e75f86", borderVisible: false,
    });
    return {chart, series, latency, markerLayer: api.createSeriesMarkers(series, []), bars: new Map()};
}

function draw(state, data) {
    const bars = data.bars;
    if (state.secondsVisible !== Boolean(data.seconds_visible)) {
        state.secondsVisible = Boolean(data.seconds_visible);
        state.chart.timeScale().applyOptions({secondsVisible: state.secondsVisible});
    }
    if (state.asset !== data.asset || state.range !== data.range) {
        state.series.setData(bars);
        state.bars = new Map(bars.map(bar => [bar.time, bar]));
        state.asset = data.asset;
        state.range = data.range;
        state.last = bars.at(-1)?.time;
        if (bars.length > 180) {
            state.chart.timeScale().setVisibleLogicalRange({from: bars.length - 180, to: bars.length + 3});
        } else {
            state.chart.timeScale().fitContent();
        }
    } else {
        for (const bar of bars) {
            const previous = state.bars.get(bar.time);
            if (previous && previous.open === bar.open && previous.high === bar.high
                && previous.low === bar.low && previous.close === bar.close) continue;
            if (!previous && state.last !== undefined && bar.time < state.last) {
                // A missing historical minute was recovered. Replace data without recreating the chart.
                const visible = state.chart.timeScale().getVisibleRange();
                state.series.setData(bars);
                state.bars = new Map(bars.map(item => [item.time, item]));
                state.last = bars.at(-1)?.time;
                if (visible) state.chart.timeScale().setVisibleRange(visible);
                break;
            }
            state.series.update(bar, state.last !== undefined && bar.time < state.last);
            state.bars.set(bar.time, bar);
            state.last = Math.max(state.last ?? bar.time, bar.time);
        }
        if (state.bars.size > data.range + 120) {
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
            price: target.price, color: "#ff748f", title: target.title, lineWidth: 2,
        }) : null;
        state.targetKey = targetKey;
    }
    const markers = JSON.stringify(data.markers);
    if (markers !== state.markers) {
        state.markerLayer.setMarkers(data.markers);
        state.markers = markers;
    }
    if (data.price !== null && data.status === "Live") {
        if (state.received !== data.received) {
            state.received = data.received;
            const elapsed = data.trade_time ? Date.now() - data.trade_time * 1000 : -1;
            state.latency.dataset.received = String(data.received);
            state.latency.dataset.elapsed = elapsed >= 0 && elapsed < 30000 ? String(elapsed) : "";
            state.latency.textContent = elapsed >= 0 && elapsed < 30000
                ? `${data.source_label || "Trade"} to chart · ${Math.round(elapsed)} ms` : "";
        }
        if (state.priceLine) state.priceLine.applyOptions({price: data.price});
        else state.priceLine = state.series.createPriceLine({price: data.price, color: "#e8b486", title: "Live"});
    } else if (state.priceLine) {
        state.latency.textContent = "";
        delete state.latency.dataset.received;
        delete state.latency.dataset.elapsed;
        state.received = null;
        state.series.removePriceLine(state.priceLine);
        state.priceLine = null;
    }
}

export async function renderTerminal(component) {
    const host = component.parentElement.querySelector(".oracle-terminal-chart");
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
        pending.chart = initialize(host, component.parentElement.querySelector(".oracle-terminal-latency"), api);
        draw(pending.chart, pending.data);
        status.textContent = "";
        // Dispose only on unmount, never when the data argument changes.
        const observer = new MutationObserver(() => {
            if (!host.isConnected) {
                pending.chart.chart.remove();
                observer.disconnect();
            }
        });
        observer.observe(document.body, {subtree: true, childList: true});
    } catch {
        states.delete(host);
        status.textContent = "TradingView chart unavailable.";
    }
}
