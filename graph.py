"""Граф переводов: NetworkX для структуры, Plotly для отрисовки."""
import math
import networkx as nx
import plotly.graph_objects as go

COLORS = {"Низкий": "#34D399", "Средний": "#FBBF24", "Высокий": "#F87171"}
EDGE_STYLES = {
    "normal": ("#4A5D80", 1.1),
    "high": ("#F87171", 1.8),
    "transit": ("#A78BFA", 2.8),
    "cycle": ("#F472B6", 3.0),
}
MAX_NODES = 200
MAX_EDGES = 900
COMMUNITY_MAX_NODES = 300
COMMUNITY_PALETTE = (
    "#4DA3FF",  # sky blue
    "#34D399",  # emerald
    "#FBBF24",  # amber
    "#A78BFA",  # violet
    "#F472B6",  # rose
    "#22D3EE",  # cyan
    "#FB923C",  # orange
    "#818CF8",  # indigo
    "#4ADE80",  # green
    "#F87171",  # coral red
    "#2DD4BF",  # teal
    "#E879F9",  # fuchsia
    "#A3E635",  # lime
    "#93C5FD",  # light blue
    "#FCD34D",  # gold
    "#C084FC",  # purple
)


def build(clean):
    g = nx.DiGraph()
    for r in clean.itertuples():
        a, b = r.sender_account, r.receiver_account
        e = g.get_edge_data(a, b, {"count": 0, "amount": 0, "risk": 0})
        g.add_edge(a, b, count=e["count"] + 1, amount=e["amount"] + r.amount, risk=max(e["risk"], r.risk_score))
    return g


def trim(g, accounts, selected=None, transit_edges=frozenset(), cycle_edges=frozenset(), max_nodes=MAX_NODES, max_edges=MAX_EDGES):
    """Ограничивает размер подграфа, сохраняя выбранный счёт, циклы, транзит и наиболее рискованные узлы."""
    orig_nodes, orig_edges = g.number_of_nodes(), g.number_of_edges()
    if orig_nodes <= max_nodes and orig_edges <= max_edges:
        return g, False
    info = accounts.set_index("account")["risk_score"].to_dict()
    cycle_nodes = {n for e in cycle_edges for n in e}
    transit_nodes = {n for e in transit_edges for n in e}
    if selected is not None and selected in g:
        dist = nx.single_source_shortest_path_length(g.to_undirected(as_view=True), selected)
    else:
        dist = {}

    def node_priority(n):
        return (
            0 if n == selected else 1,
            0 if n in cycle_nodes else 1,
            0 if n in transit_nodes else 1,
            dist.get(n, 999),
            -float(info.get(n, 0)),
            -g.degree(n),
            str(n),
        )

    keep_nodes = sorted(g.nodes(), key=node_priority)[:max_nodes]
    sub = g.subgraph(keep_nodes).copy()
    if sub.number_of_edges() > max_edges:
        def edge_priority(item):
            a, b, d = item
            return (
                0 if (a, b) in cycle_edges else 1,
                0 if (a, b) in transit_edges else 1,
                0 if selected in (a, b) else 1,
                -float(d.get("risk", 0)),
                -float(d.get("amount", 0)),
            )

        keep_edges = sorted(sub.edges(data=True), key=edge_priority)[:max_edges]
        limited = nx.DiGraph()
        if selected is not None and selected in sub:
            limited.add_node(selected)
        for a, b, d in keep_edges:
            limited.add_edge(a, b, **d)
        sub = limited
    return sub, True


def filter_main_edges(g, selected=None, transit_edges=frozenset(), cycle_edges=frozenset(), high_risk=60):
    """Возвращает визуальный подграф только с наиболее значимыми связями (исходный граф не изменяется).

    Сохраняет все циклические и транзитные рёбра, рёбра с высоким риском (>= high_risk)
    и прямые связи выбранного счёта.
    """
    filtered = nx.DiGraph()
    if selected is not None and selected in g:
        filtered.add_node(selected)
    for a, b, d in g.edges(data=True):
        if (
            (a, b) in cycle_edges
            or (a, b) in transit_edges
            or float(d.get("risk", 0)) >= high_risk
            or (selected is not None and selected in (a, b))
        ):
            filtered.add_edge(a, b, **d)
    return filtered


def figure(
    g,
    accounts,
    selected=None,
    transit_edges=frozenset(),
    cycle_edges=frozenset(),
    max_nodes=MAX_NODES,
    max_edges=MAX_EDGES,
    main_only=False,
):
    base_g = filter_main_edges(g, selected, transit_edges, cycle_edges) if main_only else g
    g, _ = trim(base_g, accounts, selected, transit_edges, cycle_edges=cycle_edges, max_nodes=max_nodes, max_edges=max_edges)
    if g.number_of_nodes() == 0:
        return go.Figure().update_layout(
            height=600, showlegend=False, margin=dict(l=0, r=0, t=0, b=0),
            paper_bgcolor="#0F182B", plot_bgcolor="#0F182B",
            xaxis_visible=False, yaxis_visible=False,
        )

    n_nodes = len(g)
    n_edges = g.number_of_edges()
    is_dense = n_edges > 120

    if n_nodes <= 30:
        pos = nx.spring_layout(g, seed=7, k=2.8 / max(n_nodes, 1) ** 0.5, iterations=120)
    elif n_nodes <= 80:
        pos = nx.spring_layout(g, seed=7, k=2.4 / max(n_nodes, 1) ** 0.5, iterations=90)
    else:
        pos = nx.spring_layout(g, seed=7, k=3.0 / max(n_nodes, 1) ** 0.5, iterations=75)
    info = accounts.set_index("account")
    nodes = list(g)
    xs = [pos[n][0] for n in nodes]
    ys = [pos[n][1] for n in nodes]
    x_span = max(max(xs) - min(xs), 0.5)
    y_span = max(max(ys) - min(ys), 0.5)
    x_range = [min(xs) - x_span * 0.16, max(xs) + x_span * 0.16]
    y_range = [min(ys) - y_span * 0.16, max(ys) + y_span * 0.16]
    # Консервативная оценка размера области графика (учитывает и узкий экран),
    # чтобы короткий отрезок обычной стрелки не стал короче standoff и не перевернулся
    x_rng_len = x_range[1] - x_range[0]
    y_rng_len = y_range[1] - y_range[0]
    px_per_x = 460.0 / x_rng_len
    px_per_y = 540.0 / y_rng_len

    line_x = {k: [] for k in EDGE_STYLES}
    line_y = {k: [] for k in EDGE_STYLES}
    mid_x, mid_y, mid_text = [], [], []
    annotations = []

    for a, b, d in g.edges(data=True):
        in_cycle = (a, b) in cycle_edges
        chain = (a, b) in transit_edges
        is_direct = (selected is not None and selected in (a, b))
        kind = "cycle" if in_cycle else "transit" if chain else "high" if d["risk"] >= 60 else "normal"
        color, width = EDGE_STYLES[kind]
        (x0, y0), (x1, y1) = pos[a], pos[b]

        # Пакетные координаты линий (разделены None) и аннотаций со стрелками
        line_x[kind].extend([x0, x1, None])
        line_y[kind].extend([y0, y1, None])
        mid_x.append((x0 + x1) / 2)
        mid_y.append((y0 + y1) / 2)
        if kind == "normal":
            mid_text.append(
                f"<b>{a} → {b}</b><br>"
                f"Отправитель: {a}<br>"
                f"Получатель: {b}<br>"
                f"Направление: {a} → {b}<br>"
                f"Операций: {d['count']}, сумма: {d['amount']:,.0f}<br>"
                f"Макс. риск: {d['risk']}"
            )
        else:
            extra_tag = "<br>Циклический маршрут" if in_cycle else "<br>Транзитная связь" if chain else ""
            mid_text.append(
                f"<b>{a} → {b}</b><br>Операций: {d['count']}, сумма: {d['amount']:,.0f}<br>Макс. риск: {d['risk']}{extra_tag}"
            )
        if a != b:
            if kind == "normal":
                # Усиливаем только наконечник стрелки у целевого узла (короткий штрих),
                # оставляя саму линию тонкой и полупрозрачной
                target_standoff = 14 if b == selected else (7 if is_dense else 10)
                dx, dy = x1 - x0, y1 - y0
                px_len = math.hypot(dx * px_per_x, dy * px_per_y)
                desired_px = target_standoff + (7.0 if is_dense else 9.0)
                frac = min(1.0, desired_px / px_len) if px_len > 1e-6 else 1.0
                ax_pt = x1 - dx * frac
                ay_pt = y1 - dy * frac
                arrow_col = _hex_to_rgba("#94A3B8", 0.28 if is_dense else (0.78 if is_direct else 0.62))
                arrow_w = 0.75 if is_dense else 1.0
                arrow_sz = 0.8 if is_dense else 1.05
                annotations.append({
                    "x": x1, "y": y1, "ax": ax_pt, "ay": ay_pt,
                    "xref": "x", "yref": "y", "axref": "x", "ayref": "y",
                    "text": "", "showarrow": True, "arrowhead": 2,
                    "arrowsize": arrow_sz,
                    "arrowwidth": arrow_w, "arrowcolor": arrow_col,
                    "standoff": target_standoff,
                    "startstandoff": 0,
                })
            elif kind == "high":
                arrow_col = _hex_to_rgba(color, 0.85)
                arrow_w = 1.6 if is_dense else width
                arrow_sz = 0.95
                annotations.append({
                    "x": x1, "y": y1, "ax": x0, "ay": y0,
                    "xref": "x", "yref": "y", "axref": "x", "ayref": "y",
                    "text": "", "showarrow": True, "arrowhead": 3,
                    "arrowsize": arrow_sz,
                    "arrowwidth": arrow_w, "arrowcolor": arrow_col,
                    "standoff": 14 if b == selected else (7 if is_dense else 10),
                    "startstandoff": 13 if a == selected else (6 if is_dense else 9),
                })
            else:
                arrow_col = color
                arrow_w = width
                arrow_sz = 1.05
                annotations.append({
                    "x": x1, "y": y1, "ax": x0, "ay": y0,
                    "xref": "x", "yref": "y", "axref": "x", "ayref": "y",
                    "text": "", "showarrow": True, "arrowhead": 3,
                    "arrowsize": arrow_sz,
                    "arrowwidth": arrow_w, "arrowcolor": arrow_col,
                    "standoff": 14 if b == selected else (7 if is_dense else 10),
                    "startstandoff": 13 if a == selected else (6 if is_dense else 9),
                })

    traces = []
    # Отрисовываем от менее значимых к более значимым, чтобы цикл и транзит всегда были сверху
    for kind in ("normal", "high", "transit", "cycle"):
        if not line_x[kind]:
            continue
        color, width = EDGE_STYLES[kind]
        if kind == "normal":
            l_color = _hex_to_rgba(color, 0.15 if is_dense else 0.32)
            l_width = 0.65 if is_dense else 0.9
        elif kind == "high":
            l_color = _hex_to_rgba(color, 0.80)
            l_width = 1.5 if is_dense else width
        else:
            l_color = color
            l_width = width
        traces.append(go.Scatter(
            x=line_x[kind], y=line_y[kind], mode="lines",
            line={"color": l_color, "width": l_width},
            hoverinfo="skip",
        ))

    if mid_x:
        traces.append(go.Scatter(
            x=mid_x, y=mid_y, mode="markers",
            marker={"size": 9, "opacity": 0},
            hovertext=mid_text, hoverinfo="text",
        ))

    important_nodes = {n for e in cycle_edges for n in e} | {n for e in transit_edges for n in e}
    node_sizes = []
    node_border_colors = []
    node_border_widths = []
    node_opacities = []
    node_hovers = []
    for n in nodes:
        r_score = info.loc[n, "risk_score"]
        r_lvl = info.loc[n, "risk_level"]
        r_ops = info.loc[n, "operations"]
        deg = g.degree(n)
        if n == selected:
            node_sizes.append(22)
            node_border_colors.append("#E6EDF7")
            node_border_widths.append(2.8)
            node_opacities.append(1.0)
        elif n in important_nodes or r_lvl == "Высокий":
            node_sizes.append(12 if is_dense else 14)
            node_border_colors.append("#080E1C")
            node_border_widths.append(1.2)
            node_opacities.append(0.95)
        else:
            node_sizes.append(8 if is_dense else 12)
            node_border_colors.append("#080E1C")
            node_border_widths.append(0.8 if is_dense else 1.1)
            node_opacities.append(0.72 if is_dense else 0.92)
        role_tag = "<br><b>Выбранный счёт</b>" if n == selected else ""
        node_hovers.append(
            f"<b>{n}</b>{role_tag}<br>Риск счёта: {r_score} / 100"
            f"<br>Уровень: {r_lvl}<br>Операций: {r_ops}<br>Связей на графе: {deg}"
        )

    # Постоянные подписи узлов отключены — ID и детали доступны в hover-подсказках
    traces.append(go.Scatter(
        x=[pos[n][0] for n in nodes], y=[pos[n][1] for n in nodes], mode="markers",
        marker={
            "opacity": node_opacities,
            "size": node_sizes,
            "color": [COLORS[info.loc[n, "risk_level"]] for n in nodes],
            "line": {
                "width": node_border_widths,
                "color": node_border_colors,
            },
        },
        hovertext=node_hovers,
        hoverinfo="text",
    ))

    layout = go.Layout(
        height=600, showlegend=False, margin=dict(l=18, r=18, t=18, b=18),
        paper_bgcolor="#0F182B", plot_bgcolor="#0F182B",
        xaxis={"visible": False, "range": x_range},
        yaxis={"visible": False, "range": y_range},
        annotations=annotations,
        font={"color": "#E6EDF7", "family": "IBM Plex Sans, sans-serif"},
        hoverlabel={"bgcolor": "#0B1222", "bordercolor": "#2A3E63", "font": {"color": "#E6EDF7", "family": "IBM Plex Sans, sans-serif"}},
    )
    return go.Figure(data=traces, layout=layout)


def detect_communities(g, resolution=1.0, seed=42):
    """Обнаружение сообществ алгоритмом Louvain (NetworkX) без изменения Risk Score.

    Возвращает словарь с полями: status, message, communities, node_to_community, modularity.
    """
    if g is None or g.number_of_nodes() == 0:
        return {
            "status": "empty",
            "message": "Граф пуст: нет счетов для обнаружения сообществ.",
            "communities": [],
            "node_to_community": {},
            "modularity": None,
        }
    if g.number_of_nodes() < 2:
        return {
            "status": "insufficient_nodes",
            "message": "Для обнаружения сообществ недостаточно узлов (нужно минимум 2 счёта).",
            "communities": [],
            "node_to_community": {},
            "modularity": None,
        }

    ug = nx.Graph()
    ug.add_nodes_from(g.nodes())
    for a, b, d in g.edges(data=True):
        if a == b:
            continue
        w = float(d.get("count", 1))
        if ug.has_edge(a, b):
            ug[a][b]["weight"] += w
        else:
            ug.add_edge(a, b, weight=w)

    if ug.number_of_edges() == 0:
        return {
            "status": "no_edges",
            "message": "В графе нет связей между разными счетами — разбиение на сообщества невозможно.",
            "communities": [],
            "node_to_community": {},
            "modularity": None,
        }

    raw_comms = nx.community.louvain_communities(ug, weight="weight", resolution=resolution, seed=seed)
    modularity = float(nx.community.modularity(ug, raw_comms, weight="weight"))
    sorted_comms = sorted(raw_comms, key=lambda s: (-len(s), min(str(x) for x in s)))

    communities = []
    node_to_community = {}
    for idx, members_set in enumerate(sorted_comms):
        cid = f"C{idx + 1}"
        color = COMMUNITY_PALETTE[idx % len(COMMUNITY_PALETTE)]
        members = sorted(members_set, key=str)
        for m in members:
            node_to_community[m] = cid

        internal_edges = 0
        internal_tx = 0
        internal_amount = 0.0
        external_edges = 0
        for a, b, d in g.edges(data=True):
            a_in = a in members_set
            b_in = b in members_set
            if a_in and b_in:
                internal_edges += 1
                internal_tx += int(d.get("count", 1))
                internal_amount += float(d.get("amount", 0.0))
            elif a_in or b_in:
                external_edges += 1

        communities.append({
            "community_id": cid,
            "color": color,
            "accounts_count": len(members),
            "edges_count": internal_edges,
            "transactions_count": internal_tx,
            "total_amount": internal_amount,
            "external_edges": external_edges,
            "members": members,
            "members_text": ", ".join(str(m) for m in members),
        })

    return {
        "status": "ok",
        "message": "",
        "communities": communities,
        "node_to_community": node_to_community,
        "modularity": modularity,
    }


def _hex_to_rgba(hex_col, alpha):
    h = hex_col.lstrip("#")
    if len(h) != 6:
        return f"rgba(148, 163, 184, {alpha})"
    return f"rgba({int(h[0:2], 16)}, {int(h[2:4], 16)}, {int(h[4:6], 16)}, {alpha})"


def _layout_single_cluster(sub, members, center, radius, seed=42, evenly_spaced=False):
    """Раскладка узлов внутри одного сообщества в пределах круга заданного радиуса."""
    cx, cy = center
    n = len(members)
    if n == 0:
        return {}
    if n == 1:
        return {members[0]: (cx, cy)}
    internal = sub.subgraph(members)
    inner_r = radius * 0.84
    if evenly_spaced and n >= 4:
        # Раскладываем по двум аккуратным концентрическим кольцам: хабы ближе к центру, остальные по периметру
        ordered = sorted(members, key=lambda m: (-internal.degree(m), str(m)))
        n_inner = max(1, min(6, n // 4)) if n >= 10 else max(1, n // 3)
        inner_nodes = ordered[:n_inner]
        outer_nodes = ordered[n_inner:]
        out = {}
        r_in = inner_r * (0.0 if n_inner == 1 else 0.42)
        for i, m in enumerate(inner_nodes):
            ang = math.pi / 2 - 2 * math.pi * i / max(n_inner, 1)
            out[m] = (cx + r_in * math.cos(ang), cy + r_in * math.sin(ang))
        for i, m in enumerate(outer_nodes):
            ang = math.pi / 2 - 2 * math.pi * i / max(len(outer_nodes), 1)
            out[m] = (cx + inner_r * math.cos(ang), cy + inner_r * math.sin(ang))
        return out
    if internal.number_of_edges() == 0:
        return {
            m: (cx + inner_r * math.cos(2 * math.pi * i / n), cy + inner_r * math.sin(2 * math.pi * i / n))
            for i, m in enumerate(members)
        }
    raw_pos = nx.spring_layout(
        internal,
        seed=seed,
        k=1.6 / max(n, 1) ** 0.5,
        iterations=90 if n <= 40 else 60,
    )
    # Центрируем и масштабируем так, чтобы все узлы помещались внутри inner_r
    xs = [raw_pos[m][0] for m in members]
    ys = [raw_pos[m][1] for m in members]
    mx = sum(xs) / n
    my = sum(ys) / n
    max_dist = max(math.hypot(raw_pos[m][0] - mx, raw_pos[m][1] - my) for m in members)
    scale = (inner_r / max_dist) if max_dist > 1e-6 else 0.0
    out = {}
    for i, m in enumerate(members):
        dx = raw_pos[m][0] - mx
        dy = raw_pos[m][1] - my
        if max_dist <= 1e-6:
            ang = 2 * math.pi * i / n
            out[m] = (cx + inner_r * 0.6 * math.cos(ang), cy + inner_r * 0.6 * math.sin(ang))
        else:
            out[m] = (cx + dx * scale, cy + dy * scale)
    return out


def _grouped_community_layout(sub, communities, node_to_comm, focus_community=None):
    """Раскладывает сообщества Louvain отдельными непересекающимися визуальными группами."""
    present_comms = []
    for c in communities:
        members = [m for m in c["members"] if m in sub]
        if members:
            present_comms.append((c, members))
    k = len(present_comms)
    if k == 0:
        return {}, {}, {}

    pos = {}
    centers = {}
    radii = {}

    if focus_community:
        focal = [(c, m) for c, m in present_comms if c["community_id"] == focus_community]
        others = [(c, m) for c, m in present_comms if c["community_id"] != focus_community]
        if focal:
            fc, fm = focal[0]
            cid = fc["community_id"]
            r_focus = 2.05
            centers[cid] = (0.0, 0.0)
            radii[cid] = r_focus
            pos.update(_layout_single_cluster(sub, fm, (0.0, 0.0), r_focus, seed=42, evenly_spaced=True))
            if others:
                r_other = 0.56
                m_cnt = len(others)
                outer_ring = max(4.15, (m_cnt * (2 * r_other + 0.42)) / (2 * math.pi))
                for idx, (oc, om) in enumerate(others):
                    ang = math.pi / 2 - 2 * math.pi * idx / m_cnt
                    cc = (outer_ring * math.cos(ang), outer_ring * math.sin(ang))
                    ocid = oc["community_id"]
                    centers[ocid] = cc
                    radii[ocid] = r_other
                    pos.update(_layout_single_cluster(sub, om, cc, r_other, seed=42 + idx))
            return pos, centers, radii

    if k == 1:
        c, members = present_comms[0]
        cid = c["community_id"]
        r = 1.8
        centers[cid] = (0.0, 0.0)
        radii[cid] = r
        pos.update(_layout_single_cluster(sub, members, (0.0, 0.0), r, seed=42))
        return pos, centers, radii

    # Кольцо кластеров с угловыми слотами пропорционально размеру сообщества (без наложений)
    cluster_radii = [0.42 + 0.145 * math.sqrt(len(members)) for _, members in present_comms]
    pad = 0.62
    slots = [2 * r + pad for r in cluster_radii]
    total_circ = sum(slots)
    ring_r = max(3.0, total_circ / (2 * math.pi))

    cur_angle = math.pi / 2
    for idx, ((c, members), cr, slot) in enumerate(zip(present_comms, cluster_radii, slots)):
        cid = c["community_id"]
        half_step = math.pi * slot / total_circ
        cur_angle -= half_step
        cx = ring_r * math.cos(cur_angle)
        cy = ring_r * math.sin(cur_angle)
        centers[cid] = (cx, cy)
        radii[cid] = cr
        pos.update(_layout_single_cluster(sub, members, (cx, cy), cr, seed=42 + idx))
        cur_angle -= half_step

    return pos, centers, radii


def inter_community_edges(g, community_result):
    """Агрегированная сводка межсообщественных связей (без удаления исходных рёбер)."""
    if g is None or community_result.get("status") != "ok":
        return []
    node_to_comm = community_result["node_to_community"]
    agg = {}
    for a, b, d in g.edges(data=True):
        ca = node_to_comm.get(a)
        cb = node_to_comm.get(b)
        if not ca or not cb or ca == cb:
            continue
        key = (ca, cb)
        entry = agg.setdefault(key, {"source": ca, "target": cb, "edges": 0, "transactions": 0, "amount": 0.0})
        entry["edges"] += 1
        entry["transactions"] += int(d.get("count", 1))
        entry["amount"] += float(d.get("amount", 0.0))
    return sorted(agg.values(), key=lambda x: (-x["transactions"], -x["edges"], x["source"], x["target"]))


def community_figure(
    g,
    community_result,
    accounts=None,
    selected_community=None,
    view_mode="overview",
    show_inter_accounts=False,
    highlight_account=None,
    max_nodes=COMMUNITY_MAX_NODES,
):
    """Отрисовка сообществ Louvain: обзор кластеров, фокус на сообществе и межсообщественные связи."""
    empty_fig = go.Figure().update_layout(
        height=640, showlegend=False, margin=dict(l=0, r=0, t=0, b=0),
        paper_bgcolor="#0F182B", plot_bgcolor="#0F182B",
        xaxis_visible=False, yaxis_visible=False,
    )
    if g is None or g.number_of_nodes() == 0 or community_result.get("status") != "ok":
        return empty_fig

    if selected_community and view_mode == "overview":
        view_mode = "community"

    communities = community_result["communities"]
    node_to_comm = community_result["node_to_community"]
    color_by_comm = {c["community_id"]: c["color"] for c in communities}
    comm_by_id = {c["community_id"]: c for c in communities}

    # --- Режим 3а: сводный макро-граф межсообщественных связей (1 узел = 1 сообщество) ---
    if view_mode == "inter" and not show_inter_accounts:
        k = len(communities)
        ring_r = max(2.6, k * 0.34)
        cpos = {
            c["community_id"]: (
                ring_r * math.cos(math.pi / 2 - 2 * math.pi * idx / k),
                ring_r * math.sin(math.pi / 2 - 2 * math.pi * idx / k),
            )
            for idx, c in enumerate(communities)
        }
        pairs_undir = {}
        for item in inter_community_edges(g, community_result):
            u, v = sorted((item["source"], item["target"]), key=lambda cid: int(cid[1:]) if cid[1:].isdigit() else cid)
            rec = pairs_undir.setdefault((u, v), {"u": u, "v": v, "edges": 0, "transactions": 0, "amount": 0.0})
            rec["edges"] += item["edges"]
            rec["transactions"] += item["transactions"]
            rec["amount"] += item["amount"]

        max_tx = max((r["transactions"] for r in pairs_undir.values()), default=1)
        traces = []
        mid_x, mid_y, mid_text = [], [], []
        for rec in pairs_undir.values():
            (x0, y0), (x1, y1) = cpos[rec["u"]], cpos[rec["v"]]
            ratio = rec["transactions"] / max(max_tx, 1)
            width = 0.7 + 3.2 * ratio
            alpha = 0.14 + 0.56 * ratio
            traces.append(go.Scatter(
                x=[x0, x1], y=[y0, y1], mode="lines",
                line={"color": f"rgba(125, 179, 255, {alpha:.2f})", "width": width},
                hoverinfo="skip",
            ))
            mid_x.append((x0 + x1) / 2)
            mid_y.append((y0 + y1) / 2)
            mid_text.append(
                f"<b>{rec['u']} ↔ {rec['v']}</b><br>"
                f"Связей между счетами: {rec['edges']}<br>"
                f"Транзакций: {rec['transactions']}<br>"
                f"Оборот: {rec['amount']:,.0f}"
            )
        if mid_x:
            traces.append(go.Scatter(
                x=mid_x, y=mid_y, mode="markers",
                marker={"size": 10, "opacity": 0},
                hovertext=mid_text, hoverinfo="text",
            ))

        cids = [c["community_id"] for c in communities]
        label_pos = []
        for cid in cids:
            px_, py_ = cpos[cid]
            dist = math.hypot(px_, py_) or 1.0
            nx_, ny_ = px_ / dist, py_ / dist
            if abs(nx_) >= 0.45:
                if ny_ > 0.55:
                    label_pos.append("top right" if nx_ > 0 else "top left")
                elif ny_ < -0.55:
                    label_pos.append("bottom right" if nx_ > 0 else "bottom left")
                else:
                    label_pos.append("middle right" if nx_ > 0 else "middle left")
            elif ny_ < 0:
                if nx_ > 0.05:
                    label_pos.append("bottom right")
                elif nx_ < -0.05:
                    label_pos.append("bottom left")
                else:
                    label_pos.append("bottom center")
            else:
                label_pos.append("top center")

        traces.append(go.Scatter(
            x=[cpos[cid][0] for cid in cids],
            y=[cpos[cid][1] for cid in cids],
            mode="markers+text",
            text=[f"{cid} ({comm_by_id[cid]['accounts_count']})" for cid in cids],
            textposition=label_pos,
            textfont={"size": 11, "color": "#E6EDF7", "family": "IBM Plex Sans, sans-serif"},
            marker={
                "color": [comm_by_id[cid]["color"] for cid in cids],
                "size": [max(22, min(46, 14 + int(math.sqrt(comm_by_id[cid]["accounts_count"]) * 5.2))) for cid in cids],
                "line": {"width": 2, "color": "#080E1C"},
            },
            hovertext=[
                f"<b>Сообщество {cid}</b><br>"
                f"Счетов: {comm_by_id[cid]['accounts_count']}<br>"
                f"Внутр. связей: {comm_by_id[cid]['edges_count']} ({comm_by_id[cid]['transactions_count']} оп.)<br>"
                f"Внешних связей: {comm_by_id[cid]['external_edges']}<br>"
                f"Оборот внутри: {comm_by_id[cid]['total_amount']:,.0f}"
                for cid in cids
            ],
            hoverinfo="text",
        ))
        pad_r = ring_r * 1.78
        layout = go.Layout(
            height=640, showlegend=False, margin=dict(l=18, r=18, t=18, b=18),
            paper_bgcolor="#0F182B", plot_bgcolor="#0F182B",
            xaxis={"visible": False, "range": [-pad_r, pad_r]},
            yaxis={"visible": False, "range": [-pad_r, pad_r], "scaleanchor": "x", "scaleratio": 1},
            font={"color": "#E6EDF7", "family": "IBM Plex Sans, sans-serif"},
            hoverlabel={"bgcolor": "#0B1222", "bordercolor": "#2A3E63", "font": {"color": "#E6EDF7", "family": "IBM Plex Sans, sans-serif"}},
        )
        return go.Figure(data=traces, layout=layout)

    # --- Режимы с отдельными счетами: overview / community / inter (det.) ---
    sub = g
    if g.number_of_nodes() > max_nodes:
        keep = set()
        if selected_community:
            keep.update(n for n, cid in node_to_comm.items() if cid == selected_community and n in g)
            nbrs = set()
            for n in list(keep):
                nbrs.update(g.predecessors(n))
                nbrs.update(g.successors(n))
            for n in sorted(nbrs - keep, key=lambda x: (-g.degree(x), str(x))):
                if len(keep) >= max_nodes:
                    break
                keep.add(n)
        if len(keep) < max_nodes:
            for n in sorted(g.nodes(), key=lambda x: (-g.degree(x), str(x))):
                if len(keep) >= max_nodes:
                    break
                keep.add(n)
        sub = g.subgraph(keep).copy()

    if sub.number_of_nodes() == 0:
        return empty_fig

    focus_cid = selected_community if view_mode == "community" else None
    pos, centers, radii = _grouped_community_layout(sub, communities, node_to_comm, focus_community=focus_cid)
    acc_info = accounts.set_index("account") if accounts is not None and len(accounts) else None

    # Мягкие контуры-гало вокруг каждого сообщества
    shapes = []
    annotations = []
    for cid, (cx, cy) in centers.items():
        r = radii[cid]
        col = color_by_comm.get(cid, "#64748B")
        is_focus = (focus_cid is None) or (cid == focus_cid)
        shapes.append({
            "type": "circle",
            "xref": "x", "yref": "y",
            "x0": cx - r, "y0": cy - r, "x1": cx + r, "y1": cy + r,
            "fillcolor": _hex_to_rgba(col, 0.08 if is_focus else 0.025),
            "line": {"color": _hex_to_rgba(col, 0.42 if (focus_cid == cid) else (0.28 if is_focus else 0.10)), "width": 1.6 if focus_cid == cid else 1.0},
            "layer": "below",
        })
        cnt = comm_by_id[cid]["accounts_count"] if cid in comm_by_id else 0
        xanchor = "center"
        yanchor = "middle"
        if focus_cid == cid:
            lx, ly = cx, cy + r + 0.36
            yanchor = "bottom"
        else:
            dist = math.hypot(cx, cy)
            if dist > 0.1:
                nx_, ny_ = cx / dist, cy / dist
                offset = r + (0.20 if focus_cid is None else 0.18)
                lx = cx + nx_ * offset
                ly = cy + ny_ * offset
                if nx_ > 0.35:
                    xanchor = "left"
                elif nx_ < -0.35:
                    xanchor = "right"
                if ny_ > 0.65:
                    yanchor = "bottom"
                elif ny_ < -0.65:
                    yanchor = "top"
            else:
                lx, ly = cx, cy + r + 0.24
                yanchor = "bottom"
        annotations.append({
            "x": lx, "y": ly, "xref": "x", "yref": "y",
            "xanchor": xanchor, "yanchor": yanchor,
            "text": f"<b>{cid}</b> ({cnt})",
            "showarrow": False,
            "font": {
                "size": 12 if focus_cid == cid else 10,
                "color": col if is_focus else "rgba(148, 163, 184, 0.40)",
                "family": "IBM Plex Sans, sans-serif",
            },
        })

    cross_x, cross_y = [], []
    dim_x, dim_y = [], []
    intra_x = {c["community_id"]: [] for c in communities}
    intra_y = {c["community_id"]: [] for c in communities}
    mid_x, mid_y, mid_text = [], [], []

    hi_x, hi_y = [], []
    for a, b, d in sub.edges(data=True):
        ca = node_to_comm.get(a)
        cb = node_to_comm.get(b)
        (x0, y0), (x1, y1) = pos[a], pos[b]
        same_comm = (ca is not None and ca == cb)
        if view_mode == "community" and focus_cid:
            if highlight_account and highlight_account in sub:
                if a == highlight_account or b == highlight_account:
                    hi_x.extend([x0, x1, None])
                    hi_y.extend([y0, y1, None])
                    mid_x.append((x0 + x1) / 2)
                    mid_y.append((y0 + y1) / 2)
                    rel = f"Внутри {ca}" if same_comm else f"Межсообщественная ({ca} → {cb})"
                    mid_text.append(
                        f"<b>{a} → {b}</b><br>{rel}<br>Операций: {d.get('count', 1)}, сумма: {d.get('amount', 0):,.0f}"
                    )
                else:
                    dim_x.extend([x0, x1, None])
                    dim_y.extend([y0, y1, None])
            elif same_comm and ca == focus_cid:
                intra_x[ca].extend([x0, x1, None])
                intra_y[ca].extend([y0, y1, None])
                mid_x.append((x0 + x1) / 2)
                mid_y.append((y0 + y1) / 2)
                mid_text.append(
                    f"<b>{a} → {b}</b><br>Внутри {ca}<br>Операций: {d.get('count', 1)}, сумма: {d.get('amount', 0):,.0f}"
                )
            elif ca == focus_cid or cb == focus_cid:
                cross_x.extend([x0, x1, None])
                cross_y.extend([y0, y1, None])
                mid_x.append((x0 + x1) / 2)
                mid_y.append((y0 + y1) / 2)
                mid_text.append(
                    f"<b>{a} → {b}</b><br>Межсообщественная ({ca} → {cb})<br>Операций: {d.get('count', 1)}, сумма: {d.get('amount', 0):,.0f}"
                )
            else:
                dim_x.extend([x0, x1, None])
                dim_y.extend([y0, y1, None])
        elif view_mode == "inter":
            if same_comm:
                dim_x.extend([x0, x1, None])
                dim_y.extend([y0, y1, None])
            else:
                cross_x.extend([x0, x1, None])
                cross_y.extend([y0, y1, None])
                if sub.number_of_edges() <= 1200:
                    mid_x.append((x0 + x1) / 2)
                    mid_y.append((y0 + y1) / 2)
                    mid_text.append(
                        f"{a} → {b}<br>Межсообщественная ({ca} → {cb})<br>Операций: {d.get('count', 1)}, сумма: {d.get('amount', 0):,.0f}"
                    )
        else:  # overview
            if same_comm and ca in intra_x:
                intra_x[ca].extend([x0, x1, None])
                intra_y[ca].extend([y0, y1, None])
                mid_x.append((x0 + x1) / 2)
                mid_y.append((y0 + y1) / 2)
                mid_text.append(
                    f"{a} → {b}<br>Внутри {ca}<br>Операций: {d.get('count', 1)}, сумма: {d.get('amount', 0):,.0f}"
                )
            else:
                cross_x.extend([x0, x1, None])
                cross_y.extend([y0, y1, None])

    traces = []
    if dim_x:
        traces.append(go.Scatter(
            x=dim_x, y=dim_y, mode="lines",
            line={"color": "rgba(74, 93, 128, 0.04)", "width": 0.45},
            hoverinfo="skip",
        ))
    if cross_x:
        if view_mode == "inter":
            cross_col, cross_w = "rgba(125, 179, 255, 0.24)", 0.65
        elif view_mode == "community":
            cross_col, cross_w = "rgba(148, 163, 184, 0.26)", 0.8
        else:
            cross_col, cross_w = "rgba(148, 163, 184, 0.065)", 0.45
        traces.append(go.Scatter(
            x=cross_x, y=cross_y, mode="lines",
            line={"color": cross_col, "width": cross_w},
            hoverinfo="skip",
        ))
    for c in communities:
        cid = c["community_id"]
        if intra_x[cid]:
            is_foc = (focus_cid == cid)
            traces.append(go.Scatter(
                x=intra_x[cid], y=intra_y[cid], mode="lines",
                line={
                    "color": _hex_to_rgba(c["color"], 0.72 if is_foc else 0.36),
                    "width": 1.65 if is_foc else 0.85,
                },
                hoverinfo="skip",
            ))

    if hi_x:
        traces.append(go.Scatter(
            x=hi_x, y=hi_y, mode="lines",
            line={"color": "#E6EDF7", "width": 2.0},
            hoverinfo="skip",
        ))

    if mid_x:
        traces.append(go.Scatter(
            x=mid_x, y=mid_y, mode="markers",
            marker={"size": 8, "opacity": 0},
            hovertext=mid_text, hoverinfo="text",
        ))

    nodes = list(sub.nodes())
    highlight_nbrs = set()
    if highlight_account and highlight_account in sub:
        highlight_nbrs = set(sub.predecessors(highlight_account)) | set(sub.successors(highlight_account))
    # Постоянные подписи счетов отключены — ID и детали доступны в hover-подсказках
    node_colors, node_sizes, node_opacities = [], [], []
    node_hovers, node_bcolors, node_bwidths = [], [], []

    for n in nodes:
        cid = node_to_comm.get(n, "—")
        base_col = color_by_comm.get(cid, "#64748B")
        deg = sub.degree(n)
        in_deg = sum(1 for nbr in set(sub.predecessors(n)) | set(sub.successors(n)) if nbr != n and node_to_comm.get(nbr) == cid)
        ext_deg = sum(1 for nbr in set(sub.predecessors(n)) | set(sub.successors(n)) if nbr != n and node_to_comm.get(nbr) != cid)
        is_sel = (focus_cid is None) or (cid == focus_cid)
        is_hi = (highlight_account is not None and n == highlight_account)
        is_hi_nbr = (highlight_account is not None and n in highlight_nbrs)

        if highlight_account and highlight_account in sub:
            if is_hi:
                node_colors.append(base_col)
                node_opacities.append(1.0)
                node_sizes.append(24)
                node_bcolors.append("#FFFFFF")
                node_bwidths.append(3.0)
            elif is_hi_nbr:
                node_colors.append(base_col)
                node_opacities.append(0.95)
                node_sizes.append(15)
                node_bcolors.append("#E6EDF7")
                node_bwidths.append(1.5)
            else:
                node_colors.append(base_col if is_sel else "#2A3548")
                node_opacities.append(0.24 if is_sel else 0.12)
                node_sizes.append(9 if is_sel else 7)
                node_bcolors.append("#080E1C")
                node_bwidths.append(0.7)
        else:
            node_colors.append(base_col if is_sel else "#2A3548")
            node_opacities.append(0.95 if is_sel else 0.16)
            size = min(18, max(7, 6 + int(deg ** 0.7 * 1.45)))
            if focus_cid and cid == focus_cid:
                size = min(22, size + 4)
            node_sizes.append(size)
            node_bcolors.append("#E6EDF7" if (focus_cid and cid == focus_cid) else "#080E1C")
            node_bwidths.append(1.2 if (focus_cid and cid == focus_cid) else 0.8)

        risk_part = ""
        if acc_info is not None and n in acc_info.index:
            risk_part = f"<br>Риск счёта: {int(acc_info.loc[n, 'risk_score'])} / 100 ({acc_info.loc[n, 'risk_level']})"
        hi_tag = "<br><b>Выделенный счёт</b>" if is_hi else ("<br>Прямой контакт" if is_hi_nbr else "")
        node_hovers.append(
            f"<b>{n}</b>{hi_tag}<br>Сообщество: {cid}<br>"
            f"Связей: {deg} (внутр.: {in_deg}, внеш.: {ext_deg}){risk_part}"
        )

    traces.append(go.Scatter(
        x=[pos[n][0] for n in nodes], y=[pos[n][1] for n in nodes],
        mode="markers",
        marker={
            "color": node_colors,
            "size": node_sizes,
            "opacity": node_opacities,
            "line": {"width": node_bwidths, "color": node_bcolors},
        },
        hovertext=node_hovers,
        hoverinfo="text",
    ))

    pad_x = 1.85 if focus_cid is None else 1.55
    pad_y = 1.05
    all_x = [cx - radii[cid] - pad_x for cid, (cx, _) in centers.items()] + [cx + radii[cid] + pad_x for cid, (cx, _) in centers.items()]
    all_y = [cy - radii[cid] - pad_y for cid, (_, cy) in centers.items()] + [cy + radii[cid] + pad_y for cid, (_, cy) in centers.items()]
    layout = go.Layout(
        height=680, showlegend=False, margin=dict(l=14, r=14, t=14, b=14),
        paper_bgcolor="#0F182B", plot_bgcolor="#0F182B",
        xaxis={"visible": False, "range": [min(all_x), max(all_x)]},
        yaxis={"visible": False, "range": [min(all_y), max(all_y)], "scaleanchor": "x", "scaleratio": 1},
        shapes=shapes,
        annotations=annotations,
        font={"color": "#E6EDF7", "family": "IBM Plex Sans, sans-serif"},
        hoverlabel={"bgcolor": "#0B1222", "bordercolor": "#2A3E63", "font": {"color": "#E6EDF7", "family": "IBM Plex Sans, sans-serif"}},
    )
    return go.Figure(data=traces, layout=layout)
