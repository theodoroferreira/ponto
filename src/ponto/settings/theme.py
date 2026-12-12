"""Liquid Glass tokens (from App.dc.html) and GTK4 CSS generation."""

from __future__ import annotations

TOKENS: dict[str, dict[str, str]] = {
    "dark": {
        "window": "linear-gradient(180deg, rgba(255,255,255,0.07) 0%, rgba(255,255,255,0.0) 30%), rgba(20,22,29,0.96)",
        "window_solid": "rgba(20,22,29,0.96)",
        "sidebar": "rgba(255,255,255,0.035)",
        "border": "rgba(255,255,255,0.14)",
        "group": "rgba(255,255,255,0.05)",
        "groupBorder": "rgba(255,255,255,0.08)",
        "sub": "rgba(0,0,0,0.14)",
        "field": "rgba(255,255,255,0.07)",
        "fieldHover": "rgba(255,255,255,0.12)",
        "fieldBorder": "rgba(255,255,255,0.11)",
        "text": "rgba(255,255,255,0.95)",
        "text2": "rgba(232,236,244,0.72)",
        "text3": "rgba(232,236,244,0.56)",
        "hair": "rgba(255,255,255,0.08)",
        "accent": "#8AB8FF",
        "accentBorder": "rgba(138,184,255,0.35)",
        "accentFill": "#3E82F7",
        "sel": "rgba(138,184,255,0.16)",
        "trackOff": "rgba(255,255,255,0.18)",
        "segOn": "rgba(255,255,255,0.16)",
        "segOnShadow": "none",
        "green": "#3DD68C",
        "greenHalo": "rgba(61,214,140,0.22)",
        "amber": "#FFB224",
        "amberHalo": "rgba(255,178,36,0.22)",
        "red": "#FF6259",
        "redHalo": "rgba(255,98,89,0.22)",
        "gray": "#A1A8B3",
        "grayHalo": "rgba(161,168,179,0.22)",
        "codeBg": "rgba(0,0,0,0.25)",
        "glassDock": "linear-gradient(180deg, rgba(255,255,255,0.11) 0%, rgba(255,255,255,0.03) 60%), rgba(20,22,28,0.82)",
        "glassCard": "rgba(15,17,23,0.90)",
        "btn": "rgba(255,255,255,0.08)",
        "btnBorder": "rgba(255,255,255,0.10)",
        "popoverBg": "#1B1E27",
    },
    "light": {
        "window": "linear-gradient(180deg, rgba(255,255,255,0.72) 0%, rgba(255,255,255,0.25) 30%), rgba(244,246,250,0.97)",
        "window_solid": "rgba(244,246,250,0.97)",
        "sidebar": "rgba(255,255,255,0.42)",
        "border": "rgba(14,17,22,0.14)",
        "group": "rgba(255,255,255,0.78)",
        "groupBorder": "rgba(14,17,22,0.08)",
        "sub": "rgba(14,17,22,0.03)",
        "field": "rgba(14,17,22,0.05)",
        "fieldHover": "rgba(14,17,22,0.09)",
        "fieldBorder": "rgba(14,17,22,0.11)",
        "text": "#0E1116",
        "text2": "rgba(14,17,22,0.68)",
        "text3": "rgba(14,17,22,0.55)",
        "hair": "rgba(14,17,22,0.08)",
        "accent": "#1F5FD1",
        "accentBorder": "rgba(31,95,209,0.35)",
        "accentFill": "#1F6FEB",
        "sel": "rgba(31,95,209,0.12)",
        "trackOff": "rgba(14,17,22,0.18)",
        "segOn": "#FFFFFF",
        "segOnShadow": "0 1px 3px rgba(16,30,60,0.16)",
        "green": "#0E8F63",
        "greenHalo": "rgba(14,143,99,0.20)",
        "amber": "#B86E00",
        "amberHalo": "rgba(184,110,0,0.20)",
        "red": "#D92D20",
        "redHalo": "rgba(217,45,32,0.20)",
        "gray": "#6B7280",
        "grayHalo": "rgba(107,114,128,0.20)",
        "codeBg": "rgba(255,255,255,0.65)",
        "glassDock": "linear-gradient(180deg, rgba(255,255,255,0.88) 0%, rgba(255,255,255,0.68) 60%), rgba(244,246,250,0.88)",
        "glassCard": "rgba(248,249,252,0.92)",
        "btn": "rgba(14,17,22,0.05)",
        "btnBorder": "rgba(14,17,22,0.08)",
        "popoverBg": "#F5F7FB",
    },
}

WALL_SMALL = (
    "radial-gradient(ellipse at 20% 100%, rgba(255,214,170,0.95) 0%, rgba(255,214,170,0.0) 65%), "
    "radial-gradient(ellipse at 80% 40%, rgba(255,255,255,0.8) 0%, rgba(255,255,255,0.0) 60%), "
    "linear-gradient(180deg, #3A78C2 0%, #6FA3DA 60%, #C9D9EA 100%)"
)


THEME_OPTIONS: tuple[str, ...] = ("auto", "light", "dark")


def normalize_theme_setting(value: str) -> str:
    return value if value in THEME_OPTIONS else "auto"


def resolve_theme_name(setting: str, color_scheme: str) -> str:
    if setting in ("dark", "light"):
        return setting
    return "light" if color_scheme in ("prefer-light", "default") else "dark"


def build_css(theme_name: str) -> str:
    t = TOKENS["light" if theme_name == "light" else "dark"]
    return f"""
window.ponto-settings {{
    background: transparent;
    color: {t["text"]};
    font-family: 'Inter', 'Adwaita Sans', system-ui, sans-serif;
    font-size: 14px;
}}

.ponto-shell {{
    background: {t["window"]};
    border: 1px solid {t["border"]};
    border-radius: 20px;
    color: {t["text"]};
}}

.ponto-sidebar {{
    background: {t["sidebar"]};
    border-right: 1px solid {t["hair"]};
    border-top-left-radius: 20px;
    border-bottom-left-radius: 20px;
    padding: 18px 12px 14px 12px;
}}

.ponto-brand-icon {{
    min-width: 34px;
    min-height: 34px;
    border-radius: 10px;
    background: linear-gradient(180deg, #5B9BFF 0%, #2F62D9 100%);
    box-shadow: inset 0 1px 0 rgba(255,255,255,0.45), 0 4px 10px rgba(31,95,209,0.35);
}}

.ponto-brand-dot {{
    min-width: 10px;
    min-height: 10px;
    border-radius: 50%;
    background: #FFFFFF;
    box-shadow: 0 0 0 4px rgba(255,255,255,0.28);
}}

.ponto-brand-title {{
    font-size: 15px;
    font-weight: 700;
    color: {t["text"]};
}}

.ponto-brand-sub {{
    font-size: 12px;
    color: {t["text2"]};
}}

button.ponto-nav {{
    min-height: 36px;
    padding: 0 10px;
    border: none;
    border-radius: 10px;
    background: transparent;
    color: {t["text2"]};
    font-size: 14px;
    font-weight: 500;
    box-shadow: none;
}}

button.ponto-nav:hover {{
    background: {t["field"]};
    color: {t["text"]};
}}

button.ponto-nav.active {{
    background: {t["sel"]};
    color: {t["text"]};
}}

.ponto-engine-card {{
    background: {t["group"]};
    border: 1px solid {t["groupBorder"]};
    border-radius: 14px;
    padding: 12px;
}}

.ponto-engine-title {{
    font-size: 13px;
    font-weight: 600;
    color: {t["text"]};
}}

.ponto-engine-desc {{
    font-size: 12px;
    color: {t["text2"]};
}}

.ponto-topbar {{
    min-height: 52px;
    padding: 0 14px 0 40px;
}}

.ponto-saved-label {{
    font-size: 12px;
    color: {t["text2"]};
}}

button.ponto-close {{
    min-width: 28px;
    min-height: 28px;
    padding: 0;
    border-radius: 14px;
    background: {t["field"]};
    border: 1px solid {t["fieldBorder"]};
    color: {t["text"]};
    box-shadow: none;
}}

button.ponto-close:hover {{
    background: {t["fieldHover"]};
}}

.ponto-page-title {{
    font-size: 26px;
    font-weight: 700;
    color: {t["text"]};
}}

.ponto-page-desc {{
    font-size: 14px;
    color: {t["text2"]};
}}

.ponto-section-title {{
    font-size: 12px;
    font-weight: 600;
    letter-spacing: 0.8px;
    color: {t["text2"]};
    margin-left: 4px;
    margin-bottom: 8px;
}}

.ponto-group {{
    background: {t["group"]};
    border: 1px solid {t["groupBorder"]};
    border-radius: 16px;
}}

.ponto-sub-block {{
    background: {t["sub"]};
    border-bottom-left-radius: 15px;
    border-bottom-right-radius: 15px;
}}

.ponto-hairline {{
    min-height: 1px;
    background: {t["hair"]};
}}

.ponto-row {{
    min-height: 56px;
    padding: 10px 16px;
}}

.ponto-row.indent {{
    min-height: 52px;
    padding: 8px 16px 8px 32px;
}}

.ponto-row.compact {{
    min-height: 52px;
    padding: 8px 16px 8px 8px;
}}

.ponto-row-title {{
    font-size: 14px;
    font-weight: 600;
    color: {t["text"]};
}}

.ponto-row-title.indent {{
    font-size: 13.5px;
}}

.ponto-row-desc {{
    font-size: 12.5px;
    color: {t["text2"]};
}}

.ponto-footnote {{
    font-size: 12px;
    color: {t["text3"]};
    margin-left: 4px;
    margin-top: 8px;
}}

.ponto-mono {{
    font-family: 'JetBrains Mono', 'Adwaita Mono', 'Ubuntu Mono', monospace;
    font-size: 12.5px;
}}

.ponto-mono-small {{
    font-family: 'JetBrains Mono', 'Adwaita Mono', 'Ubuntu Mono', monospace;
    font-size: 12px;
    color: {t["text2"]};
}}

.ponto-value-label {{
    font-size: 13px;
    font-weight: 600;
    font-feature-settings: "tnum";
    color: {t["text2"]};
    min-width: 58px;
}}

.ponto-badge {{
    font-size: 11px;
    font-weight: 600;
    padding: 2px 7px;
    border-radius: 6px;
    background: {t["field"]};
    color: {t["text2"]};
}}

.ponto-badge.accent {{
    background: {t["sel"]};
    color: {t["accent"]};
}}

.ponto-dot {{
    min-width: 8px;
    min-height: 8px;
    border-radius: 50%;
}}

.ponto-dot-sm {{
    min-width: 6px;
    min-height: 6px;
    border-radius: 50%;
}}

.ponto-dot.green, .ponto-dot-sm.green {{ background: {t["green"]}; }}
.ponto-dot.green.halo {{ box-shadow: 0 0 0 3px {t["greenHalo"]}; }}
.ponto-dot.amber, .ponto-dot-sm.amber {{ background: {t["amber"]}; }}
.ponto-dot.amber.halo {{ box-shadow: 0 0 0 3px {t["amberHalo"]}; }}
.ponto-dot.red, .ponto-dot-sm.red {{ background: {t["red"]}; }}
.ponto-dot.red.halo {{ box-shadow: 0 0 0 3px {t["redHalo"]}; }}
.ponto-dot.gray, .ponto-dot-sm.gray {{ background: {t["gray"]}; }}
.ponto-dot.gray.halo {{ box-shadow: 0 0 0 3px {t["grayHalo"]}; }}

.ponto-status-green {{ color: {t["green"]}; font-size: 12px; font-weight: 600; }}
.ponto-status-red {{ color: {t["red"]}; font-size: 12px; font-weight: 600; }}
.ponto-status-amber {{ color: {t["amber"]}; font-size: 12px; font-weight: 600; }}
.ponto-status-muted {{ color: {t["text2"]}; font-size: 12px; font-weight: 600; }}

button.ponto-btn {{
    min-height: 32px;
    padding: 0 12px;
    border-radius: 9px;
    font-size: 13px;
    font-weight: 600;
    background: {t["field"]};
    border: 1px solid {t["fieldBorder"]};
    color: {t["text"]};
    box-shadow: none;
}}

button.ponto-btn:hover {{
    background: {t["fieldHover"]};
}}

button.ponto-btn.small {{
    min-height: 28px;
    padding: 0 10px;
    border-radius: 8px;
    font-size: 12px;
}}

button.ponto-btn.primary {{
    min-height: 34px;
    padding: 0 16px;
    border-radius: 10px;
    background: {t["accentFill"]};
    border: none;
    color: #FFFFFF;
}}

button.ponto-btn.primary:hover {{
    opacity: 0.92;
}}

button.ponto-btn.outline {{
    min-height: 34px;
    padding: 0 14px;
    border-radius: 10px;
    background: transparent;
    border: 1px solid {t["fieldBorder"]};
    color: {t["text"]};
}}

button.ponto-btn.outline:hover {{
    background: {t["field"]};
}}

button.ponto-btn.danger {{
    min-height: 32px;
    padding: 0 12px;
    border-radius: 9px;
    background: transparent;
    border: 1px solid {t["fieldBorder"]};
    color: {t["red"]};
}}

button.ponto-btn.danger:hover {{
    background: {t["redHalo"]};
}}

button.ponto-icon-btn {{
    min-width: 30px;
    min-height: 30px;
    padding: 0;
    border-radius: 9px;
    background: transparent;
    border: none;
    color: {t["text2"]};
    box-shadow: none;
}}

button.ponto-icon-btn:hover {{
    background: {t["field"]};
    color: {t["text"]};
}}

button.ponto-add-row {{
    min-height: 48px;
    padding: 0 16px;
    border: none;
    border-bottom-left-radius: 15px;
    border-bottom-right-radius: 15px;
    background: transparent;
    color: {t["accent"]};
    font-size: 14px;
    font-weight: 600;
    box-shadow: none;
}}

button.ponto-add-row:hover {{
    background: {t["field"]};
}}

button.ponto-add-dashed {{
    min-height: 44px;
    padding: 0 12px;
    border-radius: 12px;
    background: transparent;
    border: 1.5px dashed {t["fieldBorder"]};
    color: {t["accent"]};
    font-size: 14px;
    font-weight: 600;
    box-shadow: none;
}}

button.ponto-add-dashed:hover {{
    background: {t["field"]};
}}

/* Provider cards */
button.ponto-provider-card {{
    padding: 14px;
    box-shadow: none;
    color: {t["text"]};
    font-weight: normal;
    border-radius: 16px;
    background: {t["group"]};
    border: 1px solid {t["groupBorder"]};
}}

button.ponto-provider-card:hover {{
    background: {t["field"]};
}}

button.ponto-provider-card:focus-visible {{
    outline: 2px solid {t["accent"]};
    outline-offset: 2px;
}}

button.ponto-provider-card.active {{
    background: {t["sel"]};
    border: 1.5px solid {t["accent"]};
}}

.ponto-provider-avatar {{
    min-width: 30px;
    min-height: 30px;
    border-radius: 9px;
    background: {t["field"]};
    border: 1px solid {t["fieldBorder"]};
}}

/* Radio button for API keys */
button.ponto-radio {{
    min-width: 20px;
    min-height: 20px;
    padding: 0;
    border-radius: 10px;
    background: transparent;
    border: 1.5px solid {t["text3"]};
    box-shadow: none;
}}

button.ponto-radio.active {{
    background: {t["accentFill"]};
    border: none;
}}

.ponto-radio-dot {{
    min-width: 8px;
    min-height: 8px;
    border-radius: 4px;
    background: #FFFFFF;
}}

/* Switches */
switch.ponto-switch {{
    min-width: 44px;
    min-height: 26px;
    border-radius: 13px;
    background: {t["trackOff"]};
    border: none;
    padding: 0;
}}

switch.ponto-switch:checked {{
    background: {t["accentFill"]};
}}

switch.ponto-switch > slider {{
    min-width: 22px;
    min-height: 22px;
    margin: 2px;
    border-radius: 11px;
    background: #FFFFFF;
    box-shadow: 0 1px 3px rgba(0,0,0,0.3);
}}

/* Segmented control */
.ponto-seg {{
    background: {t["field"]};
    border: 1px solid {t["fieldBorder"]};
    border-radius: 10px;
    padding: 2px;
}}

button.ponto-seg-btn {{
    min-height: 28px;
    padding: 0 12px;
    border-radius: 8px;
    border: none;
    background: transparent;
    color: {t["text2"]};
    font-size: 12.5px;
    font-weight: 600;
    box-shadow: none;
}}

button.ponto-seg-btn.compact {{
    min-height: 26px;
    padding: 0 10px;
    font-size: 12px;
}}

button.ponto-seg-btn.mono {{
    font-family: 'JetBrains Mono', 'Adwaita Mono', 'Ubuntu Mono', monospace;
    font-size: 12px;
    font-weight: 500;
}}

button.ponto-seg-btn.active {{
    background: {t["segOn"]};
    color: {t["text"]};
    box-shadow: {t["segOnShadow"]};
}}

/* Sliders */
scale.ponto-scale {{
    min-width: 190px;
}}

scale.ponto-scale trough {{
    min-height: 4px;
    border-radius: 2px;
    background: {t["trackOff"]};
}}

scale.ponto-scale highlight {{
    min-height: 4px;
    border-radius: 2px;
    background: {t["accentFill"]};
}}

scale.ponto-scale slider {{
    min-width: 16px;
    min-height: 16px;
    border-radius: 8px;
    background: #FFFFFF;
    border: 1px solid rgba(0,0,0,0.18);
    box-shadow: 0 1px 3px rgba(0,0,0,0.28);
}}

/* Dropdowns & Inputs */
dropdown.ponto-dropdown > button {{
    min-height: 32px;
    padding: 0 10px 0 12px;
    border-radius: 9px;
    background: {t["field"]};
    border: 1px solid {t["fieldBorder"]};
    color: {t["text"]};
    font-size: 13px;
    font-weight: 500;
    box-shadow: none;
}}

dropdown.ponto-dropdown.mono > button {{
    font-family: 'JetBrains Mono', 'Adwaita Mono', 'Ubuntu Mono', monospace;
    font-size: 12.5px;
    font-weight: 400;
}}

dropdown.ponto-dropdown > button:hover {{
    background: {t["fieldHover"]};
}}

entry.ponto-entry {{
    min-height: 32px;
    padding: 0 12px;
    border-radius: 9px;
    background: {t["field"]};
    border: 1px solid {t["fieldBorder"]};
    color: {t["text"]};
    font-size: 13.5px;
}}

/* Assistant sidebar list */
button.ponto-asst-item {{
    padding: 10px 12px;
    border-radius: 12px;
    background: transparent;
    border: 1px solid transparent;
    color: {t["text"]};
    box-shadow: none;
}}

button.ponto-asst-item:hover {{
    background: {t["field"]};
}}

button.ponto-asst-item.active {{
    background: {t["sel"]};
    border: 1px solid {t["accentBorder"]};
}}

/* Prompt editor */
.ponto-prompt-header {{
    min-height: 48px;
    padding: 0 10px 0 16px;
}}

textview.ponto-prompt {{
    background: {t["codeBg"]};
    color: {t["text"]};
    font-family: 'JetBrains Mono', 'Adwaita Mono', 'Ubuntu Mono', monospace;
    font-size: 12.5px;
}}

textview.ponto-prompt text {{
    background: transparent;
    color: {t["text"]};
}}

.ponto-prompt-footer {{
    padding: 10px 16px;
    font-size: 12px;
    color: {t["text2"]};
}}

.ponto-token-pill {{
    font-family: 'JetBrains Mono', 'Adwaita Mono', 'Ubuntu Mono', monospace;
    font-size: 12px;
    padding: 2px 6px;
    border-radius: 6px;
    background: {t["field"]};
    color: {t["text2"]};
}}

/* Preview boxes */
.ponto-wall-small {{
    background: {WALL_SMALL};
    border-radius: 18px;
    border: 1px solid {t["groupBorder"]};
}}

.ponto-wall-inset {{
    background: {WALL_SMALL};
    border-radius: 14px;
}}

.ponto-preview-dock {{
    background: {t["glassDock"]};
    border: 1px solid {t["border"]};
    border-radius: 999px;
    padding: 0 5px 0 4px;
    color: {t["text"]};
}}

.ponto-preview-pill {{
    background: {t["btn"]};
    border: 1px solid {t["btnBorder"]};
    border-radius: 14px;
    padding: 0 8px;
    color: {t["text2"]};
    font-size: 12px;
    font-weight: 600;
}}

.ponto-preview-asst {{
    background: {t["btn"]};
    border: 1px solid {t["btnBorder"]};
    border-radius: 15px;
    padding: 0 8px;
    color: {t["text"]};
    font-size: 12px;
    font-weight: 600;
}}

.ponto-preview-round {{
    background: {t["btn"]};
    border: 1px solid {t["btnBorder"]};
    border-radius: 14px;
    color: {t["text2"]};
}}

.ponto-preview-card {{
    background: {t["glassCard"]};
    border: 1px solid {t["border"]};
    border-radius: 18px;
    padding: 14px 18px;
}}

.ponto-chip {{
    min-height: 26px;
    padding: 0 10px;
    border-radius: 13px;
    background: {t["field"]};
    border: 1px solid {t["fieldBorder"]};
    font-size: 12px;
    font-weight: 600;
    color: {t["text"]};
}}

.ponto-gaze-hero-title {{
    font-size: 16px;
    font-weight: 700;
    color: {t["text"]};
}}

popover.background > contents {{
    background: {t["popoverBg"]};
    border: 1px solid {t["border"]};
    border-radius: 12px;
    color: {t["text"]};
}}

.ponto-disabled-block {{
    opacity: 0.55;
}}
"""
