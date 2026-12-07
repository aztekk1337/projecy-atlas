"""Decorative seasonal overlay; no market or account dependencies."""
from datetime import datetime, timezone
from pathlib import Path
from html import escape
import streamlit as st
from streamlit.components.v1 import declare_component

local_month=declare_component("atlas_local_month",path=str(Path(__file__).resolve().parent/"season_clock"))

THEMES={
    1:("Midnight frost",("❄","✦","❅"),("#dcecff","#9bc9f0")),
    2:("Crimson Valentine",("♥","♡","✦"),("#ff5577","#c13b58")),
    3:("Emerald eclipse",("☘","✧","❋"),("#83c5a3","#4b9873")),
    4:("Twilight showers",("·","╷","❋"),("#8cb8dc","#b3a4dc")),
    5:("Blood rose bloom",("❀","✿","❋"),("#f18098","#bd3859")),
    6:("Summer fireflies",("✦","·","✧"),("#ffc46c","#d69b54")),
    7:("Midnight sparks",("✷","✧","✦"),("#ff655d","#dbe6ff","#88a6ff")),
    8:("Meteor season",("✦","⋆","·"),("#dbb3fb","#ee787f")),
    9:("Autumn whispers",("🍂","🍁","✧"),("#da9259","#bf6758")),
    10:("Vampire Halloween",("🦇","🎃","✧"),("#ff8a44","#e45566")),
    11:("Falling autumn leaves",("🍁","🍂"),("#cd7a43","#e6ac61")),
    12:("Crimson snowfall",("❄","❅","❆"),("#eef5ff","#b8d9ff","#f3beca")),
}

def resolve_month(value,fallback=None):
    if type(value) is int and 1<=value<=12:
        return value
    return fallback if type(fallback) is int and 1<=fallback<=12 else datetime.now(timezone.utc).month

def overlay(month):
    name,glyphs,colors=THEMES[resolve_month(month)]
    particles=[]
    winter = resolve_month(month) in (1, 12)
    for i in range(22):
        left=(i*47+9)%100
        duration=11+(i*7)%15
        delay=-((i*13)%29)
        size=(22+(i*5)%16) if winter else (12+(i*5)%14)
        drift=(-1 if i%2 else 1)*(18+(i*11)%55)
        glyph=escape(glyphs[i%len(glyphs)])
        color=colors[i%len(colors)]
        particles.append(f'<span style="--x:{left}%;--duration:{duration}s;--delay:{delay}s;--size:{size}px;--drift:{drift}px;--tone:{color}">{glyph}</span>')
    return """<style>
    .atlas-season-layer{position:fixed;inset:0;z-index:40;pointer-events:none;overflow:hidden;user-select:none}
    .atlas-season-layer span{position:absolute;left:var(--x);top:-36px;color:var(--tone);font-size:var(--size);line-height:1;opacity:.78;text-shadow:0 0 8px currentColor;animation:atlas-season-fall var(--duration) linear var(--delay) infinite;will-change:transform}
    @keyframes atlas-season-fall{0%{transform:translate3d(0,-36px,0) rotate(0deg)}50%{transform:translate3d(var(--drift),53vh,0) rotate(120deg)}100%{transform:translate3d(0,calc(100vh + 70px),0) rotate(260deg)}}
    @media(max-width:600px){.atlas-season-layer span:nth-child(n+17){display:none}}
    [data-testid="stElementContainer"]:has(iframe[title*="atlas_local_month"]){height:0!important;min-height:0!important;margin-top:-.65rem!important;overflow:hidden}
    @media(prefers-reduced-motion:reduce){.atlas-season-layer{display:none}}
    </style>"""+'<div class="atlas-season-layer" aria-hidden="true">'+''.join(particles)+'</div>'

# Seasonal accents preserve the permanent crimson-black identity.
BRANDING={
    1:("FROSTBOUND EDITION","❄","#c8e4ff","#536e96","#26384d"),
    2:("CRIMSON VALENTINE","♥","#ff86a0","#a62650","#490b28"),
    3:("EMERALD ECLIPSE","☘","#9ce6ba","#387e5b","#143b2b"),
    4:("TWILIGHT RAIN","☂","#a7caee","#486785","#27364a"),
    5:("BLOOD ROSE EDITION","✿","#ff9eaf","#a63959","#480d26"),
    6:("FIREFLY SOLSTICE","✦","#ffcf8b","#95622d","#4c2811"),
    7:("MIDNIGHT FIREWORKS","✷","#ffb9ad","#ad3d4c","#490f22"),
    8:("METEOR ECLIPSE","☄","#d9b7ff","#78519e","#302047"),
    9:("AUTUMN EQUINOX","🍂","#edb084","#9b5234","#4b2216"),
    10:("VAMPIRE HALLOWEEN","🎃","#ffad63","#b85729","#4c1b0e"),
    11:("HARVEST MOON EDITION","🍁","#ffc18a","#9c5635","#4d2317"),
    12:("CRIMSON WINTER EDITION","❄","#e3f2ff","#6b94b9","#24354d"),
}

def branding(month):
    title,glyph,accent,edge,shadow=BRANDING[resolve_month(month)]
    # All tokens are fixed internal constants, not browser-provided CSS.
    css=f"""<style>
    .atlas-hero {{border-color:{edge};background:linear-gradient(125deg,#210b14 0%,#0e080d 60%,{shadow} 100%);}}
    .atlas-hero::after {{border-color:{edge}66;}}
    .atlas-kicker,.atlas-sigil {{color:{accent};}}
    .atlas-name {{text-shadow:0 0 24px {edge}88;}}
    .atlas-orbit {{border-color:{accent}77;box-shadow:0 0 0 22px {edge}20,0 0 0 42px {edge}12;}}
    .atlas-orbit::after {{background:radial-gradient(circle at 35% 35%,{accent},#b81f34 38%,#460710 76%);box-shadow:0 0 36px {accent}55;}}
    .atlas-bat {{fill:{accent};}}
    .atlas-pilot {{border-color:{edge};}}
    .aztekk-watermark {{border-color:{edge};color:{accent};box-shadow:0 0 18px {edge}66;text-shadow:0 0 12px {edge};}}
    .aztekk-watermark svg {{fill:{accent};}}
    .atlas-sigil::after {{content:"{glyph} {title}";font-size:.75rem;letter-spacing:.12em;}}
    .atlas-sigil {{font-size:0;flex-wrap:wrap;}}
    .atlas-sigil svg {{flex-shrink:0;}}
    .aztekk-watermark::after {{content:"{glyph}";font-size:clamp(10px,2.5vw,15px);letter-spacing:0;}}
    </style>"""
    return css

def seasonal_controls():
    enabled=st.toggle("Seasonal effects",value=True,key="atlas_season_enabled")
    if not enabled:
        return
    month=resolve_month(local_month(key="atlas_browser_month",default=None))
    st.caption("Seasonal theme: "+THEMES[month][0]+" · follows your device month when available.")
    st.markdown(branding(month)+overlay(month),unsafe_allow_html=True)
