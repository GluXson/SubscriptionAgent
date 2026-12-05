"""Wyglad: ciemnoszary z akcentem zielony -> zolty (gradient).

Caly styl jest w warstwie CSS "overrides": NiceGUI uklada style w warstwach (@layer),
a regula !important spoza warstw przegrywa z kazda warstwa.
"""

from __future__ import annotations

from nicegui import ui

GREEN = "#22c55e"
YELLOW = "#eab308"
GRADIENT = f"linear-gradient(90deg, {GREEN} 0%, #84cc16 50%, {YELLOW} 100%)"

PAGE = "#1e2124"
CARD = "#2a2e33"
BUBBLE = "#33383e"
TEXT = "#e5e7eb"

CSS = f"""
@layer overrides {{
body, .q-page, .nicegui-content {{ background: {PAGE}; color: {TEXT}; }}
.q-card {{ background: {CARD} !important; color: {TEXT}; border: 1px solid #3a3f45; }}
.app-header {{ background: #16181b !important; border-bottom: 3px solid transparent;
               border-image: {GRADIENT} 1; }}
.grad-text {{ background: {GRADIENT}; -webkit-background-clip: text; background-clip: text; color: transparent; }}
.q-btn.grad, .q-btn.bg-primary {{ background: {GRADIENT} !important; color: #111 !important; }}
.q-btn.grad.disabled, .q-btn.bg-primary.disabled, .q-btn.send-locked {{ background: #3a3f45 !important;
             color: #6b7280 !important; opacity: 1 !important; }}
.q-linear-progress .q-linear-progress__model {{ background: {GRADIENT} !important; }}
.q-slider__selection, .q-slider__thumb {{ color: {GREEN}; }}

/* dymki: agent ciemnoszary, uzytkownik gradient; bez "ogonkow" */
.q-message-text {{ border-radius: 14px !important; padding: 10px 14px !important; }}
.q-message-text:last-child:before {{ display: none !important; }}
.q-message-received .q-message-text {{ background: {BUBBLE} !important; color: {TEXT} !important; }}
.q-message-received .q-message-text-content {{ color: {TEXT} !important; }}
.q-message-sent .q-message-text {{ background: {GRADIENT} !important; }}
.q-message-sent .q-message-text-content {{ color: #111 !important; font-weight: 500; }}
.q-message-name {{ color: #9ca3af; }}

.notice {{ border-radius: 10px; padding: 8px 12px; font-size: 0.875rem; width: 100%; }}
.notice-info {{ background: #1f3326; color: #bbf7d0; border: 1px solid #2f5a3b; }}
.notice-warning {{ background: #3a3216; color: #fde68a; border: 1px solid #6b5a1e; }}
.changes-bar {{ background: #3a3216; color: #fde68a; border: 1px solid #6b5a1e; border-radius: 10px; }}
.changes-bar .q-item {{ min-height: 36px; }}
.notice-error {{ background: #3b1f1f; color: #fecaca; border: 1px solid #7f2d2d; }}
.overlay {{ position: fixed; inset: 0; z-index: 3000; display: flex; align-items: center; justify-content: center;
            background: rgba(10, 12, 14, 0.78); backdrop-filter: blur(4px); }}
.muted {{ color: #9ca3af; }}
.wrap-text {{ white-space: normal !important; overflow-wrap: anywhere; word-break: break-word; max-width: 100%; }}
.group-box {{ border-left: 3px solid #3a3f45; padding: 4px 0 6px 10px; margin: 2px 0; }}
.details-box {{ background: {CARD}; border: 1px solid #3a3f45; border-radius: 10px; }}
.details-text {{ white-space: pre-wrap; overflow-wrap: anywhere; font-family: Consolas, "Cascadia Mono", monospace;
                font-size: 12px; color: #cbd5e1; max-height: 320px; overflow-y: auto; }}
.prep-card {{ max-height: 92vh; overflow-y: auto; overflow-x: hidden; }}
.input-locked {{ opacity: 0.45; cursor: not-allowed; }}
.input-locked .q-field__control {{ background: repeating-linear-gradient(135deg, #24272b 0 8px, #2a2e33 8px 16px) !important; }}
.input-locked input::placeholder {{ color: #eab308 !important; opacity: 1; }}
.q-table__container, .q-table {{ background: transparent !important; color: {TEXT}; }}
.goal-tile {{ background: {CARD} !important; border: 1px solid #3a3f45; border-radius: 14px; padding: 12px 14px;
             transition: border-color .15s, transform .15s, box-shadow .15s; }}
.goal-tile:hover {{ border-color: {GREEN}; transform: translateY(-2px); box-shadow: 0 6px 18px rgba(34,197,94,.15); }}
.thinking {{ color: {YELLOW}; font-variant-numeric: tabular-nums; }}
}}
"""


def apply() -> None:
    ui.colors(primary=GREEN, secondary=YELLOW, accent="#84cc16", dark=CARD, dark_page=PAGE,
              positive=GREEN, warning=YELLOW)
    ui.dark_mode(True)
    ui.add_css(CSS)
