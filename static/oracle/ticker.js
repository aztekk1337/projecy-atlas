/* Coinbase Exchange ticker. Closed candles stay in the Oracle REST pipeline. */
(function () {
    "use strict";

    function connectTicker(product, label, series) {
        const url = "wss://ws-feed.exchange.coinbase.com";
        const usd = new Intl.NumberFormat("en-US", {
            style: "currency", currency: "USD", maximumFractionDigits: 6,
        });
        let socket, retry, priceLine;
        let delay = 1000;
        let lastMessage = 0;
        let lastTrade = 0;
        let stopped = false;

        function clearQuote(message) {
            if (priceLine) {
                series.removePriceLine(priceLine);
                priceLine = undefined;
            }
            label.textContent = message;
        }

        function reconnect() {
            if (stopped || retry !== undefined) return;
            clearQuote("Coinbase live price · reconnecting");
            retry = window.setTimeout(() => {
                retry = undefined;
                open();
            }, delay);
            delay = Math.min(delay * 2, 30000);
        }

        function open() {
            lastMessage = Date.now();
            lastTrade = 0;
            let connection;
            try {
                connection = new WebSocket(url);
            } catch {
                reconnect();
                return;
            }
            socket = connection;
            connection.addEventListener("open", () => {
                connection.send(JSON.stringify({
                    type: "subscribe", product_ids: [product], channels: ["ticker", "heartbeat"],
                }));
            });
            connection.addEventListener("message", event => {
                let data;
                try {
                    data = JSON.parse(event.data);
                } catch {
                    return;
                }
                if (data?.type === "error") {
                    connection.close();
                    return;
                }
                if (data?.product_id !== product) return;
                if (data.type !== "ticker" && data.type !== "heartbeat") return;
                lastMessage = Date.now();
                delay = 1000;
                if (data.type !== "ticker") return;
                const price = Number(data.price);
                const tradedAt = Date.parse(data.time);
                const age = Date.now() - tradedAt;
                if (!Number.isFinite(price) || price <= 0 || !Number.isFinite(tradedAt)
                    || age < -5000 || age > 30000 || tradedAt < lastTrade) return;
                lastTrade = tradedAt;
                label.textContent = `Coinbase live price · ${usd.format(price)}`;
                if (priceLine) {
                    priceLine.applyOptions({price});
                } else {
                    priceLine = series.createPriceLine({
                        price, color: "#e8b486", lineWidth: 1, title: "Live",
                    });
                }
            });
            connection.addEventListener("error", () => connection.close());
            connection.addEventListener("close", reconnect);
        }

        const watchdog = window.setInterval(() => {
            if (socket && socket.readyState < WebSocket.CLOSING && Date.now() - lastMessage > 15000) {
                socket.close();
            }
            if (priceLine && Date.now() - lastTrade > 30000) {
                clearQuote("Coinbase live price · waiting for a recent trade");
            }
        }, 1000);

        window.addEventListener("pagehide", () => {
            stopped = true;
            window.clearInterval(watchdog);
            window.clearTimeout(retry);
            socket?.close();
        }, {once: true});

        label.textContent = "Coinbase live price · connecting";
        open();
    }

    window.attachOracleTicker = connectTicker;
}());
