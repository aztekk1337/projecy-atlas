/* Run against a local Atlas instance. Requires Playwright and Chromium. */
const assert = require("node:assert/strict");
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || "playwright");

async function run() {
    const browser = await chromium.launch({
        executablePath: process.env.CHROMIUM_EXECUTABLE,
        args: ["--no-sandbox"],
    });
    const url = process.argv[2] || "http://127.0.0.1:8501";
    const device = { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true };
    try {
        const context = await browser.newContext(device);
        const page = await context.newPage();
        await page.goto(url);
        const intro = page.getByRole("dialog", { name: "Project Atlas startup" });
        await intro.waitFor({ timeout: 20000 });
        assert.equal(await page.locator(".atlas-boot").count(), 1);
        assert.deepEqual(await intro.evaluate(el => {
            const box = el.getBoundingClientRect();
            return { full: Math.abs(box.width - innerWidth) <= 2,
                black: getComputedStyle(el).backgroundColor === "rgb(0, 0, 0)" };
        }), { full: true, black: true });
        await page.waitForFunction(() => document.querySelector(".atlas-boot-rain")?.width > 300);
        const canvas = page.locator(".atlas-boot-rain");
        assert(await canvas.evaluate(el => el.getContext("2d").getImageData(0, 0, el.width, el.height)
            .data.some((n, i) => i % 4 !== 3 && n > 0)));
        await page.locator(".atlas-boot-reveal").waitFor({ timeout: 4000 });
        assert(await intro.getByText("PROJECT ATLAS", { exact: true }).isVisible());
        assert.equal(await intro.locator(".atlas-wing").count(), 2);
        assert.equal(await intro.locator(".atlas-boot-wings").getAttribute("aria-hidden"), "true");
        assert.equal(await intro.locator(".atlas-wing-left").evaluate(el => getComputedStyle(el).animationName), "atlas-feather-flow");
        const fit = await intro.locator(".atlas-boot-wings svg").evaluate(el => {
            const box = el.getBoundingClientRect();
            return box.left >= 0 && box.right <= innerWidth && box.width > innerWidth * .85;
        });
        assert(fit, "wings should fit a phone viewport");

        await intro.waitFor({ state: "detached", timeout: 3500 });
        await page.getByRole("heading", { name: "ORACLE SCANNER", exact: true }).waitFor();
        await page.reload();
        await page.getByRole("heading", { name: "ORACLE SCANNER", exact: true }).waitFor();
        assert.equal(await intro.count(), 0);
        await page.getByRole("combobox", { name: "Oracle view" }).click();
        await page.getByRole("option", { name: "Settings", exact: true }).click();
        await page.getByRole("heading", { name: "Oracle settings" }).waitFor();
        assert.equal(await intro.count(), 0);
        await page.getByText("Appearance", { exact: true }).click();
        assert.equal(await page.getByLabel("Startup sound effects").isChecked(), false);
        await page.getByLabel("Matrix theme").selectOption("green");
        await page.getByRole("button", { name: "Replay startup animation" }).click();
        await intro.waitFor();
        assert.equal(await intro.evaluate(el => el.style.getPropertyValue("--boot-accent")), "#43ea90");
        await page.keyboard.press("Escape");
        await intro.waitFor({ state: "detached" });
        await page.getByLabel("Matrix startup").uncheck();
        const next = await context.newPage();
        await next.goto(url);
        await next.getByRole("heading", { name: "ORACLE SCANNER", exact: true }).waitFor();
        assert.equal(await next.getByRole("dialog").count(), 0);
        await next.getByText("Appearance", { exact: true }).click();
        assert.equal(await next.getByLabel("Matrix theme").inputValue(), "green");

        const reduced = await browser.newContext({ ...device, reducedMotion: "reduce" });
        const quiet = await reduced.newPage();
        await quiet.goto(url);
        await quiet.getByRole("heading", { name: "ORACLE SCANNER", exact: true }).waitFor();
        assert.equal(await quiet.getByRole("dialog").count(), 0);
        assert.equal(await quiet.locator(".atlas-appearance-atmosphere").count(), 0);
        await quiet.getByText("Appearance", { exact: true }).click();
        await quiet.getByRole("button", { name: "Replay startup animation" }).click();
        await quiet.locator(".atlas-boot-still").waitFor();
        assert.equal(await quiet.locator(".atlas-boot-rain").isVisible(), false);
        assert.equal(await quiet.locator(".atlas-wing-left").evaluate(el => getComputedStyle(el).animationName), "none");
        await quiet.getByRole("button", { name: /^Skip introduction/ }).last().click();
        await quiet.getByRole("dialog").waitFor({ state: "detached" });
        for (const [month, season] of [[1, "winter"], [4, "spring"], [7, "summer"], [10, "halloween"], [11, "autumn"]]) {
            const seasonal = await browser.newContext(device);
            await seasonal.addInitScript(m => {
                Date.prototype.getMonth = () => m - 1;
                localStorage.setItem("atlas.appearance.v1", JSON.stringify({ enabled: false }));
            }, month);
            const themed = await seasonal.newPage();
            await themed.goto(url);
            await themed.locator(`.atlas-appearance-atmosphere[data-season="${season}"]`).waitFor({ timeout: 20000 });
            await seasonal.close();
        }
        console.log("390px Chrome passed: black Canvas intro, visible rain and reveal, cleanup, reload, themes, replay, skip, preferences and reduced motion.");
    } finally {
        await browser.close();
    }
}

run().catch(error => { console.error(error); process.exitCode = 1; });
