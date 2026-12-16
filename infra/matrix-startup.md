# Matrix startup

The Atlas production entry point mounts the Appearance component before the Oracle dashboard. The Canvas introduction uses a native modal, while Streamlit initializes the existing dashboard and services. The terminal messages are animation phases. Actual connectivity and freshness remain in **System Health**.

The startup runs for about three seconds once per browser tab session. The closing reveal unfolds mirrored feathered wings behind the Atlas name, with the selected Matrix theme controlling the accent. The wings are inline SVG and CSS, with no new asset request, extra frames in the rain loop, or longer modal timeout. The modal's **Skip introduction** button and Escape dismiss it immediately. The **Appearance** controls store the theme, startup toggle, optional sound and ambient effect on the current browser. Sound starts disabled. Browsers can block sound during automatic startup. Use **Replay startup animation** after enabling sound to play it on demand.

The device calendar chooses snow in winter, petals in spring, embers in summer, leaves in autumn and orange accents in October. Reduced-motion users skip automatic startup and can replay a static brand card. Ambient particles are also suppressed when reduced motion is selected.

For the browser acceptance test, start Atlas locally and run the following with Playwright and Chromium installed.

```sh
node infra/matrix_browser_test.cjs http://127.0.0.1:8501
```

Set `PLAYWRIGHT_MODULE` or `CHROMIUM_EXECUTABLE` to use an existing local installation. The test runs at a 390px mobile viewport and covers Canvas drawing, the responsive wing reveal, cleanup, reload, dashboard navigation, replay, skip, themes, stored preferences, reduced motion and seasonal selection.
