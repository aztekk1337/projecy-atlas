/* Measure clock-aligned trade-to-chart timings from one Atlas browser session. */
const { chromium } = require(process.env.ATLAS_PLAYWRIGHT_MODULE || "playwright");
const assert = require("node:assert/strict");

async function main() {
    const url = new URL(process.argv[2]);
    assert(["https:", "http:"].includes(url.protocol) && !url.username && !url.password);
    const seconds = Number(process.argv[3] || 30);
    assert(Number.isInteger(seconds) && seconds >= 5 && seconds <= 900);
    const browser = await chromium.launch({
        executablePath: process.env.ATLAS_CHROMIUM,
    });
    try {
        const page = await browser.newPage({viewport: {width: 390, height: 844}, isMobile: true, hasTouch: true});
        await page.goto(url.href);
        await page.getByText("ORACLE", {exact: true}).first().click({timeout: 30000});
        const status = page.locator(".oracle-terminal-latency");
        await status.waitFor({state: "attached", timeout: 60000});
        const samples = new Map();
        const deadline = Date.now() + seconds * 1000;
        while (Date.now() < deadline) {
            const observation = await status.evaluate(el => ({...el.dataset}));
            if (observation.received && observation.elapsed) {
                samples.set(observation.received, Number(observation.elapsed));
            }
            await new Promise(resolve => setTimeout(resolve, 200));
        }
        const values = [...samples.values()].sort((a, b) => a - b);
        assert(values.length, "No live trade measurements received");
        const mid = Math.floor(values.length / 2);
        const median = values.length % 2 ? values[mid] : (values[mid - 1] + values[mid]) / 2;
        console.log(JSON.stringify({samples: values.length, seconds, median_ms: median,
            p95_ms: values[Math.ceil(values.length * .95) - 1], max_ms: values.at(-1)}));
    } finally {
        await browser.close();
    }
}
main().catch(error => {
    console.error(error.message);
    process.exitCode = 1;
});
