"""Дизайн-система TRACE Lite: Premium Dark FinTech SaaS."""
from html import escape

import streamlit as st

from graph import COLORS, EDGE_STYLES

ACCENT = "#4DA3FF"
BG = "#080E1C"
SURFACE = "#0F182B"
SURFACE_ALT = "#0B1222"
BORDER = "#1E2E4A"
TEXT = "#E6EDF7"
TEXT_SECONDARY = "#9FB0CC"
TEXT_MUTED = "#6E82A3"

ICONS = {
    "Dashboard": "dashboard",
    "Транзакции": "receipt_long",
    "Счета": "account_balance_wallet",
    "Граф связей": "hub",
    "Сообщества": "groups",
    "Правила": "policy",
}

RULE_DETAILS = {
    "large": {
        "condition": "amount > P95 выборки ИЛИ (≥ 5 операций отправителя, amount ≥ 5 × медиана отправителя и amount ≥ P75) ИЛИ во всплеске/серии amount ≥ 5 × медиана вне серии (при ≥ 3 независимых операциях отправителя вне серии).",
        "analyst_note": "Выявляет аномально крупные переводы относительно портфеля и привычного профиля отправителя, защищая от самоотравления медианы при наличии достаточной истории вне всплесков. Проверьте назначение платежа и источник средств.",
    },
    "night": {
        "condition": "Локальное время операции попадает в интервал 00:00:00–05:59:59.",
        "analyst_note": "Ночная активность сама по себе не критична, но в сочетании с крупной суммой или серией переводов усиливает вероятность несанкционированного доступа или автоматизированного вывода.",
    },
    "burst": {
        "condition": "Отправитель совершил ≥ 5 исходящих переводов в скользящем окне 60 минут.",
        "analyst_note": "Характерно для быстрого распределения средств, дробления платежей (smurfing) или захвата аккаунта. Проверьте список получателей и интервалы между операциями.",
    },
    "transit": {
        "condition": "Счёт получил перевод и в пределах выбранного окна транзита отправил 70–110% этой суммы на третий счёт (A → B → C).",
        "analyst_note": "Один из ключевых индикаторов транзитных («дроп») счетов. Изучите цепочку в разделе «Граф связей», чтобы оценить число звеньев и удержание комиссии.",
    },
    "new": {
        "condition": "Возраст счёта отправителя 0–29 дней (sender_account_age_days < 30) и amount ≥ P75 выборки.",
        "analyst_note": "Новые счета с быстрым выходом на крупные обороты требуют усиленной проверки KYC/AML и сопоставления с источником поступлений.",
    },
    "fan_in": {
        "condition": "Получатель принял переводы от ≥ 5 уникальных отправителей в скользящем окне 24 часа.",
        "analyst_note": "Возможный признак аккумулирующего (сборного) счёта перед дальнейшим выводом. Исключите легитимные сценарии: сборы, маркетплейсы, оплата услуг.",
    },
    "structuring": {
        "condition": "Одна направленная пара sender → receiver совершила ≥ 4 переводов за скользящее окно 6 часов, коэффициент вариации сумм CV ≤ 0.15, общая сумма серии ≥ 2 × P75. Если ≥ 80% сумм лежат непосредственно ниже одного круглого ориентира (в коридоре 95–100%), добавляется поясняющий индикатор без дополнительных баллов.",
        "analyst_note": "Подсвечивает серийные похожие переводы и, при наличии, паттерн сумм, близких к круглому порогу (аналитическая эвристика для демо-данных, не реальный AML-лимит). Учитывается только у отправителя. Это повод для проверки, а не доказательство мошенничества.",
    },
    "split_agg": {
        "condition": "Агрегация (N → 1 → 1): ≥ 3 уникальных отправителя за 48 ч и исходящий перевод ≥ 2 × P75 (70–110% суммы входов) в пределах 6 ч после последнего входа. Разделение (1 → N): вход ≥ 2 × P75 и ≥ 2 исходящих разным получателям (70–110% входа) в окне транзита без возврата отправителю.",
        "analyst_note": "Выявляет сбор средств перед выводом и быстрое дробление крупного входа. Учитывается только у инициатора схемы (сборщика или распределителя) и не дублирует совпадающий транзит 1 → 1. Это индикатор для проверки, а не доказательство мошенничества.",
    },
    "cycle": {
        "condition": "Строгий хронологический цикл длиной 3–5 уникальных счетов (A → B → … → A): интервал между соседними операциями ≤ 6 ч, общая длительность ≤ 24 ч, отношение соседних сумм 0.70–1.10, общее сохранение суммы 0.60–1.15, стартовый перевод ≥ P75.",
        "analyst_note": "Может указывать на круговой оборот средств с возвратом инициатору (возможны и легитимные взаимозачёты). Базовый вес +30; при совпадении с транзитом начисляется +15 вместо +30. Роль в цикле (инициатор / участник) отображается отдельно от транзитной роли. Это повод для проверки, а не доказательство мошенничества.",
    },
}

CSS = f"""<style>
@import url('https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;500;600&family=IBM+Plex+Sans:wght@400;500;600;700&display=swap');

:root {{
    --bg: {BG};
    --surface: {SURFACE};
    --surface-alt: {SURFACE_ALT};
    --border: {BORDER};
    --border-hover: #2E456B;
    --accent: {ACCENT};
    --text: {TEXT};
    --text-sec: {TEXT_SECONDARY};
    --text-muted: {TEXT_MUTED};
    --low: {COLORS["Низкий"]};
    --mid: {COLORS["Средний"]};
    --high: {COLORS["Высокий"]};
    --transit: {EDGE_STYLES["transit"][0]};
}}

html, body, [class*="st-"]:not([data-testid="stIconMaterial"]) {{
    font-family: 'IBM Plex Sans', -apple-system, BlinkMacSystemFont, sans-serif;
    color: var(--text);
}}
[data-testid="stIconMaterial"] {{
    font-family: 'Material Symbols Rounded' !important;
}}
.stApp {{
    background: var(--bg);
}}
[data-testid="stHeader"] {{
    background: rgba(8, 14, 28, 0.90) !important;
    backdrop-filter: blur(10px);
    border-bottom: 1px solid #162238;
}}
.stMainBlockContainer {{
    max-width: 1460px;
    padding: 4.1rem 2rem 2.75rem 2rem;
}}

/* Sidebar */
[data-testid="stSidebar"] {{
    background: var(--surface-alt);
    border-right: 1px solid #17243B;
}}
[data-testid="stSidebar"] > div:first-child {{
    padding-top: 0.75rem;
}}
.tl-brand {{
    display: flex;
    align-items: center;
    gap: 11px;
    padding: 0 2px 12px 2px;
    margin-bottom: 10px;
    border-bottom: 1px solid #182640;
}}
.tl-brand-mark {{
    width: 34px;
    height: 34px;
    border-radius: 9px;
    background: rgba(77, 163, 255, 0.14);
    border: 1px solid rgba(77, 163, 255, 0.40);
    display: flex;
    align-items: center;
    justify-content: center;
    flex-shrink: 0;
}}
.tl-brand-title {{
    font-size: 1.05rem;
    font-weight: 700;
    letter-spacing: -0.015em;
    color: var(--text);
    line-height: 1.15;
}}
.tl-brand-sub {{
    font-size: 0.72rem;
    font-weight: 500;
    color: var(--text-muted);
    letter-spacing: 0.04em;
    text-transform: uppercase;
    margin-top: 2px;
}}
.tl-side-label {{
    font-size: 0.68rem;
    font-weight: 600;
    text-transform: uppercase;
    letter-spacing: 0.08em;
    color: var(--text-muted);
    margin: 10px 0 5px 2px;
}}
[data-testid="stSidebar"] [role="radiogroup"] {{
    gap: 3px;
}}
[data-testid="stSidebar"] [role="radiogroup"] label {{
    width: 100%;
    padding: 7px 11px;
    border-radius: 8px;
    border: 1px solid transparent;
    transition: background-color 0.16s ease, border-color 0.16s ease, color 0.16s ease;
    cursor: pointer;
}}
[data-testid="stSidebar"] [role="radiogroup"] label:hover {{
    background: rgba(77, 163, 255, 0.07);
    border-color: #213457;
}}
[data-testid="stSidebar"] [role="radiogroup"] label:has(input:checked) {{
    background: rgba(77, 163, 255, 0.13);
    border-color: rgba(77, 163, 255, 0.55);
}}
[data-testid="stSidebar"] [role="radiogroup"] label p {{
    font-size: 0.9rem;
    font-weight: 500;
    color: var(--text);
}}
[data-testid="stSidebar"] [data-testid="stFileUploader"] section {{
    background: var(--surface);
    border: 1px dashed #294066;
    border-radius: 10px;
    padding: 10px;
}}
[data-testid="stSidebar"] [data-testid="stFileUploaderFile"] {{
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 6px 8px;
}}
[data-testid="stSidebar"] [data-testid="stFileUploaderFile"] svg {{
    fill: var(--accent) !important;
    color: var(--accent) !important;
}}
[data-testid="stSidebar"] [data-testid="stFileUploaderFile"] > div:first-child {{
    background: rgba(77, 163, 255, 0.14) !important;
    border: 1px solid rgba(77, 163, 255, 0.32) !important;
    border-radius: 6px;
}}
/* Streamlit 1.69+ file chip icon container */
[data-testid="stSidebar"] [data-testid="stFileChip"] {{
    background: var(--surface) !important;
    border: 1px solid var(--border) !important;
    border-radius: 8px !important;
}}
[data-testid="stSidebar"] [data-testid="stFileChip"] > div:first-child,
[data-testid="stSidebar"] [data-testid="stFileChip"] [data-testid="stFileChipIcon"],
[data-testid="stSidebar"] [data-testid="stFileUploaderFile"] [data-testid="stFileUploaderFileData"] > div:first-child {{
    background: rgba(77, 163, 255, 0.14) !important;
    border: 1px solid rgba(77, 163, 255, 0.32) !important;
    border-radius: 6px !important;
    color: #60A5FA !important;
}}
[data-testid="stSidebar"] [data-testid="stFileChip"] svg,
[data-testid="stSidebar"] [data-testid="stFileChip"] [data-testid="stIconMaterial"] {{
    color: #60A5FA !important;
    fill: #60A5FA !important;
}}
[data-testid="stSidebar"] [data-testid="stCaptionContainer"] p,
[data-testid="stSidebar"] .stCaption {{
    color: #9FB0CC !important;
    font-size: 0.80rem !important;
}}
[data-testid="stSidebar"] [data-testid="stDownloadButton"] button {{
    width: 100%;
    background: rgba(77, 163, 255, 0.14);
    border: 1px solid rgba(77, 163, 255, 0.45);
    color: #D8E9FF;
    border-radius: 8px;
    font-weight: 500;
    transition: background-color 0.16s ease, border-color 0.16s ease;
}}
[data-testid="stSidebar"] [data-testid="stDownloadButton"] button:hover {{
    background: rgba(77, 163, 255, 0.24);
    border-color: var(--accent);
}}

/* Page header */
.tl-page-head {{
    display: flex;
    flex-wrap: wrap;
    align-items: flex-end;
    justify-content: space-between;
    gap: 12px;
    padding-bottom: 16px;
    margin-bottom: 18px;
    border-bottom: 1px solid #182640;
}}
.tl-eyebrow {{
    font-size: 0.72rem;
    font-weight: 600;
    letter-spacing: 0.09em;
    text-transform: uppercase;
    color: var(--accent);
    margin-bottom: 4px;
}}
.tl-h1 {{
    font-size: 1.75rem;
    font-weight: 700;
    letter-spacing: -0.025em;
    color: var(--text);
    line-height: 1.15;
    margin: 0;
}}
.tl-subtitle {{
    font-size: 0.92rem;
    color: var(--text-sec);
    margin-top: 5px;
}}

/* Status strip */
.tl-status-strip {{
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 8px 18px;
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 10px 16px;
    margin-bottom: 16px;
    font-size: 0.84rem;
    color: var(--text-sec);
}}
.tl-status-item {{
    display: inline-flex;
    align-items: center;
    gap: 7px;
}}
.tl-status-dot {{
    width: 7px;
    height: 7px;
    border-radius: 50%;
    flex-shrink: 0;
}}
.tl-mono {{
    font-family: 'IBM Plex Mono', monospace;
    font-variant-numeric: tabular-nums;
}}

/* Cards & Grids */
.tl-card {{
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 12px;
    padding: 18px 20px;
    margin-bottom: 14px;
    transition: border-color 0.16s ease;
}}
.tl-card:hover {{
    border-color: var(--border-hover);
}}
.tl-kpi-grid {{
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(210px, 1fr));
    gap: 14px;
    margin-bottom: 18px;
}}
.tl-kpi-grid-3 {{
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(190px, 1fr));
    gap: 14px;
    margin-bottom: 16px;
}}
.tl-kpi {{
    background: var(--surface);
    border: 1px solid var(--border);
    border-top: 2px solid var(--accent);
    border-radius: 12px;
    padding: 16px 18px;
    transition: border-color 0.16s ease, transform 0.16s ease;
}}
.tl-kpi:hover {{
    border-color: var(--border-hover);
    transform: translateY(-1px);
}}
.tl-kpi-label {{
    font-size: 0.76rem;
    font-weight: 600;
    text-transform: uppercase;
    letter-spacing: 0.06em;
    color: var(--text-muted);
    margin-bottom: 8px;
}}
.tl-kpi-value {{
    font-family: 'IBM Plex Mono', monospace;
    font-size: clamp(1.35rem, 2.2vw, 1.9rem);
    font-weight: 600;
    letter-spacing: -0.02em;
    color: var(--text);
    line-height: 1.15;
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
}}
.tl-kpi-value-wrap {{
    font-family: 'IBM Plex Mono', monospace;
    font-size: clamp(1.15rem, 1.9vw, 1.65rem);
    font-weight: 600;
    letter-spacing: -0.02em;
    color: var(--text);
    line-height: 1.2;
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
}}
.tl-kpi-meta {{
    font-size: 0.8rem;
    color: var(--text-sec);
    margin-top: 8px;
}}

/* Section labels */
.tl-section-head {{
    display: flex;
    flex-wrap: wrap;
    align-items: baseline;
    justify-content: space-between;
    gap: 4px 12px;
    margin: 18px 0 10px 0;
}}
.tl-section-title {{
    font-size: 1rem;
    font-weight: 600;
    color: var(--text);
    letter-spacing: -0.01em;
    overflow-wrap: break-word;
}}
.tl-section-meta {{
    font-size: 0.8rem;
    color: var(--text-muted);
    overflow-wrap: break-word;
}}
.tl-expl-list {{
    display: flex;
    flex-direction: column;
    gap: 8px;
    margin: 6px 0 14px 0;
}}
.tl-expl-item {{
    background: var(--surface);
    border: 1px solid var(--border);
    border-left: 3px solid var(--accent);
    border-radius: 8px;
    padding: 10px 14px;
    font-size: 0.88rem;
    line-height: 1.45;
    color: var(--text);
}}
.tl-expl-item.muted {{
    border-left-color: #4A5D80;
    color: var(--text-sec);
    font-size: 0.83rem;
}}
.tl-expl-detail {{
    color: var(--text-sec);
}}
.tl-table-scroll-hint {{
    display: none;
    font-size: 0.75rem;
    color: var(--text-muted);
    margin: -4px 0 6px 0;
    text-align: right;
}}
.tl-comm-chart-marker {{
    display: none;
}}
@media (max-width: 768px) {{
    .stMainBlockContainer {{
        padding: 3.6rem 0.9rem 2rem 0.9rem !important;
    }}
    .tl-h1 {{
        font-size: 1.4rem;
    }}
    .tl-page-head {{
        padding-bottom: 12px;
        margin-bottom: 14px;
    }}
    .tl-section-head {{
        flex-direction: column;
        align-items: flex-start;
        gap: 2px;
        margin: 14px 0 8px 0;
    }}
    .tl-kpi-grid, .tl-kpi-grid-3 {{
        grid-template-columns: 1fr;
        gap: 10px;
    }}
    .tl-status-strip {{
        padding: 8px 12px;
        gap: 6px 12px;
        font-size: 0.8rem;
    }}
    [data-testid="stDataFrame"] {{
        overflow-x: auto;
    }}
    .tl-table-scroll-hint {{
        display: block;
    }}
    [data-testid="stElementContainer"]:has(.tl-comm-chart-marker) + [data-testid="stElementContainer"] [data-testid="stPlotlyChart"],
    .stElementContainer:has(.tl-comm-chart-marker) + .stElementContainer [data-testid="stPlotlyChart"] {{
        max-height: 390px !important;
        overflow: hidden !important;
        border-radius: 12px !important;
        border: 1px solid var(--border) !important;
        background: var(--surface) !important;
    }}
    [data-testid="stElementContainer"]:has(.tl-comm-chart-marker) + [data-testid="stElementContainer"] [data-testid="stPlotlyChart"] > div,
    .stElementContainer:has(.tl-comm-chart-marker) + .stElementContainer [data-testid="stPlotlyChart"] > div {{
        border: none !important;
        border-radius: 0 !important;
    }}
}}

/* Badges & Pills */
.tl-badge {{
    display: inline-flex;
    align-items: center;
    gap: 6px;
    border: 1px solid;
    border-radius: 999px;
    padding: 2px 10px;
    font-size: 0.76rem;
    font-weight: 600;
    letter-spacing: 0.01em;
    white-space: nowrap;
}}
.tl-chip {{
    display: inline-flex;
    align-items: center;
    gap: 6px;
    background: rgba(148, 163, 184, 0.08);
    border: 1px solid #243554;
    border-radius: 999px;
    padding: 3px 11px;
    font-size: 0.78rem;
    color: var(--text-sec);
    white-space: nowrap;
}}

/* Score Card */
.tl-score-top {{
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 8px 10px;
    margin-bottom: 10px;
}}
.tl-card, .tl-rule-card, .tl-kpi {{
    overflow: hidden;
}}
.tl-score-id {{
    font-family: 'IBM Plex Mono', monospace;
    font-size: 0.92rem;
    font-weight: 600;
    color: var(--text-sec);
}}
.tl-score-num {{
    font-family: 'IBM Plex Mono', monospace;
    font-size: 2.3rem;
    font-weight: 700;
    line-height: 1.05;
    font-variant-numeric: tabular-nums;
    color: var(--text);
}}
.tl-score-denom {{
    font-size: 0.95rem;
    font-weight: 500;
    color: var(--text-muted);
    margin-left: 4px;
}}
.tl-bar {{
    height: 8px;
    background: #1B2A45;
    border-radius: 999px;
    overflow: hidden;
    margin: 14px 0 12px 0;
}}
.tl-bar-fill {{
    height: 100%;
    border-radius: 999px;
}}
.tl-meta-grid {{
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(120px, 1fr));
    gap: 10px;
    padding-top: 12px;
    border-top: 1px solid #1A2944;
    margin-top: 10px;
}}
.tl-meta-k {{
    font-size: 0.7rem;
    text-transform: uppercase;
    letter-spacing: 0.06em;
    color: var(--text-muted);
}}
.tl-meta-v {{
    font-family: 'IBM Plex Mono', monospace;
    font-size: 0.84rem;
    font-weight: 500;
    color: var(--text);
    margin-top: 2px;
    overflow-wrap: anywhere;
}}

/* Rule cards */
.tl-rule-card {{
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 12px;
    padding: 18px 20px;
    margin-bottom: 14px;
    transition: border-color 0.16s ease;
}}
.tl-rule-card:hover {{
    border-color: var(--border-hover);
}}
.tl-rule-head {{
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 6px 10px;
    margin-bottom: 8px;
}}
.tl-rule-title {{
    font-size: 1rem;
    font-weight: 600;
    color: var(--text);
}}
.tl-rule-desc {{
    font-size: 0.88rem;
    color: var(--text-sec);
    line-height: 1.5;
}}
.tl-rule-block {{
    background: var(--surface-alt);
    border: 1px solid #1A2842;
    border-radius: 8px;
    padding: 10px 12px;
    margin-top: 10px;
}}
.tl-rule-block-label {{
    font-size: 0.68rem;
    font-weight: 600;
    text-transform: uppercase;
    letter-spacing: 0.07em;
    color: var(--text-muted);
    margin-bottom: 4px;
}}
.tl-rule-block-text {{
    font-size: 0.83rem;
    color: #C7D4E8;
    line-height: 1.45;
}}

/* Pipeline strip */
.tl-pipeline {{
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
    gap: 10px;
    margin-bottom: 16px;
}}
.tl-step {{
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 12px 14px;
}}
.tl-step-num {{
    font-family: 'IBM Plex Mono', monospace;
    font-size: 0.7rem;
    color: var(--accent);
    font-weight: 600;
    margin-bottom: 3px;
}}
.tl-step-title {{
    font-size: 0.88rem;
    font-weight: 600;
    color: var(--text);
}}
.tl-step-sub {{
    font-size: 0.78rem;
    color: var(--text-muted);
    margin-top: 2px;
}}

/* Empty / onboarding state */
.tl-empty {{
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 14px;
    padding: 28px 30px;
    margin-top: 8px;
}}
.tl-empty-title {{
    font-size: 1.2rem;
    font-weight: 600;
    color: var(--text);
    margin-bottom: 6px;
}}
.tl-empty-sub {{
    font-size: 0.92rem;
    color: var(--text-sec);
    margin-bottom: 16px;
}}
.tl-cols-wrap {{
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
}}

/* Legend row */
.tl-legend {{
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
    align-items: center;
    margin: 6px 0 12px 0;
}}
.tl-legend-item {{
    display: inline-flex;
    align-items: center;
    gap: 6px;
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 999px;
    padding: 4px 11px;
    font-size: 0.78rem;
    color: var(--text-sec);
}}
.tl-line-swatch {{
    width: 14px;
    height: 3px;
    border-radius: 2px;
    display: inline-block;
}}

/* Dataframes & Charts frames */
[data-testid="stDataFrame"], [data-testid="stPlotlyChart"] {{
    border: 1px solid var(--border);
    border-radius: 12px;
    overflow: hidden;
    background: var(--surface);
}}
[data-testid="stExpander"] {{
    border: 1px solid var(--border) !important;
    border-radius: 10px !important;
    background: var(--surface);
}}
div[data-baseweb="select"] > div,
[data-testid="stTextInput"] input {{
    background: var(--surface) !important;
    border-color: var(--border) !important;
    border-radius: 8px !important;
}}
.stCaption, [data-testid="stCaptionContainer"] p {{
    color: var(--text-muted) !important;
    font-size: 0.82rem !important;
}}
</style>"""


def html(text):
    st.markdown(text, unsafe_allow_html=True)


def setup():
    html(CSS)
    logo_svg = (
        '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" '
        'xmlns="http://www.w3.org/2000/svg">'
        '<circle cx="6" cy="18" r="2.6" stroke="#4DA3FF" stroke-width="2"/>'
        '<circle cx="12" cy="6" r="2.6" stroke="#A78BFA" stroke-width="2"/>'
        '<circle cx="18" cy="16" r="2.6" stroke="#34D399" stroke-width="2"/>'
        '<path d="M7.3 15.6L10.7 8.4M13.5 8.2L16.7 13.7" stroke="#4DA3FF" stroke-width="1.9" stroke-linecap="round"/>'
        '</svg>'
    )
    st.sidebar.markdown(
        f'<div class="tl-brand"><div class="tl-brand-mark">{logo_svg}</div>'
        '<div><div class="tl-brand-title">TRACE Lite</div>'
        '<div class="tl-brand-sub">Fraud Intelligence</div></div></div>'
        '<div class="tl-side-label">Навигация</div>',
        unsafe_allow_html=True,
    )


def sidebar_label(text):
    st.sidebar.markdown(f'<div class="tl-side-label">{escape(text)}</div>', unsafe_allow_html=True)


def nav_label(page):
    return f":material/{ICONS[page]}: {page}"


def page_header(eyebrow, title, subtitle, pill=None):
    pill_html = f'<span class="tl-chip">{escape(pill)}</span>' if pill else ""
    html(
        f'<div class="tl-page-head"><div>'
        f'<div class="tl-eyebrow">{escape(eyebrow)}</div>'
        f'<h1 class="tl-h1">{escape(title)}</h1>'
        f'<div class="tl-subtitle">{escape(subtitle)}</div>'
        f'</div>{pill_html}</div>'
    )


def status_strip(filename, total, valid, bad_count, date_range, window_min):
    dot_color = COLORS["Средний"] if bad_count else COLORS["Низкий"]
    health = f"Ошибок строк: {bad_count}" if bad_count else "Данные проверены"
    items = [
        (ACCENT, f"Файл: <span class='tl-mono'>{escape(filename)}</span>"),
        (COLORS["Низкий"], f"Корректных: <span class='tl-mono'>{valid} / {total}</span>"),
        (dot_color, escape(health)),
        ("#6E82A3", f"Период: <span class='tl-mono'>{escape(date_range)}</span>"),
        (EDGE_STYLES["transit"][0], f"Окно транзита: <span class='tl-mono'>{window_min} мин</span>"),
    ]
    inner = "".join(
        f'<span class="tl-status-item"><span class="tl-status-dot" style="background:{c}"></span><span>{label}</span></span>'
        for c, label in items
    )
    html(f'<div class="tl-status-strip">{inner}</div>')


def section_head(title, meta=""):
    meta_html = f'<span class="tl-section-meta">{escape(meta)}</span>' if meta else ""
    html(f'<div class="tl-section-head"><span class="tl-section-title">{escape(title)}</span>{meta_html}</div>')


def kpis(items, columns_class="tl-kpi-grid"):
    """items: list of (label, value, accent_color, meta_text)."""
    cards = []
    for item in items:
        label, value, color = item[0], item[1], item[2]
        meta = item[3] if len(item) > 3 else ""
        meta_html = f'<div class="tl-kpi-meta">{escape(str(meta))}</div>' if meta else ""
        cards.append(
            f'<div class="tl-kpi" style="border-top-color:{color}">'
            f'<div class="tl-kpi-label">{escape(str(label))}</div>'
            f'<div class="tl-kpi-value">{escape(str(value))}</div>'
            f'{meta_html}</div>'
        )
    html(f'<div class="{columns_class}">{"".join(cards)}</div>')


def badge(level):
    c = COLORS[level]
    return (
        f'<span class="tl-badge" style="color:{c};border-color:{c};background:{c}1A">'
        f'<span class="tl-status-dot" style="background:{c}"></span>{escape(str(level))} риск</span>'
    )


def score_card(title, score, level, subtitle="", meta=None):
    pct = max(0.0, min(100.0, float(score)))
    c = COLORS[level]
    meta_html = ""
    if meta:
        cells = "".join(
            f'<div><div class="tl-meta-k">{escape(str(k))}</div><div class="tl-meta-v">{escape(str(v))}</div></div>'
            for k, v in meta
        )
        meta_html = f'<div class="tl-meta-grid">{cells}</div>'
    sub_html = f'<div class="tl-rule-desc">{escape(str(subtitle))}</div>' if subtitle else ""
    html(
        f'<div class="tl-card" style="border-top:2px solid {c}">'
        f'<div class="tl-score-top"><div class="tl-score-id">{escape(str(title))}</div>{badge(level)}</div>'
        f'<div><span class="tl-score-num">{escape(str(score))}</span><span class="tl-score-denom">/ 100</span></div>'
        f'<div class="tl-bar"><div class="tl-bar-fill" style="width:{pct}%;background:{c}"></div></div>'
        f'{sub_html}{meta_html}</div>'
    )


def rule_card(name, points, text, condition=None, analyst_note=None):
    pts_label = f"+{points} баллов" if str(points) else "Сработало"
    extra = ""
    if condition:
        extra += (
            f'<div class="tl-rule-block"><div class="tl-rule-block-label">Условие срабатывания</div>'
            f'<div class="tl-rule-block-text">{escape(condition)}</div></div>'
        )
    if analyst_note:
        extra += (
            f'<div class="tl-rule-block"><div class="tl-rule-block-label">Объяснение для аналитика</div>'
            f'<div class="tl-rule-block-text">{escape(analyst_note)}</div></div>'
        )
    html(
        f'<div class="tl-rule-card">'
        f'<div class="tl-rule-head"><span class="tl-rule-title">{escape(str(name))}</span>'
        f'<span class="tl-badge" style="color:{ACCENT};border-color:rgba(77,163,255,0.45);background:rgba(77,163,255,0.12)">{escape(pts_label)}</span></div>'
        f'<div class="tl-rule-desc">{escape(str(text))}</div>{extra}</div>'
    )


def pipeline_strip(steps):
    cards = "".join(
        f'<div class="tl-step"><div class="tl-step-num">{escape(num)}</div>'
        f'<div class="tl-step-title">{escape(title)}</div>'
        f'<div class="tl-step-sub">{escape(sub)}</div></div>'
        for num, title, sub in steps
    )
    html(f'<div class="tl-pipeline">{cards}</div>')


def flow_card(title, count, total_amount, counterparties, accent):
    formatted = f"{total_amount:,.0f}".replace(",", " ")
    html(
        f'<div class="tl-kpi" style="border-top-color:{accent}">'
        f'<div class="tl-kpi-label">{escape(title)}</div>'
        f'<div class="tl-kpi-value-wrap">{formatted}</div>'
        f'<div class="tl-kpi-meta">Операций: {count} · Контрагентов: {counterparties}</div></div>'
    )


def graph_legend():
    nodes_html = "".join(
        f'<span class="tl-legend-item"><span class="tl-status-dot" style="background:{c}"></span>{k} риск счёта</span>'
        for k, c in COLORS.items()
    )
    edges_html = "".join(
        f'<span class="tl-legend-item"><span class="tl-line-swatch" style="background:{EDGE_STYLES[k][0]}"></span>{label}</span>'
        for k, label in (("normal", "Обычная связь"), ("high", "Высокий риск"), ("transit", "Транзит"), ("cycle", "Цикл"))
    )
    html(f'<div class="tl-legend">{nodes_html}{edges_html}</div>')


def community_legend(communities, selected_id=None):
    pills = []
    for c in communities:
        cid = c["community_id"]
        is_dim = selected_id is not None and cid != selected_id
        style = f"background:{c['color']};" + ("opacity:0.35;" if is_dim else "")
        text_style = "opacity:0.45;" if is_dim else ""
        pills.append(
            f'<span class="tl-legend-item" style="{text_style}">'
            f'<span class="tl-dot" style="{style}"></span>{escape(cid)} ({c["accounts_count"]})</span>'
        )
    html(f'<div class="tl-legend">{"".join(pills)}</div>')


def empty_state(required_cols, rules_count=9):
    chips = "".join(f'<span class="tl-chip tl-mono">{escape(c)}</span>' for c in required_cols)
    html(
        '<div class="tl-empty">'
        '<div class="tl-empty-title">Загрузите CSV-файл для начала анализа</div>'
        '<div class="tl-empty-sub">Выберите файл в боковой панели слева. TRACE Lite проверит корректность данных, '
        f'запустит {rules_count} правил обнаружения аномалий, рассчитает Risk Score и построит граф связей между счетами.</div>'
        f'<div class="tl-side-label" style="margin-top:0">Обязательные колонки</div><div class="tl-cols-wrap">{chips}</div>'
        '<div class="tl-meta-grid" style="margin-top:18px">'
        '<div><div class="tl-meta-k">Кодировки</div><div class="tl-meta-v">UTF-8 / CP1251</div></div>'
        '<div><div class="tl-meta-k">Форматы сумм</div><div class="tl-meta-v">1000 · 1,000 · 1 234,50</div></div>'
        '<div><div class="tl-meta-k">Экспорт</div><div class="tl-meta-v">results.csv (UTF-8 BOM)</div></div>'
        '<div><div class="tl-meta-k">Опционально</div><div class="tl-meta-v">sender_account_age_days</div></div>'
        '</div></div>'
    )


def table(df, columns, height=None):
    labels = {
        "transaction_id": "ID операции",
        "timestamp": "Дата и время",
        "sender_account": "Отправитель",
        "receiver_account": "Получатель",
        "amount": "Сумма",
        "channel": "Канал",
        "city": "Город",
        "risk_level": "Уровень",
        "rules": "Причины",
        "account": "Счёт",
        "operations": "Операций",
        "flagged": "Подозрительных",
        "transit_role": "Роль в транзите",
        "cycle_role": "Роль в цикле",
        "in_count": "Вход.",
        "out_count": "Исход.",
        "turnover": "Оборот",
    }
    config = {k: st.column_config.Column(v) for k, v in labels.items() if k in columns}
    if "transaction_id" in columns:
        config["transaction_id"] = st.column_config.TextColumn("ID операции", width=92)
    if "sender_account" in columns:
        config["sender_account"] = st.column_config.TextColumn("Отправитель", width=96)
    if "receiver_account" in columns:
        config["receiver_account"] = st.column_config.TextColumn("Получатель", width=96)
    if "risk_level" in columns:
        config["risk_level"] = st.column_config.TextColumn("Уровень", width=80)
    if "risk_score" in columns:
        config["risk_score"] = st.column_config.ProgressColumn("Risk Score", min_value=0, max_value=100, format="%d", width=102)
    if "amount" in columns:
        config["amount"] = st.column_config.NumberColumn("Сумма", format="localized", width=88)
    if "turnover" in columns:
        config["turnover"] = st.column_config.NumberColumn("Оборот", format="localized", width="small")
    if "timestamp" in columns:
        config["timestamp"] = st.column_config.DatetimeColumn("Дата и время", format="YYYY-MM-DD HH:mm:ss", width=152)
    if "rules" in columns:
        config["rules"] = st.column_config.TextColumn("Причины", width=480)
    if "transit_role" in columns:
        config["transit_role"] = st.column_config.TextColumn("Роль в транзите", width=330)
    if "cycle_role" in columns:
        config["cycle_role"] = st.column_config.TextColumn("Роль в цикле", width=200)
    subset = df[columns]
    kwargs = {"hide_index": True, "column_config": config, "width": "stretch"}
    if height is not None:
        if len(subset) == 0:
            kwargs["height"] = 78
        else:
            kwargs["height"] = min(height, max(78, 40 + 35 * len(subset)))
    if len(columns) >= 5:
        html('<div class="tl-table-scroll-hint">← прокрутите таблицу вправо →</div>')
    if len(subset) and "risk_level" in subset.columns:
        try:
            styled = subset.style.map(
                lambda v: f"color:{COLORS.get(v, TEXT)};font-weight:600", subset=["risk_level"]
            )
            st.dataframe(styled, **kwargs)
            return
        except Exception:
            pass
    st.dataframe(subset, **kwargs)


def explanation_list(items):
    """Отображает структурированный список причин риска счёта без строкового split('; ')."""
    if not items:
        return
    blocks = []
    for item in items:
        kind = item.get("kind", "rule")
        title = escape(str(item.get("title", "")))
        detail = escape(str(item.get("detail", "")))
        if kind == "excluded":
            blocks.append(f'<div class="tl-expl-item muted"><b>{title}</b> <span class="tl-expl-detail">{detail}</span></div>')
        else:
            blocks.append(f'<div class="tl-expl-item"><b>{title}</b>: <span class="tl-expl-detail">{detail}</span></div>')
    html(f'<div class="tl-expl-list">{"".join(blocks)}</div>')


def chart(fig, height=320):
    fig.update_layout(
        template="plotly_dark",
        height=height,
        paper_bgcolor=SURFACE,
        plot_bgcolor=SURFACE,
        margin=dict(l=18, r=18, t=50, b=34),
        font=dict(family="IBM Plex Sans, sans-serif", color=TEXT_SECONDARY, size=12),
        title=dict(font=dict(size=14, color=TEXT, family="IBM Plex Sans, sans-serif"), x=0.02, y=0.95),
        hoverlabel=dict(bgcolor=SURFACE_ALT, bordercolor="#2A3E63", font=dict(color=TEXT, family="IBM Plex Sans, sans-serif")),
        colorway=[ACCENT],
    )
    fig.update_xaxes(showgrid=False, linecolor="#1F304D", tickangle=0, tickfont=dict(color=TEXT_MUTED, size=11))
    fig.update_yaxes(gridcolor="#1B2A45", zerolinecolor="#1F304D", tickfont=dict(color=TEXT_MUTED, size=11))
    fig.for_each_trace(
        lambda t: t.update(marker_color=ACCENT)
        if getattr(getattr(t, "marker", None), "color", None) == "#636efa"
        else None
    )
    st.plotly_chart(fig, theme=None, width="stretch")
