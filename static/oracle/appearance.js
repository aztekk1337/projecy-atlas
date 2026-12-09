/* Appearance stays browser-local. The component never sends a Streamlit update. */
const PREF_KEY = "atlas.appearance.v1";
const SEEN_KEY = "atlas.matrix-seen.v1";
const INSTANCE = Symbol.for("atlas.appearance.runtime.v1");
const DURATION = 3000;
const FRAMES_PER_SECOND = 30;
const PHASES = [
    "INITIALIZING CRIMSON PROTOCOL…",
    "LOADING MARKET INTERFACE…",
    "INITIALIZING ORACLE ENGINE…",
    "CHECKING KALSHI CONNECTION…",
    "CHECKING CF BENCHMARKS…",
    "LOADING PREDICTION MEMORY…",
    "CHECKING DISCORD CONNECTION…",
    "STARTUP SEQUENCE COMPLETE.",
];
const GLYPHS = Array.from("01011001ABCDEFアカサタナハマヤラワイキシチニヒミリヰウクスツヌフムユルン");
const PALETTES = {
    crimson: ["#490719", "#9b1735", "#f4476b", "#fff0f4"],
    green: ["#07351e", "#14794a", "#43ea90", "#edfff6"],
};
const SEASONS = {
    winter: { glyphs: ["❄", "❅", "⋆"], shades: ["#819dbd", "#c0d9f4", "#f9fcff"] },
    spring: { glyphs: ["❀", "✿", "❋"], shades: ["#9c3d64", "#e57b9d", "#ffd0df"] },
    summer: { glyphs: ["·", "✧", "✦"], shades: ["#8e301b", "#f07b39", "#f8d59b"] },
    autumn: { glyphs: ["🍂", "🍁", "·"], shades: ["#8d4b2a", "#bc7244", "#eac082"] },
    halloween: { glyphs: ["✦", "▪", "†"], shades: ["#681521", "#9c341f", "#f29c59"] },
};

function seasonOf(month) {
    if (month === 10) return "halloween";
    if (month < 3 || month === 12) return "winter";
    if (month < 6) return "spring";
    if (month < 9) return "summer";
    return "autumn";
}

function readPrefs() {
    let stored = {};
    try {
        stored = JSON.parse(window.localStorage.getItem(PREF_KEY)) || {};
    } catch {
        // Embedded browsers can disable storage.
    }
    return {
        enabled: stored.enabled !== false,
        theme: ["crimson", "green", "seasonal"].includes(stored.theme) ? stored.theme : "crimson",
        sound: stored.sound === true,
        atmosphere: stored.atmosphere !== false,
    };
}

function wasSeen() {
    try {
        return window.sessionStorage.getItem(SEEN_KEY) === "1";
    } catch {
        return false;
    }
}

function createRuntime() {
    return {
        prefs: readPrefs(),
        seen: wasSeen(),
        active: null,
        motion: window.matchMedia("(prefers-reduced-motion: reduce)"),
        month: new Date().getMonth() + 1,
    };
}

function markSeen(runtime) {
    runtime.seen = true;
    try {
        window.sessionStorage.setItem(SEEN_KEY, "1");
    } catch {
        // The in-memory flag still prevents repeats during reruns.
    }
}

function palette(theme, season) {
    if (season === "halloween" && theme !== "green") return ["#290408", "#6d1022", "#e67545", "#ffe5d6"];
    if (theme === "seasonal") return [PALETTES.crimson[0], ...SEASONS[season].shades];
    return PALETTES[theme];
}

function setAtmosphere(runtime, root) {
    const desired = runtime.prefs.atmosphere && !runtime.active && !runtime.motion.matches
        ? seasonOf(runtime.month) : "";
    let layer = root.querySelector(".atlas-appearance-atmosphere");
    if (layer?.dataset.season === desired) return;
    layer?.remove();
    if (!desired) return;
    layer = document.createElement("div");
    layer.className = "atlas-appearance-atmosphere";
    layer.dataset.season = desired;
    layer.setAttribute("aria-hidden", "true");
    const season = SEASONS[desired];
    for (let i = 0; i < 12; i += 1) {
        const particle = document.createElement("span");
        particle.textContent = season.glyphs[i % season.glyphs.length];
        for (const [prop, value] of Object.entries({
            x: `${(i * 47 + 7) % 100}%`, size: `${9 + (i * 5) % 12}px`,
            duration: `${13 + (i * 7) % 14}s`, delay: `-${(i * 11) % 23}s`,
            drift: `${(i % 2 ? -1 : 1) * (18 + (i * 9) % 46)}px`, tone: season.shades[i % 3],
        })) particle.style.setProperty(`--${prop}`, value);
        layer.append(particle);
    }
    root.append(layer);
}

function audioFor(enabled) {
    const Audio = window.AudioContext || window.webkitAudioContext;
    if (!enabled || !Audio) return null;
    try {
        const context = new Audio();
        void context.resume().catch(() => {});
        return context;
    } catch {
        return null;
    }
}

function pulse(audio, frequency) {
    if (!audio || audio.state !== "running") return;
    const wave = audio.createOscillator();
    const level = audio.createGain();
    const now = audio.currentTime;
    wave.type = "sine";
    wave.frequency.setValueAtTime(frequency, now);
    level.gain.setValueAtTime(0.001, now);
    level.gain.exponentialRampToValueAtTime(0.075, now + .018);
    level.gain.exponentialRampToValueAtTime(0.001, now + .14);
    wave.connect(level);
    level.connect(audio.destination);
    wave.start(now);
    wave.stop(now + .15);
    wave.onended = () => { wave.disconnect(); level.disconnect(); };
}

function rainRenderer(canvas, colors, season) {
    const ctx = canvas.getContext("2d", { alpha: false });
    if (!ctx) return null;
    let width, height, font, columns;
    let lastWidth = 0;
    let lastHeight = 0;
    function resize() {
        width = canvas.clientWidth;
        height = canvas.clientHeight;
        if (width === lastWidth && height === lastHeight) return;
        lastWidth = width;
        lastHeight = height;
        const scale = Math.min(1.65, window.devicePixelRatio || 1);
        canvas.width = Math.max(1, Math.floor(width * scale));
        canvas.height = Math.max(1, Math.floor(height * scale));
        ctx.setTransform(scale, 0, 0, scale, 0, 0);
        font = Math.max(15, Math.ceil(width / 86));
        columns = Array.from({ length: Math.ceil(width / font) }, (_, i) => ({
            y: (Math.random() - .67) * height,
            speed: 2.5 + Math.random() * 6.5,
            offset: (i * 11) % GLYPHS.length,
        }));
        ctx.fillStyle = "#000";
        ctx.fillRect(0, 0, width, height);
    }
    return (elapsed, step) => {
        resize();
        ctx.fillStyle = "#00000038";
        ctx.fillRect(0, 0, width, height);
        ctx.font = `600 ${font}px ui-monospace, Menlo, monospace`;
        columns.forEach((column, index) => {
            column.y += column.speed;
            if (column.y > height + 12 * font) column.y = -Math.random() * 12 * font;
            const x = index * font + (step % 22 === 0 && index % 7 === 0 ? 3 : 0);
            for (let tail = 0; tail < 7; tail += 1) {
                const y = column.y - tail * font;
                if (y < 0 || y > height + font) continue;
                const offset = column.offset + step + tail * 13;
                const morph = (elapsed > 1550 && index % 12 < Math.min(12, (elapsed - 1550) / 98));
                if (morph && tail > 1) continue;
                ctx.fillStyle = morph ? season.shades[offset % 3] :
                    colors[tail === 0 ? (step % 9 === 0 ? 3 : 2) : tail < 3 ? 1 : 0];
                ctx.fillText(morph ? season.glyphs[offset % season.glyphs.length] :
                    GLYPHS[offset % GLYPHS.length], x, y);
            }
        });
    };
}

function showIntro(runtime, root, replay) {
    if (runtime.active) runtime.active.finish();
    if (typeof HTMLDialogElement === "undefined" || (runtime.motion.matches && !replay)) return;
    const template = root.querySelector("[data-atlas-intro]");
    const dialog = template.content.firstElementChild.cloneNode(true);
    const skip = dialog.querySelector(".atlas-boot-skip");
    const phase = dialog.querySelector("[data-atlas-phase]");
    const season = seasonOf(runtime.month);
    const motion = !runtime.motion.matches;
    const abort = new AbortController();
    const options = { signal: abort.signal };
    let frame = 0;
    let timer = 0;
    let exiting = false;
    let audio = null;
    function finish() {
        if (runtime.active?.dialog !== dialog) return;
        runtime.active = null;
        abort.abort();
        cancelAnimationFrame(frame);
        window.clearTimeout(timer);
        if (audio) void audio.close().catch(() => {});
        dialog.close();
        dialog.remove();
        setAtmosphere(runtime, root);
    }
    runtime.active = { dialog, finish, root };
    setAtmosphere(runtime, root);
    // Using a native modal keeps acceleration and keyboard focus independent of Streamlit's tree.
    document.body.append(dialog);
    dialog.showModal();
    const colors = palette(runtime.prefs.theme, season);
    dialog.style.setProperty("--boot-accent", colors[2]);
    skip.addEventListener("click", finish, options);
    dialog.addEventListener("cancel", event => { event.preventDefault(); finish(); }, options);
    window.addEventListener("pagehide", finish, options);
    runtime.motion.addEventListener("change", finish, options);
    if (!motion) {
        dialog.classList.add("atlas-boot-still");
        timer = window.setTimeout(finish, 1200);
        return;
    }
    const renderRain = rainRenderer(dialog.querySelector("canvas"), colors, SEASONS[season]);
    audio = audioFor(runtime.prefs.sound);
    const start = performance.now();
    let previousFrame = -Infinity;
    let previousPhase = -1;
    let step = 0;
    // A wall-clock deadline also clears the modal if this tab becomes inactive.
    timer = window.setTimeout(finish, DURATION);
    function animate(now) {
        const elapsed = now - start;
        if (elapsed >= DURATION) { finish(); return; }
        if (elapsed >= 75 && now - previousFrame >= 1000 / FRAMES_PER_SECOND) {
            previousFrame = now;
            const currentPhase = Math.min(PHASES.length - 1, Math.floor((elapsed - 75) / 230));
            if (currentPhase !== previousPhase) {
                phase.textContent = PHASES[currentPhase];
                dialog.classList.add("atlas-boot-awake");
                if ([0, 3, 7].includes(currentPhase)) pulse(audio, 110 + currentPhase * 18);
                previousPhase = currentPhase;
            }
            dialog.style.setProperty("--boot-progress", String(Math.min(1, elapsed / 1950)));
            renderRain?.(elapsed, step++);
            if (elapsed >= 1950) dialog.classList.add("atlas-boot-reveal");
        }
        if (elapsed >= DURATION - 215 && !exiting) {
            exiting = true;
            dialog.classList.add("atlas-boot-exit");
        }
        frame = requestAnimationFrame(animate);
    }
    frame = requestAnimationFrame(animate);
}

export default function ({ parentElement: root }) {
    const runtime = window[INSTANCE] ||= createRuntime();
    runtime.month = new Date().getMonth() + 1;
    const abort = new AbortController();
    const options = { signal: abort.signal };
    const note = root.querySelector("[data-atlas-note]");
    for (const input of root.querySelectorAll("[data-atlas-pref]")) {
        const key = input.dataset.atlasPref;
        if (input.type === "checkbox") input.checked = runtime.prefs[key];
        else input.value = runtime.prefs[key];
        input.addEventListener("change", () => {
            runtime.prefs[key] = input.type === "checkbox" ? input.checked : input.value;
            try {
                window.localStorage.setItem(PREF_KEY, JSON.stringify(runtime.prefs));
            } catch {
                // Preferences remain available until this page unloads.
            }
            if (key === "enabled" && !input.checked) runtime.active?.finish();
            setAtmosphere(runtime, root);
            if (key === "sound" && input.checked) note.textContent = "Replay to hear the startup sound. Browser autoplay rules apply.";
        }, options);
    }
    root.querySelector('[data-atlas-action="replay"]').addEventListener("click", () => {
        markSeen(runtime);
        showIntro(runtime, root, true);
    }, options);
    root.querySelector('[data-atlas-action="skip"]').addEventListener("click", () => {
        markSeen(runtime);
        runtime.active?.finish();
        note.textContent = "Introduction skipped for this browser session.";
    }, options);
    runtime.motion.addEventListener("change", () => setAtmosphere(runtime, root), options);
    setAtmosphere(runtime, root);
    if (!runtime.seen) {
        markSeen(runtime);
        if (runtime.prefs.enabled) showIntro(runtime, root, false);
    }
    return () => {
        abort.abort();
        queueMicrotask(() => {
            if (!root.isConnected && runtime.active?.root === root) runtime.active.finish();
        });
    };
}
