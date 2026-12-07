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
    for i in range(22):
        left=(i*47+9)%100
        duration=11+(i*7)%15
        delay=-((i*13)%29)
        size=12+(i*5)%14
        drift=(-1 if i%2 else 1)*(18+(i*11)%55)
        glyph=escape(glyphs[i%len(glyphs)])
        color=colors[i%len(colors)]
        particles.append(f'<span style="--x:{left}%;--duration:{duration}s;--delay:{delay}s;--size:{size}px;--drift:{drift}px;--tone:{color}">{glyph}</span>')
    return """<style>
    .atlas-season-layer{position:fixed;inset:0;z-index:40;pointer-events:none;overflow:hidden;user-select:none}
    .atlas-season-layer span{position:absolute;left:var(--x);top:-36px;color:var(--tone);font-size:var(--size);line-height:1;opacity:.43;text-shadow:0 0 8px currentColor;animation:atlas-season-fall var(--duration) linear var(--delay) infinite;will-change:transform}
    @keyframes atlas-season-fall{0%{transform:translate3d(0,-36px,0) rotate(0deg)}50%{transform:translate3d(var(--drift),53vh,0) rotate(120deg)}100%{transform:translate3d(0,calc(100vh + 70px),0) rotate(260deg)}}
    @media(max-width:600px){.atlas-season-layer span:nth-child(n+13){display:none}}
    @media(prefers-reduced-motion:reduce){.atlas-season-layer{display:none}}
    </style>"""+'<div class="atlas-season-layer" aria-hidden="true">'+''.join(particles)+'</div>'

def seasonal_controls():
    enabled=st.toggle("Seasonal effects",value=True,key="atlas_season_enabled")
    if not enabled:
        return
    month=resolve_month(local_month(key="atlas_browser_month",default=None))
    st.caption("Seasonal theme: "+THEMES[month][0]+" · follows your device month when available.")
    st.markdown(overlay(month),unsafe_allow_html=True)
