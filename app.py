import networkx as nx
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

import analysis
import graph
import ui

st.set_page_config(page_title="TRACE Lite — Fraud Intelligence", page_icon="◆", layout="wide")
ui.setup()

NAV_PAGES = ["Dashboard", "Транзакции", "Счета", "Граф связей", "Сообщества", "Правила"]

st.session_state.setdefault("nav_page", "Dashboard")
st.session_state.setdefault("review_txs", set())
st.session_state.setdefault("review_accounts", set())
st.session_state.setdefault("last_tx_id", None)
st.session_state.setdefault("last_tx_level", None)
st.session_state.setdefault("tx_levels", ["Высокий", "Средний"])


def _queue_nav(target_page, target_account=None, source_tx_id=None, source_tx_level=None, restore_tx=False):
    st.session_state["pending_nav"] = {
        "page": target_page,
        "account": target_account,
        "source_tx_id": source_tx_id,
        "source_tx_level": source_tx_level,
        "restore_tx": restore_tx,
    }


_pending_nav = st.session_state.pop("pending_nav", None)
if _pending_nav:
    target_page = _pending_nav.get("page")
    if target_page in NAV_PAGES:
        st.session_state["nav_page"] = target_page
    if _pending_nav.get("source_tx_id"):
        st.session_state["last_tx_id"] = _pending_nav["source_tx_id"]
        if _pending_nav.get("source_tx_level") is not None:
            st.session_state["last_tx_level"] = _pending_nav["source_tx_level"]
    target_acc = _pending_nav.get("account")
    if target_page == "Счета" and target_acc:
        st.session_state["accounts_search"] = ""
        st.session_state["accounts_selectbox"] = target_acc
    elif target_page == "Граф связей" and target_acc:
        st.session_state["graph_search"] = ""
        st.session_state["graph_selectbox"] = target_acc
    elif target_page == "Транзакции" and _pending_nav.get("restore_tx"):
        restore_id = _pending_nav.get("source_tx_id") or st.session_state.get("last_tx_id")
        restore_lvl = _pending_nav.get("source_tx_level") or st.session_state.get("last_tx_level")
        if restore_id:
            st.session_state["tx_selectbox"] = restore_id
        if restore_lvl and restore_lvl in ("Низкий", "Средний", "Высокий"):
            cur_levels = list(st.session_state.get("tx_levels", ["Высокий", "Средний"]))
            if restore_lvl not in cur_levels:
                cur_levels.append(restore_lvl)
            st.session_state["tx_levels"] = cur_levels

page = st.sidebar.radio(
    "Раздел",
    NAV_PAGES,
    format_func=ui.nav_label,
    label_visibility="collapsed",
    key="nav_page",
)
ui.sidebar_label("Данные и параметры")
file = st.sidebar.file_uploader("CSV с транзакциями", type="csv")
window = st.sidebar.slider("Окно транзита, минут", 10, 360, 60, 10)


@st.cache_data(show_spinner="Анализируем транзакции…")
def run(data, window_min):
    out, clean, pairs, split_agg_events, cycle_events = analysis.analyze_full(analysis.read_csv(data), window_min)
    warnings = list(out.attrs.get("warnings", []))
    accounts = analysis.account_risk(
        clean, pairs, split_agg_events=split_agg_events, cycle_events=cycle_events, window_min=window_min
    ) if len(clean) else None
    return out, clean, pairs, split_agg_events, cycle_events, accounts, warnings


def build_account_explanation_items(acc_id, info, clean_df, pairs, split_agg_events, cycle_events, structuring_events=None):
    """Формирует структурированные пункты объяснения риска счёта без строкового split('; ')."""
    related = clean_df[(clean_df["sender_account"] == acc_id) | (clean_df["receiver_account"] == acc_id)]
    sa_roles_by_tx = {}
    for ev in split_agg_events or ():
        if ev["account"] == acc_id:
            sa_roles_by_tx.setdefault(ev["tx_idx"], set()).add(ev["kind"])
    cy_items = []
    cy_tx_set = set()
    for ev in cycle_events or ():
        if acc_id == ev["initiator"]:
            cy_items.append(("initiator", ev))
            cy_tx_set.update(ev["tx_indices"])
        elif acc_id in ev["participants"]:
            cy_items.append(("participant", ev))
            cy_tx_set.update(ev["tx_indices"])

    transit_roles_map = {}
    for i, j in pairs or ():
        if i in clean_df.index and j in clean_df.index:
            a = clean_df.at[i, "sender_account"]
            b = clean_df.at[i, "receiver_account"]
            c = clean_df.at[j, "receiver_account"]
            if a == acc_id:
                transit_roles_map.setdefault(i, set()).add("initiator")
            if b == acc_id:
                transit_roles_map.setdefault(i, set()).add("middle")
                transit_roles_map.setdefault(j, set()).add("middle")
            if c == acc_id:
                transit_roles_map.setdefault(j, set()).add("terminal")

    kept_codes = set()
    excluded_codes = set()
    role_flags = {k: set() for k in analysis.RULES}
    acc_transit_codes = set()
    acc_sa_codes = set()
    acc_cycle_pts = set()
    seen_tx = set()

    for tx_idx, row in related.iterrows():
        tx_id = row["transaction_id"]
        if tx_id in seen_tx:
            continue
        seen_tx.add(tx_id)
        is_sender = row["sender_account"] == acc_id
        is_receiver = row["receiver_account"] == acc_id
        side = "обе стороны" if (is_sender and is_receiver) else ("отправитель" if is_sender else "получатель")
        raw_names = [x for x in str(row["rules"]).split("; ") if x]
        raw_codes = [analysis.RULE_NAME_TO_CODE[n] for n in raw_names if n in analysis.RULE_NAME_TO_CODE]
        tx_sa = sa_roles_by_tx.get(tx_idx, set())
        tx_cy = tx_idx in cy_tx_set

        tx_kept = []
        for code in raw_codes:
            if code in analysis.SENDER_ONLY_RULES and not is_sender:
                excluded_codes.add(code)
                continue
            if code in analysis.RECEIVER_ONLY_RULES and not is_receiver:
                excluded_codes.add(code)
                continue
            if code == "split_agg" and not tx_sa:
                excluded_codes.add(code)
                continue
            if code == "cycle" and not tx_cy:
                excluded_codes.add(code)
                continue
            tx_kept.append(code)
            kept_codes.add(code)
            role_flags[code].add(side)

        if "transit" in tx_kept:
            tr = transit_roles_map.get(tx_idx, set())
            if not tr:
                if is_sender and not is_receiver:
                    tr = {"initiator"}
                elif is_receiver and not is_sender:
                    tr = {"terminal"}
            acc_transit_codes.update(tr)
        if tx_sa:
            acc_sa_codes.update(tx_sa)
        if "cycle" in tx_kept:
            acc_cycle_pts.add(analysis.CYCLE_WITH_TRANSIT_POINTS if "transit" in tx_kept else analysis.RULES["cycle"][1])

    transit_role_labels = []
    if "middle" in acc_transit_codes:
        transit_role_labels.append("промежуточный узел транзита")
    if "initiator" in acc_transit_codes:
        transit_role_labels.append("инициатор транзита")
    if "terminal" in acc_transit_codes:
        transit_role_labels.append("конечный получатель транзита")

    items = []
    for k in analysis.RULES:
        if k not in kept_codes:
            continue
        name, pts, _ = analysis.RULES[k]
        sides = sorted(role_flags[k])
        if k == "transit" and transit_role_labels:
            if acc_transit_codes == {"terminal"}:
                detail = "конечный получатель транзитной цепочки (дальнейшую пересылку не выполнял)"
            else:
                detail = ", ".join(transit_role_labels)
            items.append({"kind": "rule", "title": f"{name} (+{pts})", "detail": detail})
        elif k == "cycle":
            pts_label = "/".join(f"+{p}" for p in sorted(acc_cycle_pts, reverse=True)) or f"+{pts}"
            cy_role_text = str(info.get("cycle_role", "") or "участник цикла").lower().replace("; ", ", ")
            if cy_items:
                _, first_ev = cy_items[0]
                pct = first_ev["retention"] * 100
                extra_cnt = f" (всего циклов: {len(cy_items)})" if len(cy_items) > 1 else ""
                detail = (
                    f"{cy_role_text} замкнутого маршрута {first_ev['route']} "
                    f"за {first_ev['total_min']:.1f} мин, сохранение {pct:.1f}% суммы{extra_cnt}"
                )
            else:
                detail = cy_role_text
            items.append({"kind": "rule", "title": f"{name} ({pts_label})", "detail": detail})
        elif k == "split_agg":
            sa_parts = []
            if "agg" in acc_sa_codes:
                sa_parts.append("сбор средств и последующий вывод (N → 1 → 1)")
            if "split" in acc_sa_codes:
                sa_parts.append("разделение крупного входящего перевода (1 → N)")
            items.append({"kind": "rule", "title": f"{name} (+{pts})", "detail": ", ".join(sa_parts) or ", ".join(sides)})
        elif k == "structuring":
            nt_list = [
                ev["near_threshold"]
                for ev in (structuring_events or ())
                if ev.get("sender_account") == acc_id and ev.get("near_threshold")
            ]
            detail = "исходящая серия похожих переводов этого счёта"
            if nt_list:
                nt_texts = [analysis._format_near_threshold_text(nt, capitalize=False) for nt in nt_list]
                detail += f" ({' / '.join(nt_texts)})"
            items.append({"kind": "rule", "title": f"{name} (+{pts})", "detail": detail})
        elif k in analysis.SENDER_ONLY_RULES:
            items.append({"kind": "rule", "title": f"{name} (+{pts})", "detail": "признак исходящих операций этого счёта"})
        elif k in analysis.RECEIVER_ONLY_RULES:
            items.append({"kind": "rule", "title": f"{name} (+{pts})", "detail": "признак входящих операций этого счёта"})
        elif k == "large":
            if sides == ["получатель"]:
                detail = "получена крупная сумма (входящая операция)"
            elif sides == ["отправитель"]:
                detail = "отправлена крупная сумма (исходящая операция)"
            else:
                detail = f"крупная сумма ({', '.join(sides)})"
            items.append({"kind": "rule", "title": f"{name} (+{pts})", "detail": detail})
        elif k == "night":
            if sides == ["получатель"]:
                detail = "входящая операция в ночное время (00:00–05:59)"
            elif sides == ["отправитель"]:
                detail = "исходящая операция в ночное время (00:00–05:59)"
            else:
                detail = f"операция в ночное время ({', '.join(sides)})"
            items.append({"kind": "rule", "title": f"{name} (+{pts})", "detail": detail})
        else:
            items.append({"kind": "rule", "title": f"{name} (+{pts})", "detail": ", ".join(sides)})

    excluded_names = [analysis.RULES[k][0] for k in analysis.RULES if k in excluded_codes and k not in kept_codes]
    if excluded_names:
        items.append({
            "kind": "excluded",
            "title": "Не учтены признаки контрагентов:",
            "detail": ", ".join(excluded_names),
        })
    return items


def format_account_label(row):
    acc_id = row["account"]
    score = row["risk_score"] if "risk_score" in row.index else None
    lvl = row["risk_level"] if "risk_level" in row.index else None
    if pd.notna(score) and pd.notna(lvl) and str(lvl).strip():
        return f"{acc_id} — {int(score)} / 100 · {lvl} риск"
    return str(acc_id)


def rules_page():
    n_rules = len(analysis.RULES)
    ui.page_header(
        "Методология",
        "Правила обнаружения аномалий",
        f"Прозрачная скоринговая модель: каждая операция проверяется {n_rules} правилами, баллы суммируются (максимум 100).",
        pill=f"Активных правил: {n_rules}",
    )
    ui.pipeline_strip([
        ("01", "Проверка CSV", "Колонки, кодировка, суммы и даты"),
        ("02", f"Правила анализа ({n_rules})", "Оценка каждой операции и ролей"),
        ("03", "Risk Score", "Сумма баллов правил, не выше 100"),
        ("04", "Уровень риска", "0–29 Низкий · 30–59 Средний · 60+"),
    ])
    ui.kpis([
        ("Низкий риск", "0 – 29", graph.COLORS["Низкий"], "Стандартный профиль операции"),
        ("Средний риск", "30 – 59", graph.COLORS["Средний"], "Подозрительная — требует проверки"),
        ("Высокий риск", "60 – 100", graph.COLORS["Высокий"], "Приоритетный разбор аналитиком"),
    ], columns_class="tl-kpi-grid-3")
    ui.section_head("Каталог правил", "Включаются при анализе каждого CSV")
    cols = st.columns(2)
    for n, (code, (name, points, text)) in enumerate(analysis.RULES.items()):
        extra = ui.RULE_DETAILS.get(code, {})
        with cols[n % 2]:
            ui.rule_card(
                name, points, text,
                condition=extra.get("condition"),
                analyst_note=extra.get("analyst_note"),
            )
    st.caption(
        "Подозрительной считается операция от 30 баллов. Повышенный Risk Score — это повод для проверки аналитиком, "
        "а не автоматическое доказательство мошенничества."
    )
    st.info(
        "**Ограничения и возможные ложные срабатывания.** "
        "Система не имеет подтверждённой разметки (ground truth) и не может гарантировать точность обнаружения. "
        "Например, крупный перевод при покупке автомобиля может выглядеть подозрительно, хотя операция законна. "
        "Признаки города и канала используются только для отображения и не участвуют в расчёте баллов; "
        "возраст счёта учитывается только вместе с суммой ≥ P75 (максимум +20 баллов). "
        "Все решения принимает человек (Human-in-the-Loop)."
    )


# Если CSV загружен — разбираем один раз и всегда показываем кнопку экспорта в sidebar (включая страницу «Правила»)
loaded = None
load_error = None
if file is not None:
    try:
        loaded = run(file.getvalue(), window)
    except ValueError as e:
        load_error = str(e)
    except Exception as e:
        load_error = f"Не удалось обработать файл: {e}"

if loaded is not None:
    out, clean, pairs, split_agg_events, cycle_events, accounts, ts_warnings = loaded
    ui.sidebar_label("Экспорт")
    st.sidebar.download_button(
        f"Скачать results.csv ({len(out)} строк)",
        analysis.to_csv(out),
        "results.csv",
        "text/csv",
    )
    st.sidebar.caption(f"{file.name} · {len(out)} × {len(out.columns)}")
    review_badge = st.sidebar.empty()
    def _update_review_badge():
        if st.session_state["review_txs"] or st.session_state["review_accounts"]:
            review_badge.caption(
                f"На проверке: {len(st.session_state['review_txs'])} опер. · "
                f"{len(st.session_state['review_accounts'])} сч."
            )
        else:
            review_badge.empty()
    _update_review_badge()

if page == "Правила":
    rules_page()
    st.stop()

if file is None:
    ui.page_header(
        "TRACE Lite",
        page,
        "Система анализа финансовых транзакций и выявления подозрительных операций.",
        pill="Ожидание CSV",
    )
    ui.empty_state(analysis.REQUIRED, rules_count=len(analysis.RULES))
    st.stop()

if load_error is not None:
    ui.page_header("Ошибка загрузки", page, "Не удалось проанализировать загруженный файл.")
    st.error(load_error)
    st.stop()

bad = out[out["data_error"] != ""]
if clean.empty:
    ui.page_header("Ошибка данных", page, "Проверьте содержимое CSV-файла.")
    st.error("Нет ни одной корректной транзакции. Проверьте даты, суммы и ID.")
    if len(bad):
        with st.expander("Показать проблемные строки"):
            st.dataframe(bad, hide_index=True, width="stretch")
    st.stop()


def show_warnings():
    for w in ts_warnings:
        st.warning(w)
    if len(bad):
        st.warning(f"Некорректных строк: {len(bad)}. Они не участвуют в анализе, но сохраняются в экспорте.")
        with st.expander("Показать проблемные строки"):
            st.dataframe(bad, hide_index=True, width="stretch")


date_range = f"{clean['timestamp'].min():%Y-%m-%d} — {clean['timestamp'].max():%Y-%m-%d}"

if page == "Dashboard":
    flagged_cnt = int((clean["risk_score"] >= 30).sum())
    high_cnt = int((clean["risk_score"] >= 60).sum())
    flagged_pct = (flagged_cnt / len(clean)) * 100 if len(clean) else 0.0

    ui.page_header(
        "Обзор портфеля",
        "Dashboard",
        "Ключевые показатели риска, динамика транзакций и последние подозрительные операции.",
        pill=f"Анализ завершён · {flagged_cnt} к проверке",
    )
    ui.status_strip(file.name, len(out), len(clean), len(bad), date_range, window)
    show_warnings()

    ui.kpis([
        ("Транзакций в файле", f"{len(out):,}".replace(",", " "), ui.ACCENT, f"Корректных в анализе: {len(clean)}"),
        ("Уникальных счетов", f"{len(accounts):,}".replace(",", " "), "#60A5FA", f"Высокого риска: {int((accounts['risk_level'] == 'Высокий').sum())}"),
        ("Подозрительных операций", f"{flagged_cnt}", graph.COLORS["Высокий"], f"{flagged_pct:.1f}% от выборки · высоких: {high_cnt}"),
        ("Средний Risk Score", f"{clean['risk_score'].mean():.1f}", graph.COLORS["Средний"], f"Максимум: {int(clean['risk_score'].max())} / 100"),
    ])

    left, right = st.columns([1.85, 1.15])
    with left:
        daily = clean.groupby(clean["timestamp"].dt.date).size().reset_index(name="Операций")
        fig_daily = go.Figure(go.Scatter(
            x=daily["timestamp"], y=daily["Операций"],
            mode="lines+markers",
            line=dict(color=ui.ACCENT, width=2.4),
            marker=dict(size=5, color=ui.ACCENT),
            fill="tozeroy",
            fillcolor="rgba(77, 163, 255, 0.13)",
            hovertemplate="<b>%{x}</b><br>Операций: %{y}<extra></extra>",
        ))
        fig_daily.update_layout(title="Динамика по дням", xaxis_title=None, yaxis_title="Операций")
        ui.chart(fig_daily, height=320)
    with right:
        counts = clean["risk_level"].value_counts().reindex(list(graph.COLORS), fill_value=0).reset_index()
        counts.columns = ["risk_level", "count"]
        counts["share"] = (counts["count"] / len(clean) * 100).map(lambda x: f"{x:.1f}%")
        fig_risk = px.bar(
            counts, x="risk_level", y="count", color="risk_level",
            color_discrete_map=graph.COLORS, text="count",
            title="Уровни риска",
            labels={"risk_level": "Уровень", "count": "Операций"},
        )
        fig_risk.update_traces(textposition="outside", cliponaxis=False, marker_line_width=0)
        fig_risk.update_layout(showlegend=False, xaxis_title=None, yaxis_title="Операций")
        fig_risk.update_yaxes(range=[0, max(counts["count"].max() * 1.22, 1)])
        ui.chart(fig_risk, height=320)

    hours_series = clean.groupby(clean["timestamp"].dt.hour).size().reindex(range(24), fill_value=0)
    hour_colors = [graph.COLORS["Средний"] if h < 6 else ui.ACCENT for h in range(24)]
    fig_hours = go.Figure(go.Bar(
        x=list(range(24)), y=hours_series.values,
        marker_color=hour_colors,
        hovertemplate="Час %{x:02d}:00<br>Операций: %{y}<extra></extra>",
    ))
    fig_hours.update_layout(
        title="Активность по часам (жёлтым: 00:00–05:59)",
        xaxis_title="Час суток", yaxis_title="Операций",
    )
    fig_hours.update_xaxes(dtick=2)
    ui.chart(fig_hours, height=270)

    ui.section_head("Недавние подозрительные операции", "Risk Score ≥ 30 · последние 10")
    recent_flagged = clean[clean["risk_score"] >= 30].sort_values(["timestamp", "risk_score"], ascending=[False, False]).head(10)
    if len(recent_flagged):
        cols_recent = ["transaction_id", "timestamp", "sender_account", "receiver_account", "amount", "risk_score", "risk_level", "rules"]
        ui.table(recent_flagged, cols_recent, height=310)
    else:
        st.info("Подозрительных операций (Risk Score ≥ 30) не найдено.")

elif page == "Транзакции":
    ui.page_header(
        "Журнал операций",
        "Транзакции",
        "Фильтрация по уровню риска, поиск по ID или счёту и детальный разбор сработавших правил.",
        pill=f"{len(clean)} корректных строк",
    )
    show_warnings()

    a, b, c = st.columns([1.4, 1.4, 1.0])
    levels = a.multiselect("Уровень риска", list(graph.COLORS), key="tx_levels")
    query = b.text_input("Поиск по Transaction ID или счёту", placeholder="Например: T000554 или ACC0127").strip()
    min_score = c.slider("Мин. Risk Score", 0, 100, 0, 5)

    view = clean[clean["risk_level"].isin(levels) & (clean["risk_score"] >= min_score)]
    if query:
        view = view[view[analysis.TEXT].apply(lambda col: col.str.contains(query, case=False, regex=False)).any(axis=1)]
    view = view.sort_values(["risk_score", "timestamp"], ascending=[False, False])

    ui.section_head("Результаты выборки", f"Найдено: {len(view)} из {len(clean)}")
    base_cols = ["transaction_id", "timestamp", "sender_account", "receiver_account", "amount", "risk_score", "risk_level", "rules"]
    ui.table(view, base_cols, height=360)
    with st.expander("Показать все колонки"):
        st.dataframe(view, hide_index=True, width="stretch")

    if len(view):
        ui.section_head("Разбор выбранной операции", "Детализация Risk Score и причин")
        view_tx_ids = view["transaction_id"].tolist()
        if st.session_state.get("tx_selectbox") not in view_tx_ids:
            st.session_state["tx_selectbox"] = view_tx_ids[0]
        chosen = st.selectbox(
            "Разбор операции",
            view_tx_ids,
            label_visibility="collapsed",
            key="tx_selectbox",
        )
        r = view[view["transaction_id"] == chosen].iloc[0]
        s_acc = str(r["sender_account"])
        r_acc = str(r["receiver_account"])
        r_lvl = str(r["risk_level"])
        meta = [
            ("Отправитель", s_acc),
            ("Получатель", r_acc),
            ("Сумма", f"{r['amount']:,.0f}"),
            ("Дата и время", f"{r['timestamp']:%Y-%m-%d %H:%M}"),
        ]
        if "channel" in r.index and pd.notna(r["channel"]) and str(r["channel"]).strip():
            meta.append(("Канал", str(r["channel"])))
        if "city" in r.index and pd.notna(r["city"]) and str(r["city"]).strip():
            meta.append(("Город", str(r["city"])))
        left, right = st.columns([1.05, 1.95])
        with left:
            ui.score_card(chosen, int(r["risk_score"]), r["risk_level"],
                          f"{s_acc} → {r_acc}", meta=meta)
            st.button(
                f"Отправитель ({s_acc})",
                key="tx_open_sender",
                use_container_width=True,
                on_click=_queue_nav,
                kwargs={"target_page": "Счета", "target_account": s_acc, "source_tx_id": chosen, "source_tx_level": r_lvl},
            )
            st.button(
                f"Получатель ({r_acc})",
                key="tx_open_receiver",
                use_container_width=True,
                on_click=_queue_nav,
                kwargs={"target_page": "Счета", "target_account": r_acc, "source_tx_id": chosen, "source_tx_level": r_lvl},
            )
            if s_acc == r_acc:
                st.button(
                    f"Показать в графе: {s_acc}",
                    key="tx_graph_sender",
                    use_container_width=True,
                    on_click=_queue_nav,
                    kwargs={"target_page": "Граф связей", "target_account": s_acc, "source_tx_id": chosen, "source_tx_level": r_lvl},
                )
            else:
                st.button(
                    f"Показать в графе: {s_acc} (отправитель)",
                    key="tx_graph_sender",
                    use_container_width=True,
                    on_click=_queue_nav,
                    kwargs={"target_page": "Граф связей", "target_account": s_acc, "source_tx_id": chosen, "source_tx_level": r_lvl},
                )
                st.button(
                    f"Показать в графе: {r_acc} (получатель)",
                    key="tx_graph_receiver",
                    use_container_width=True,
                    on_click=_queue_nav,
                    kwargs={"target_page": "Граф связей", "target_account": r_acc, "source_tx_id": chosen, "source_tx_level": r_lvl},
                )
            tx_marked = st.checkbox(
                "Отметить операцию для проверки аналитиком",
                value=chosen in st.session_state["review_txs"],
                key=f"rev_tx_{chosen}",
            )
            if tx_marked:
                st.session_state["review_txs"].add(chosen)
                st.caption("Отмечено для ручной проверки. Автоматических решений система не принимает.")
            else:
                st.session_state["review_txs"].discard(chosen)
            _update_review_badge()
        with right:
            names = [n for n in r["rules"].split("; ") if n]
            if names:
                for reason, name in zip(r["reasons"].split("; +"), r["rules"].split("; ")):
                    if name:
                        cleaned = reason.lstrip("+")
                        points, text = cleaned.split(": ", 1) if ": " in cleaned else ("", cleaned)
                        ui.rule_card(name, points, text)
            else:
                ui.html('<div class="tl-card"><div class="tl-rule-title">Правила не сработали</div>'
                        '<div class="tl-rule-desc">Операция соответствует стандартному профилю (0 баллов).</div></div>')
    else:
        st.info("Нет операций по этим фильтрам. Измените уровень риска, минимальный балл или поисковый запрос.")

elif page == "Счета":
    ui.page_header(
        "Оценка контрагентов",
        "Счета",
        "Риск счёта: 60% максимального риска его операций и 40% среднего по пяти самым рискованным (входящие и исходящие).",
        pill=f"{len(accounts)} уникальных счетов",
    )
    show_warnings()

    ui.kpis([
        ("Высокий риск счетов", int((accounts["risk_level"] == "Высокий").sum()), graph.COLORS["Высокий"], "Risk Score 60–100"),
        ("Средний риск счетов", int((accounts["risk_level"] == "Средний").sum()), graph.COLORS["Средний"], "Risk Score 30–59"),
        ("Низкий риск счетов", int((accounts["risk_level"] == "Низкий").sum()), graph.COLORS["Низкий"], "Risk Score 0–29"),
    ], columns_class="tl-kpi-grid-3")

    # Дополнительная сводка вх/исх только для отображения (не изменяет analysis.account_risk)
    in_stats = clean.groupby("receiver_account")["amount"].agg(in_count="count", in_sum="sum")
    out_stats = clean.groupby("sender_account")["amount"].agg(out_count="count", out_sum="sum")
    acc_view = accounts.merge(in_stats, left_on="account", right_index=True, how="left")
    acc_view = acc_view.merge(out_stats, left_on="account", right_index=True, how="left")
    acc_view[["in_count", "out_count"]] = acc_view[["in_count", "out_count"]].fillna(0).astype(int)
    acc_view[["in_sum", "out_sum"]] = acc_view[["in_sum", "out_sum"]].fillna(0.0)
    acc_view["turnover"] = acc_view["in_sum"] + acc_view["out_sum"]

    acc_ctrl_q, acc_ctrl_s = st.columns([1.2, 1.8])
    acc_query = acc_ctrl_q.text_input(
        "Поиск по ID счёта",
        placeholder="Например: ACC0071 или 018",
        key="accounts_search",
    ).strip()

    filtered_acc_view = acc_view
    if acc_query:
        filtered_acc_view = acc_view[
            acc_view["account"].astype(str).str.contains(acc_query, case=False, regex=False)
        ]

    acc_options = filtered_acc_view["account"].tolist()
    acc_labels = {row["account"]: format_account_label(row) for _, row in filtered_acc_view.iterrows()}

    ui.section_head(
        "Реестр счетов",
        f"Показано: {len(filtered_acc_view)} из {len(acc_view)}" if acc_query else "Отсортировано по Risk Score счёта (с учётом роли)",
    )
    ui.table(
        filtered_acc_view,
        ["account", "risk_score", "risk_level", "cycle_role", "transit_role", "operations", "flagged", "in_count", "out_count", "turnover", "rules"],
        height=360,
    )

    ui.section_head("Карточка счёта", "Потоки, причины риска и история операций")
    if not acc_options:
        acc_ctrl_s.selectbox("Разбор счёта", options=["— Нет совпадений —"], disabled=True)
        st.info(
            f"По запросу «{acc_query}» счета не найдены. "
            "Проверьте ID или очистите поле поиска, чтобы увидеть все доступные счета."
        )
        st.stop()

    if st.session_state.get("accounts_selectbox") not in acc_options:
        st.session_state["accounts_selectbox"] = acc_options[0]
    chosen = acc_ctrl_s.selectbox(
        "Разбор счёта",
        options=acc_options,
        format_func=lambda acc_id: acc_labels.get(acc_id, str(acc_id)),
        key="accounts_selectbox",
    )
    info = filtered_acc_view[filtered_acc_view["account"] == chosen].iloc[0]
    incoming = clean[clean["receiver_account"] == chosen]
    outgoing = clean[clean["sender_account"] == chosen]

    card_meta = [("Всего операций", int(info["operations"])), ("Подозрительных", int(info["flagged"]))]
    if "tx_max_score" in info.index and int(info["tx_max_score"]) != int(info["risk_score"]):
        card_meta.append(("Макс. риск операции", f"{int(info['tx_max_score'])} / 100"))
    card_sub = "Оценка учитывает только признаки, относящиеся к роли этого счёта. Это индикатор для проверки, а не вывод о виновности владельца."
    if info["cycle_role"]:
        card_sub = f"Роль в циклах: {info['cycle_role'].replace('; ', ', ')}. " + card_sub
    if info["transit_role"]:
        card_sub = f"Роль в транзитных цепочках: {info['transit_role'].replace('; ', ', ')}. " + card_sub

    c1, c2, c3 = st.columns([1.2, 0.9, 0.9])
    with c1:
        ui.score_card(
            chosen, int(info["risk_score"]), info["risk_level"],
            card_sub,
            meta=card_meta,
        )
        acc_marked = st.checkbox(
            "Отметить счёт для проверки аналитиком",
            value=chosen in st.session_state["review_accounts"],
            key=f"rev_acc_{chosen}",
        )
        if acc_marked:
            st.session_state["review_accounts"].add(chosen)
            st.caption("Отмечено для ручной проверки. Автоматических блокировок нет.")
        else:
            st.session_state["review_accounts"].discard(chosen)
        _update_review_badge()
        st.button(
            f"Показать в графе: {chosen}",
            key="acc_open_graph",
            use_container_width=True,
            on_click=_queue_nav,
            kwargs={"target_page": "Граф связей", "target_account": chosen},
        )
        last_tx_id = st.session_state.get("last_tx_id")
        if last_tx_id and last_tx_id in clean["transaction_id"].values:
            st.button(
                f"← Вернуться к транзакциям ({last_tx_id})",
                key="acc_back_tx",
                use_container_width=True,
                on_click=_queue_nav,
                kwargs={"target_page": "Транзакции", "source_tx_id": last_tx_id, "restore_tx": True},
            )
    with c2:
        ui.flow_card("Входящие переводы", int(len(incoming)), float(incoming["amount"].sum()), int(incoming["sender_account"].nunique()), graph.COLORS["Низкий"])
    with c3:
        ui.flow_card("Исходящие переводы", int(len(outgoing)), float(outgoing["amount"].sum()), int(outgoing["receiver_account"].nunique()), ui.ACCENT)

    names = [x for x in info["rules"].split("; ") if x]
    st_events = None
    if analysis.RULES["structuring"][0] in names:
        _, st_events = analysis.find_structuring_with_details(clean)
    expl_items = build_account_explanation_items(chosen, info, clean, pairs, split_agg_events, cycle_events, structuring_events=st_events)
    if names:
        ui.section_head("Объяснение риска счёта", "Только признаки, относящиеся к стороне этого счёта")
        ui.explanation_list(expl_items)
        rcols = st.columns(2)
        shown_idx = 0
        for name, points, text in analysis.RULES.values():
            if name in names:
                with rcols[shown_idx % 2]:
                    ui.rule_card(name, points, text)
                shown_idx += 1
    else:
        ui.html('<div class="tl-card"><div class="tl-rule-title">Причины риска счёта отсутствуют</div>'
                '<div class="tl-rule-desc">По роли этого счёта в операциях ни одно правило не сработало.</div></div>')
        if expl_items:
            ui.explanation_list(expl_items)

    ui.section_head("Связанные транзакции", f"Входящие и исходящие счёта {chosen}")
    st.caption("Баллы и причины в таблице ниже относятся к самим транзакциям и могут включать признаки контрагента (например, возраст отправителя или всплеск на другом счёте).")
    related = clean[(clean["sender_account"] == chosen) | (clean["receiver_account"] == chosen)]
    ui.table(
        related.sort_values("risk_score", ascending=False),
        ["transaction_id", "timestamp", "sender_account", "receiver_account", "amount", "risk_score", "risk_level", "rules"],
        height=320,
    )

elif page == "Граф связей":
    ui.page_header(
        "Сетевой анализ",
        "Граф связей",
        "Направленные денежные переводы, выделение транзитных маршрутов и исследование окрестности выбранного счёта.",
        pill=f"Окно транзита: {window} мин",
    )
    show_warnings()

    full = graph.build(clean)
    ctrl_q, ctrl_a, ctrl_b = st.columns([1.2, 1.8, 1.0])
    graph_query = ctrl_q.text_input(
        "Поиск по ID счёта",
        placeholder="Например: ACC0127 или 006",
        key="graph_search",
    ).strip()

    matched_accounts = accounts
    if graph_query:
        matched_accounts = accounts[
            accounts["account"].astype(str).str.contains(graph_query, case=False, regex=False)
        ]

    account_labels = {row["account"]: format_account_label(row) for _, row in matched_accounts.iterrows()}

    account_options = matched_accounts["account"].tolist()
    depth = ctrl_b.slider("Глубина связей", 1, 3, 1)

    if not account_options:
        ctrl_a.selectbox(
            "Счёт для исследования",
            options=["— Нет совпадений —"],
            disabled=True,
        )
        st.info(
            f"По запросу «{graph_query}» счета не найдены. "
            "Проверьте ID или очистите поле поиска, чтобы увидеть все доступные счета."
        )
        st.stop()

    if st.session_state.get("graph_selectbox") not in account_options:
        st.session_state["graph_selectbox"] = account_options[0]
    account = ctrl_a.selectbox(
        "Счёт для исследования",
        options=account_options,
        format_func=lambda acc_id: account_labels.get(acc_id, str(acc_id)),
        key="graph_selectbox",
    )
    if graph_query:
        st.caption(f"Найдено счетов по запросу «{graph_query}»: {len(account_options)} из {len(accounts)}")
    last_tx_id = st.session_state.get("last_tx_id")
    if last_tx_id and last_tx_id in clean["transaction_id"].values:
        st.button(
            f"← Вернуться к транзакциям ({last_tx_id})",
            key="graph_back_tx",
            on_click=_queue_nav,
            kwargs={"target_page": "Транзакции", "source_tx_id": last_tx_id, "restore_tx": True},
        )

    sub = nx.ego_graph(full, account, radius=depth, undirected=True)
    ids = clean["transaction_id"]
    sender, receiver = clean["sender_account"], clean["receiver_account"]
    edges = {(sender.loc[i], receiver.loc[i]) for pair in pairs for i in pair}
    cycle_edges = {(a, b) for ev in cycle_events for a, b in zip(ev["accounts"][:-1], ev["accounts"][1:])}
    edge_mode = st.radio(
        "Отображение связей",
        ["Все связи", "Основные связи"],
        index=1 if depth == 3 else 0,
        horizontal=True,
        key=f"graph_edge_mode_d{depth}",
    )
    main_only = (edge_mode == "Основные связи")
    display_sub = graph.filter_main_edges(sub, account, edges, cycle_edges=cycle_edges) if main_only else sub
    shown, truncated = graph.trim(display_sub, accounts, account, edges, cycle_edges=cycle_edges)

    acc_info = accounts[accounts["account"] == account].iloc[0]
    chains = [
        {
            "Маршрут": f"{sender.loc[i]} → {receiver.loc[i]} → {receiver.loc[j]}",
            "Операции": f"{ids.loc[i]} → {ids.loc[j]}",
            "Получено": clean["amount"].loc[i],
            "Отправлено": clean["amount"].loc[j],
            "Минут": round((clean["timestamp"].loc[j] - clean["timestamp"].loc[i]).total_seconds() / 60, 1),
        }
        for i, j in pairs
        if account in (sender.loc[i], receiver.loc[i], receiver.loc[j])
    ]
    acc_cycles = [
        {
            "Маршрут": ev["route"],
            "Операции": " → ".join(ev["tx_ids"]),
            "Длительность, мин": ev["total_min"],
            "Сохранение суммы": f"{ev['retention'] * 100:.1f}%",
            "Роль счёта": "Инициатор" if account == ev["initiator"] else "Участник",
        }
        for ev in cycle_events
        if account == ev["initiator"] or account in ev["participants"]
    ]

    ui.kpis([
        ("Выбранный счёт", account, graph.COLORS[acc_info["risk_level"]], f"Risk Score: {int(acc_info['risk_score'])} / 100 ({acc_info['risk_level']})"),
        ("Узлов в окрестности", len(shown), ui.ACCENT, f"В модели: {len(sub)} при глубине {depth}"),
        ("Связей на графе", shown.number_of_edges(), "#60A5FA", f"В модели: {sub.number_of_edges()} направленных рёбер"),
        ("Транзит / циклы", f"{len(chains)} / {len(acc_cycles)}", graph.EDGE_STYLES["cycle"][0] if acc_cycles else graph.EDGE_STYLES["transit"][0], f"Окно транзита: {window} мин"),
    ])

    if truncated:
        st.warning(
            f"Подграф слишком большой ({len(display_sub)} счетов, {display_sub.number_of_edges()} связей): "
            f"показаны {len(shown)} счетов и {shown.number_of_edges()} наиболее значимых связей. "
            "Уменьшите глубину или включите «Основные связи»."
        )
    elif main_only and sub.number_of_edges() > shown.number_of_edges():
        st.info(
            f"Режим «Основные связи»: показаны {shown.number_of_edges()} из {sub.number_of_edges()} связей "
            "(циклические, транзитные, высокий риск ≥ 60 и прямые связи выбранного счёта). "
            "Исходные данные не изменены — переключите на «Все связи», чтобы увидеть полный граф."
        )
    elif len(sub) > 120:
        st.warning(f"В окрестности {len(sub)} счетов: переключите на «Основные связи» или уменьшите глубину для читаемости.")

    ui.graph_legend()
    st.caption(
        "Стрелка показывает направление перевода. Розовая связь — циклический маршрут, фиолетовая — транзитная цепочка, "
        "обычные связи приглушены. ID счетов и детали отображаются при наведении курсора (hover)."
    )
    st.plotly_chart(
        graph.figure(shown, accounts, account, edges, cycle_edges=cycle_edges, main_only=False),
        theme=None,
        width="stretch",
    )

    ui.section_head("Транзитные цепочки этого счёта", f"Найдено: {len(chains)}")
    if chains:
        st.dataframe(
            chains,
            hide_index=True,
            width="stretch",
            height=min(320, max(78, 40 + 35 * len(chains))),
            column_config={
                "Маршрут": st.column_config.TextColumn("Маршрут", width="medium"),
                "Операции": st.column_config.TextColumn("Операции", width="small"),
                "Получено": st.column_config.NumberColumn("Получено", format="localized", width="small"),
                "Отправлено": st.column_config.NumberColumn("Отправлено", format="localized", width="small"),
                "Минут": st.column_config.NumberColumn("Минут", format="%.1f", width="small"),
            },
        )
    else:
        st.info("При выбранном окне транзитных цепочек не найдено.")

    ui.section_head("Циклические маршруты этого счёта", f"Найдено: {len(acc_cycles)}")
    if acc_cycles:
        st.dataframe(
            acc_cycles,
            hide_index=True,
            width="stretch",
            height=min(320, max(78, 40 + 35 * len(acc_cycles))),
            column_config={
                "Маршрут": st.column_config.TextColumn("Маршрут", width=370),
                "Операции": st.column_config.TextColumn("Операции", width=360),
                "Длительность, мин": st.column_config.NumberColumn("Мин.", format="%.1f", width=70),
                "Сохранение суммы": st.column_config.TextColumn("Сохранение", width=110),
                "Роль счёта": st.column_config.TextColumn("Роль", width=120),
            },
        )
    else:
        st.info("Для этого счёта хронологических циклов (3–5 счетов) не найдено.")

elif page == "Сообщества":
    ui.page_header(
        "Сетевой анализ",
        "Сообщества",
        "Выявление структурно связанных групп счетов алгоритмом Louvain (NetworkX). Не влияет на расчёт Risk Score и существующие правила.",
        pill="Алгоритм: Louvain",
    )
    show_warnings()
    st.info(
        "**Как интерпретировать результат:** принадлежность к одному сообществу означает "
        "**структурную близость в графе** (более плотные взаимные переводы между участниками), "
        "**а не доказательство подозрительной деятельности** или связи между реальными владельцами счетов."
    )

    full = graph.build(clean)
    comm_res = graph.detect_communities(full)
    if comm_res["status"] != "ok":
        st.warning(comm_res["message"])
        st.stop()

    comms = comm_res["communities"]
    largest = max(c["accounts_count"] for c in comms) if comms else 0
    ui.kpis([
        ("Найдено сообществ", len(comms), ui.ACCENT, "Метод Louvain (без учёта Risk Score)"),
        ("Счетов в графе", full.number_of_nodes(), "#60A5FA", f"Направленных связей: {full.number_of_edges()}"),
        ("Крупнейшее сообщество", largest, graph.COLORS["Средний"], f"ID: {comms[0]['community_id']} ({largest} счетов)"),
        ("Модулярность", f"{comm_res['modularity']:.3f}", graph.COLORS["Низкий"], "Структурная выраженность групп"),
    ])

    comm_by_id = {c["community_id"]: c for c in comms}
    ctrl_mode, ctrl_detail = st.columns([1.45, 1.55])
    view_label = ctrl_mode.radio(
        "Режим отображения",
        ["Обзор сообществ", "Выбранное сообщество", "Межсообщественные связи"],
        horizontal=True,
    )
    selected_cid = None
    highlight_acc = None
    show_inter_accounts = False
    if view_label == "Выбранное сообщество":
        view_mode = "community"
        selected_cid = ctrl_detail.selectbox(
            "Сообщество для разбора",
            options=[c["community_id"] for c in comms],
            format_func=lambda cid: (
                f"{cid} — {comm_by_id[cid]['accounts_count']} счетов · "
                f"{comm_by_id[cid]['transactions_count']} оп. внутри"
            ),
        )
        hi_choice = st.selectbox(
            "Выделить счёт в сообществе",
            options=["— Все счета сообщества —"] + comm_by_id[selected_cid]["members"],
            key=f"comm_highlight_{selected_cid}",
        )
        if hi_choice != "— Все счета сообщества —":
            highlight_acc = hi_choice
    elif view_label == "Межсообщественные связи":
        view_mode = "inter"
        with ctrl_detail:
            show_inter_accounts = st.checkbox(
                "Показать отдельные счета",
                value=False,
            )
    else:
        view_mode = "overview"

    if full.number_of_nodes() > graph.COMMUNITY_MAX_NODES and not (view_mode == "inter" and not show_inter_accounts):
        st.warning(
            f"Граф содержит {full.number_of_nodes()} счетов: на визуализации показаны "
            f"{graph.COMMUNITY_MAX_NODES} наиболее связанных узлов (таблица ниже включает все сообщества полностью)."
        )

    ui.community_legend(comms, selected_id=selected_cid)
    if view_mode == "overview":
        st.caption("Сообщества расположены отдельными группами C1–C13. Межсообщественные связи приглушены для читаемости (данные не удалены). Наведите курсор на узел или линию для деталей.")
    elif view_mode == "community":
        if highlight_acc:
            node_to_c = comm_res["node_to_community"]
            in_cnt = sum(1 for nbr in set(full.predecessors(highlight_acc)) | set(full.successors(highlight_acc)) if nbr != highlight_acc and node_to_c.get(nbr) == selected_cid)
            ext_cnt = sum(1 for nbr in set(full.predecessors(highlight_acc)) | set(full.successors(highlight_acc)) if nbr != highlight_acc and node_to_c.get(nbr) != selected_cid)
            st.caption(
                f"Выделен счёт {highlight_acc} (внутр. контактов в {selected_cid}: {in_cnt}, внеш.: {ext_cnt}). "
                "Остальные связи приглушены. ID всех счетов доступны при наведении курсора (hover)."
            )
        else:
            st.caption(
                f"Сообщество {selected_cid} выведено в центр; остальные группы приглушены. "
                "Постоянные подписи отключены, чтобы исключить наложения — ID и детали доступны при наведении курсора (hover)."
            )
    else:
        st.caption(
            "Агрегированные потоки между сообществами C1–C13 (толщина линии пропорциональна числу транзакций). "
            "Включите чекбокс выше, чтобы увидеть все индивидуальные межсообщественные связи между счетами."
            if not show_inter_accounts else
            "Показаны все индивидуальные межсообщественные связи между 205 счетами (внутрисообщественные линии приглушены)."
        )
    ui.html('<div class="tl-comm-chart-marker"></div>')
    st.plotly_chart(
        graph.community_figure(
            full,
            comm_res,
            accounts=accounts,
            selected_community=selected_cid,
            view_mode=view_mode,
            show_inter_accounts=show_inter_accounts,
            highlight_account=highlight_acc,
        ),
        theme=None,
        width="stretch",
    )
    if view_mode == "community" and highlight_acc:
        hi_tx = clean[(clean["sender_account"] == highlight_acc) | (clean["receiver_account"] == highlight_acc)].sort_values("risk_score", ascending=False)
        with st.expander(f"Операции выделенного счёта {highlight_acc} ({len(hi_tx)})", expanded=True):
            ui.table(
                hi_tx,
                ["transaction_id", "timestamp", "sender_account", "receiver_account", "amount", "risk_score", "risk_level", "rules"],
                height=260,
            )

    if view_mode == "inter":
        inter_pairs = graph.inter_community_edges(full, comm_res)
        ui.section_head("Межсообщественные связи", f"Направленных пар сообществ: {len(inter_pairs)}")
        if inter_pairs:
            inter_df = pd.DataFrame([
                {
                    "Откуда": p["source"],
                    "Куда": p["target"],
                    "Связей": p["edges"],
                    "Транзакций": p["transactions"],
                    "Оборот": p["amount"],
                }
                for p in inter_pairs
            ])
            st.dataframe(
                inter_df,
                hide_index=True,
                width="stretch",
                height=min(360, max(100, 40 + 35 * len(inter_df))),
                column_config={
                    "Откуда": st.column_config.TextColumn("Откуда", width="small"),
                    "Куда": st.column_config.TextColumn("Куда", width="small"),
                    "Связей": st.column_config.NumberColumn("Связей", width="small"),
                    "Транзакций": st.column_config.NumberColumn("Транзакций", width="small"),
                    "Оборот": st.column_config.NumberColumn("Оборот", format="localized", width="small"),
                },
            )
        else:
            st.info("Межсообщественных связей не найдено — все сообщества полностью изолированы.")

    ui.section_head("Реестр сообществ", f"Всего групп: {len(comms)}")
    def _preview_members(members, limit=4):
        if len(members) <= limit:
            return ", ".join(str(m) for m in members)
        return f"{', '.join(str(m) for m in members[:limit])}… (+{len(members) - limit})"

    comm_df = pd.DataFrame([
        {
            "ID сообщества": c["community_id"],
            "Счетов": c["accounts_count"],
            "Внутр. связей": c["edges_count"],
            "Внутр. транзакций": c["transactions_count"],
            "Внешних связей": c["external_edges"],
            "Оборот внутри": c["total_amount"],
            "Участники (превью)": _preview_members(c["members"]),
        }
        for c in comms
    ])
    st.dataframe(
        comm_df,
        hide_index=True,
        width="stretch",
        height=min(520, max(100, 40 + 35 * len(comm_df))),
        column_config={
            "ID сообщества": st.column_config.TextColumn("ID", width="small"),
            "Счетов": st.column_config.NumberColumn("Счетов", width="small"),
            "Внутр. связей": st.column_config.NumberColumn("Внутр.", width="small"),
            "Внутр. транзакций": st.column_config.NumberColumn("Опер.", width="small"),
            "Внешних связей": st.column_config.NumberColumn("Внеш.", width="small"),
            "Оборот внутри": st.column_config.NumberColumn("Оборот", format="localized", width="small"),
            "Участники (превью)": st.column_config.TextColumn("Участники", width=420),
        },
    )

    with st.expander("Раскрыть полные списки участников по всем сообществам", expanded=False):
        for c in comms:
            st.markdown(
                f"**{c['community_id']}** ({c['accounts_count']} счетов): "
                f"`{c['members_text']}`"
            )

    detail_cid = selected_cid or comms[0]["community_id"]
    detail_c = comm_by_id[detail_cid]
    with st.expander(
        f"Участники сообщества {detail_cid} ({detail_c['accounts_count']} счетов · "
        f"{detail_c['edges_count']} внутр. связей · {detail_c['transactions_count']} оп.)",
        expanded=(view_mode == "community"),
    ):
        st.caption(
            "Справочный Risk Score счёта рассчитывается отдельно основными правилами TRACE Lite и не зависит от алгоритма Louvain."
        )
        members_view = accounts[accounts["account"].isin(detail_c["members"])].sort_values("risk_score", ascending=False)
        ui.table(
            members_view,
            ["account", "risk_score", "risk_level", "operations", "flagged", "rules"],
            height=320,
        )
