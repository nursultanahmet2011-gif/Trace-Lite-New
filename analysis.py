"""Проверка CSV, правила аномалий и Risk Score (без Streamlit)."""
import datetime
import io
import re
import pandas as pd

SAFE_EXPORT_COLS = {"reasons", "rules", "risk_level", "data_error"}
_PURE_NUMBER_RE = re.compile(r"^-?\d+([.,]\d+)?$")
_WS_RE = re.compile(r"[\s\u00a0\u202f\u2009]+")
_THOUSANDS_COMMA_RE = re.compile(r"^[+-]?\d{1,3}(,\d{3})+$")
_THOUSANDS_DOT_RE = re.compile(r"^[+-]?\d{1,3}(\.\d{3}){2,}$")
_US_GROUPED_RE = re.compile(r"^[+-]?\d{1,3}(,\d{3})+(\.\d+)?$")
_EU_GROUPED_RE = re.compile(r"^[+-]?\d{1,3}(\.\d{3})+(,\d+)?$")
_TZ_SUFFIX_RE = re.compile(r"(?:[Zz]|[+-]\d{2}:?\d{2})$")
_AMBIG_DATE_RE = re.compile(r"^(\d{1,2})[./-](\d{1,2})[./-](\d{4})(?:\s|$)")

REQUIRED = ["transaction_id", "timestamp", "sender_account", "receiver_account", "amount"]
TEXT = ["transaction_id", "sender_account", "receiver_account"]

CYCLE_WITH_TRANSIT_POINTS = 15

# Нейтральные круглые ориентиры для аналитической эвристики близости сумм (не являются AML-лимитами банка)
ROUND_REFERENCE_THRESHOLDS = (
    10_000, 20_000, 25_000, 50_000, 100_000, 150_000,
    200_000, 250_000, 300_000, 500_000, 1_000_000, 2_000_000, 5_000_000,
)
STRUCTURING_NEAR_BAND_PCT = 0.05
STRUCTURING_NEAR_MIN_SHARE = 0.80
LARGE_MIN_HIST_OUTSIDE_BURST = 3


def _fmt_num(val):
    return f"{float(val):,.0f}".replace(",", " ")


def format_transit_chain_text(df, i, j):
    """Формирует подробное описание транзитной цепочки (i, j) без выдумывания отсутствующих значений."""
    ri = df.loc[i] if i in df.index else None
    rj = df.loc[j] if j in df.index else None

    def _val_str(row, col):
        if row is None or col not in row.index or pd.isna(row[col]):
            return "отсутствует"
        s = str(row[col]).strip()
        return s if s else "отсутствует"

    def _num(row, col):
        if row is None or col not in row.index or pd.isna(row[col]):
            return None
        try:
            val = float(row[col])
            return val if pd.notna(val) and val != float("inf") and val != float("-inf") else None
        except (TypeError, ValueError):
            return None

    tx_in = _val_str(ri, "transaction_id")
    tx_out = _val_str(rj, "transaction_id")
    mid_acc = _val_str(ri, "receiver_account")
    if mid_acc == "отсутствует":
        mid_acc = _val_str(rj, "sender_account")
    next_acc = _val_str(rj, "receiver_account")

    amt_in = _num(ri, "amount")
    amt_out = _num(rj, "amount")
    amt_in_txt = _fmt_num(amt_in) if amt_in is not None else "отсутствует"
    amt_out_txt = _fmt_num(amt_out) if amt_out is not None else "отсутствует"

    if amt_in is not None and amt_in > 0 and amt_out is not None:
        ratio_txt = f"{amt_out / amt_in * 100:.1f}%"
    else:
        ratio_txt = "отсутствует"

    ts_in = ri["timestamp"] if (ri is not None and "timestamp" in ri.index and pd.notna(ri["timestamp"])) else None
    ts_out = rj["timestamp"] if (rj is not None and "timestamp" in rj.index and pd.notna(rj["timestamp"])) else None
    if ts_in is not None and ts_out is not None:
        dt_min = (ts_out - ts_in).total_seconds() / 60.0
        dt_txt = f"{dt_min:.1f} мин"
    else:
        dt_txt = "отсутствует"

    return (
        f"Транзитная цепочка {tx_in} → {tx_out}: "
        f"посредник {mid_acc}, получатель {next_acc}, "
        f"суммы {amt_in_txt} → {amt_out_txt} (доля {ratio_txt}), "
        f"интервал {dt_txt}"
    )

# код правила: (название, баллы, объяснение)
RULES = {
    "large": ("Крупный перевод", 30, "Сумма в верхних 5% выборки или в 5+ раз выше медианы отправителя (от 5 операций) и не ниже 75-го процентиля."),
    "night": ("Ночная операция", 10, "Операция с 00:00 до 05:59."),
    "burst": ("Всплеск активности", 20, "Не менее 5 переводов отправителя за 60 минут."),
    "transit": ("Транзит средств", 35, "Счёт получил деньги и вскоре отправил 70–110% этой суммы на третий счёт."),
    "new": ("Новый счёт, заметная сумма", 20, "Счёт отправителя младше 30 дней, сумма не ниже 75-го процентиля."),
    "fan_in": ("Много источников", 20, "Получатель принял деньги от 5+ разных счетов за 24 часа."),
    "structuring": ("Серийное дробление (структурирование)", 30, "Отправитель совершил ≥ 4 похожих переводов (CV ≤ 0.15) на один и тот же счёт за 6 часов на сумму ≥ 2 × P75."),
    "split_agg": ("Сбор или разделение средств", 30, "Сбор от 3+ отправителей за 48 ч с выводом 70–110% за ≤ 6 ч либо разделение крупного входа на 2+ выходов (70–110%) в окне транзита."),
    "cycle": ("Циклический маршрут", 30, "Операция входит в хронологический цикл из 3–5 счетов (интервал ≤ 6 ч, общая длительность ≤ 24 ч, сохранение суммы). При совпадении с транзитом начисляется +15 вместо +30."),
}


def level(score):
    return "Высокий" if score >= 60 else "Средний" if score >= 30 else "Низкий"


def read_csv(data):
    if not data.strip():
        raise ValueError("Файл пустой.")
    for enc in ("utf-8-sig", "cp1251"):
        try:
            df = pd.read_csv(io.BytesIO(data), sep=None, engine="python", encoding=enc, dtype=str)
            break
        except UnicodeDecodeError:
            continue
        except Exception as e:
            raise ValueError(f"Не удалось разобрать CSV: {e}")
    else:
        raise ValueError("Неизвестная кодировка. Сохраните файл в UTF-8.")
    df.columns = [str(c).strip().lower() for c in df.columns]
    missing = [c for c in REQUIRED if c not in df.columns]
    if missing or df.columns.duplicated().any():
        raise ValueError(f"Нет колонок: {', '.join(missing) or '—'}. Найдены: {', '.join(df.columns)}. Имена не должны повторяться.")
    if df.empty:
        raise ValueError("В файле есть заголовок, но нет строк.")
    return df


def parse_amount(value):
    """Разбирает суммы в форматах 1000, 1,000, 1 000, 1 234,50, 1,234.50 и др."""
    if value is None:
        return float("nan")
    try:
        if pd.isna(value):
            return float("nan")
    except (TypeError, ValueError):
        pass
    s = _WS_RE.sub("", str(value))
    if not s:
        return float("nan")
    has_comma = "," in s
    has_dot = "." in s
    if has_comma and has_dot:
        if s.rfind(",") > s.rfind("."):
            if not _EU_GROUPED_RE.match(s):
                return float("nan")
            s = s.replace(".", "").replace(",", ".")
        else:
            if not _US_GROUPED_RE.match(s):
                return float("nan")
            s = s.replace(",", "")
    elif has_comma:
        if _THOUSANDS_COMMA_RE.match(s):
            s = s.replace(",", "")
        elif s.count(",") == 1:
            s = s.replace(",", ".")
        else:
            return float("nan")
    elif has_dot:
        if _THOUSANDS_DOT_RE.match(s):
            s = s.replace(".", "")
    try:
        return float(s)
    except ValueError:
        return float("nan")


def _extract_tz_tag(s):
    m = _TZ_SUFFIX_RE.search(s)
    if not m:
        return None
    tag = m.group(0).upper()
    if tag == "Z":
        return "+00:00"
    if ":" not in tag:
        return tag[:3] + ":" + tag[3:]
    return tag


def _offset_to_tz(tag):
    sign = 1 if tag[0] == "+" else -1
    hours, minutes = int(tag[1:3]), int(tag[4:6])
    return datetime.timezone(datetime.timedelta(hours=sign * hours, minutes=sign * minutes))


def parse_timestamps(series):
    """Разбирает timestamp без тихого смешивания timezone-aware и naive значений.
    Возвращает (parsed_series, tz_conflict_mask, warnings).
    """
    s = series.fillna("").astype(str).str.strip()
    warnings = []
    tz_conflict = pd.Series(False, index=series.index)

    for val in s:
        if not val:
            continue
        m = _AMBIG_DATE_RE.match(val)
        if m:
            a, b = int(m.group(1)), int(m.group(2))
            if 1 <= a <= 12 and 1 <= b <= 12 and a != b:
                warnings.append(
                    "Обнаружены неоднозначные даты (DD/MM/YYYY vs MM/DD/YYYY). "
                    "Рекомендуется использовать ISO-формат YYYY-MM-DD HH:MM:SS."
                )
                break

    tz_tags = s.map(lambda x: _extract_tz_tag(x) if x else None)
    non_empty = s != ""
    aware_mask = non_empty & tz_tags.notna()
    naive_mask = non_empty & tz_tags.isna()
    n_aware = int(aware_mask.sum())
    n_naive = int(naive_mask.sum())

    if n_aware and n_naive:
        naive_parsed = pd.to_datetime(s.where(naive_mask), errors="coerce", format="mixed")
        aware_utc = pd.to_datetime(s.where(aware_mask), errors="coerce", format="mixed", utc=True)
        valid_naive = naive_mask & naive_parsed.notna()
        valid_aware = aware_mask & aware_utc.notna()
        if valid_naive.any() and valid_aware.any():
            if int(valid_aware.sum()) > int(valid_naive.sum()):
                tz_conflict = valid_naive
                valid_tags = sorted(set(tz_tags[valid_aware]))
                parsed = pd.Series(pd.NaT, index=series.index, dtype="datetime64[us]")
                if len(valid_tags) == 1:
                    parsed.loc[valid_aware] = aware_utc.loc[valid_aware].dt.tz_convert(_offset_to_tz(valid_tags[0])).dt.tz_localize(None)
                    warnings.append(
                        f"Смешаны даты с часовым поясом ({valid_tags[0]}, {int(valid_aware.sum())} шт.) и без него ({int(valid_naive.sum())} шт.). "
                        "Строки без часового пояса исключены из анализа, чтобы не смешивать локальное время и UTC."
                    )
                else:
                    parsed.loc[valid_aware] = aware_utc.loc[valid_aware].dt.tz_localize(None)
                    warnings.append(
                        f"Смешаны даты с разными часовыми поясами ({', '.join(valid_tags)}) и без часового пояса ({int(valid_naive.sum())} шт.). "
                        "Даты с часовым поясом приведены к UTC, строки без часового пояса исключены."
                    )
            else:
                tz_conflict = valid_aware
                parsed = naive_parsed.copy()
                warnings.append(
                    f"Смешаны даты без часового пояса ({int(valid_naive.sum())} шт.) и с часовым поясом ({int(valid_aware.sum())} шт.). "
                    "Строки с часовым поясом исключены из анализа, чтобы не смешивать UTC и локальное время."
                )
            return parsed, tz_conflict, warnings

    if n_aware:
        aware_utc = pd.to_datetime(s, errors="coerce", format="mixed", utc=True)
        valid_tags = sorted(set(tz_tags[aware_utc.notna()]))
        if len(valid_tags) == 1:
            parsed = aware_utc.dt.tz_convert(_offset_to_tz(valid_tags[0])).dt.tz_localize(None)
            if valid_tags[0] != "+00:00":
                warnings.append(
                    f"Все даты содержат часовой пояс {valid_tags[0]} — сохранено локальное время этого пояса."
                )
        elif len(valid_tags) > 1:
            parsed = aware_utc.dt.tz_localize(None)
            warnings.append(
                f"Обнаружены разные часовые пояса ({', '.join(valid_tags)}). "
                "Даты приведены к UTC для корректного сравнения интервалов; правило «Ночная операция» оценивается по UTC."
            )
        else:
            parsed = aware_utc.dt.tz_localize(None)
        return parsed, tz_conflict, warnings

    parsed = pd.to_datetime(s, errors="coerce", format="mixed")
    return parsed, tz_conflict, warnings


def _detect_round_threshold_proximity(
    amts,
    band_pct=STRUCTURING_NEAR_BAND_PCT,
    min_share=STRUCTURING_NEAR_MIN_SHARE,
    candidate_thresholds=ROUND_REFERENCE_THRESHOLDS,
):
    """Аналитическая эвристика: проверяет, лежит ли ≥ min_share сумм серии в [T*(1-band_pct), T).

    Использует нейтральные круглые ориентиры, не утверждает намеренный обход лимита
    и не задаёт реальные регуляторные AML-пороги.
    """
    if len(amts) == 0:
        return None
    total = len(amts)
    for t in candidate_thresholds:
        lo = t * (1.0 - band_pct)
        mask = (amts >= lo) & (amts < t)
        cnt = int(mask.sum())
        if cnt / total >= min_share:
            matched = amts[mask]
            amt_min = float(matched.min())
            amt_max = float(matched.max())
            return {
                "threshold": int(t),
                "near_count": cnt,
                "total_count": total,
                "amt_min": amt_min,
                "amt_max": amt_max,
                "pct_min": amt_min / t * 100.0,
                "pct_max": amt_max / t * 100.0,
                "gap_min": float(t - amt_max),
                "gap_max": float(t - amt_min),
            }
    return None


def _format_near_threshold_text(nt, capitalize=True):
    prefix = "Паттерн сумм, близких к круглому порогу" if capitalize else "паттерн сумм, близких к круглому порогу"
    if nt["amt_min"] == nt["amt_max"]:
        amt_range = _fmt_num(nt["amt_min"])
        pct_range = f"{nt['pct_min']:.1f}%"
        gap_range = _fmt_num(nt["gap_min"])
    else:
        amt_range = f"{_fmt_num(nt['amt_min'])}–{_fmt_num(nt['amt_max'])}"
        pct_range = f"{nt['pct_min']:.1f}–{nt['pct_max']:.1f}%"
        gap_range = f"{_fmt_num(nt['gap_min'])}–{_fmt_num(nt['gap_max'])}"
    return (
        f"{prefix}: ориентир {_fmt_num(nt['threshold'])} — "
        f"{nt['near_count']} из {nt['total_count']} операций в диапазоне {amt_range} "
        f"({pct_range} от ориентира, отступ {gap_range})"
    )


def find_structuring_with_details(
    v,
    window_h=6,
    min_cnt=4,
    max_cv=0.15,
    p75=None,
    band_pct=STRUCTURING_NEAR_BAND_PCT,
    min_share=STRUCTURING_NEAR_MIN_SHARE,
    candidate_thresholds=ROUND_REFERENCE_THRESHOLDS,
):
    """Ищет серии похожих переводов sender -> receiver и отмечает близость сумм к круглому порогу.

    Пересекающиеся скользящие окна объединяются в множество индексов (без повторных баллов).
    Возвращает (hits, events), где events содержит метаданные кластеров и near_threshold (или None).
    """
    hits = set()
    events = []
    if v.empty:
        return hits, events
    if p75 is None:
        p75 = v["amount"].quantile(0.75)
    min_total = 2 * p75
    win_td = pd.Timedelta(hours=window_h)
    for (sa, ra), g in v.groupby(["sender_account", "receiver_account"]):
        if len(g) < min_cnt:
            continue
        g = g.sort_values("timestamp")
        matched_windows = []
        for t in g["timestamp"]:
            w = g[(g["timestamp"] >= t - win_td) & (g["timestamp"] <= t)]
            if len(w) < min_cnt:
                continue
            amts = w["amount"].to_numpy(dtype="float64")
            mean_a = amts.mean()
            if mean_a <= 0:
                continue
            cv = amts.std(ddof=0) / mean_a
            if cv <= max_cv and amts.sum() >= min_total:
                idx_list = list(w.index)
                hits.update(idx_list)
                matched_windows.append((w["timestamp"].min(), w["timestamp"].max(), set(idx_list)))
        if not matched_windows:
            continue
        # Объединяем пересекающиеся окна пары в отдельные серии
        matched_windows.sort(key=lambda item: item[0])
        clusters = []
        for w_start, w_end, w_idx in matched_windows:
            if clusters and (w_start <= clusters[-1][1] or (w_idx & clusters[-1][2])):
                clusters[-1] = (clusters[-1][0], max(clusters[-1][1], w_end), clusters[-1][2] | w_idx)
            else:
                clusters.append((w_start, w_end, set(w_idx)))
        for _, _, c_idx in clusters:
            cg = g.loc[g.index.isin(c_idx)].sort_values("timestamp")
            c_amts = cg["amount"].to_numpy(dtype="float64")
            nt = _detect_round_threshold_proximity(
                c_amts,
                band_pct=band_pct,
                min_share=min_share,
                candidate_thresholds=candidate_thresholds,
            )
            events.append({
                "sender_account": sa,
                "receiver_account": ra,
                "tx_indices": list(cg.index),
                "tx_ids": list(cg["transaction_id"]),
                "count": int(len(cg)),
                "near_threshold": nt,
            })
    return hits, events


def find_structuring(v, window_h=6, min_cnt=4, max_cv=0.15, p75=None):
    """Ищет серии похожих переводов одной направленной пары sender -> receiver.

    Пересекающиеся скользящие окна объединяются в множество индексов,
    поэтому каждая операция серии получает правило ровно один раз.
    """
    hits, _ = find_structuring_with_details(
        v, window_h=window_h, min_cnt=min_cnt, max_cv=max_cv, p75=p75,
    )
    return hits


def find_split_agg(v, pairs=None, window_min=60, in_window_h=48, out_delay_h=6,
                   min_senders=3, min_outs=2, ratio_lo=0.70, ratio_hi=1.10, p75=None):
    """Ищет сбор средств (N -> 1 -> 1) и разделение входа (1 -> N).

    Защита от двойного начисления с transit:
    - agg исключается только если та же исходящая операция j уже является вторым звеном
      пары (ti, j) в pairs с ti из входящих операций этого же сбора;
    - split исключается только если та же входящая операция i уже является первым звеном
      пары (i, tj) в pairs с tj из исходящих операций этого же разделения.

    Возвращает (hits, events), где каждый элемент events содержит явные тип и роль инициатора.
    """
    hits = set()
    events = []
    if v.empty:
        return hits, events
    if p75 is None:
        p75 = v["amount"].quantile(0.75)
    min_amount = 2 * p75

    transit_by_second = {}
    transit_by_first = {}
    if pairs:
        for ti, tj in pairs:
            transit_by_second.setdefault(tj, set()).add(ti)
            transit_by_first.setdefault(ti, set()).add(tj)

    in_win_td = pd.Timedelta(hours=in_window_h)
    delay_td = pd.Timedelta(hours=out_delay_h)
    split_td = pd.Timedelta(minutes=window_min)

    by_rx = dict(tuple(v.groupby("receiver_account")))
    by_s = dict(tuple(v.groupby("sender_account")))

    # A. Aggregation (N -> 1 -> 1): помечается исходящая операция вывода j, инициатор — sender[j]
    for j, o in v.iterrows():
        if o["amount"] < min_amount:
            continue
        ins = by_rx.get(o["sender_account"])
        if ins is None:
            continue
        ins_before = ins[
            (ins["timestamp"] < o["timestamp"])
            & (ins["timestamp"] >= o["timestamp"] - in_win_td)
            & (ins["sender_account"] != o["receiver_account"])
            & (ins["sender_account"] != o["sender_account"])
        ]
        if ins_before["sender_account"].nunique() < min_senders:
            continue
        if o["timestamp"] - ins_before["timestamp"].max() > delay_td:
            continue
        in_sum = float(ins_before["amount"].sum())
        if in_sum <= 0:
            continue
        ratio = float(o["amount"]) / in_sum
        if not (ratio_lo <= ratio <= ratio_hi):
            continue
        in_idx_set = set(ins_before.index)
        if transit_by_second.get(j, set()) & in_idx_set:
            continue
        hits.add(j)
        events.append({
            "tx_idx": j,
            "tx_id": o["transaction_id"],
            "kind": "agg",
            "account": o["sender_account"],
            "related_tx_ids": list(ins_before["transaction_id"]),
            "count": int(ins_before["sender_account"].nunique()),
            "ratio": round(ratio, 4),
            "span_hours": round((o["timestamp"] - ins_before["timestamp"].min()).total_seconds() / 3600, 1),
            "delay_hours": round((o["timestamp"] - ins_before["timestamp"].max()).total_seconds() / 3600, 1),
        })

    # B. Split (1 -> N): помечается входящая операция i, инициатор — receiver[i]
    for i, r in v.iterrows():
        if r["amount"] < min_amount:
            continue
        nxt = by_s.get(r["receiver_account"])
        if nxt is None or r["sender_account"] == r["receiver_account"]:
            continue
        outs = nxt[
            (nxt["timestamp"] > r["timestamp"])
            & (nxt["timestamp"] <= r["timestamp"] + split_td)
            & ~nxt["receiver_account"].isin([r["sender_account"], r["receiver_account"]])
        ]
        if len(outs) < min_outs or outs["receiver_account"].nunique() < min_outs:
            continue
        out_sum = float(outs["amount"].sum())
        ratio = out_sum / float(r["amount"])
        if not (ratio_lo <= ratio <= ratio_hi):
            continue
        out_idx_set = set(outs.index)
        if transit_by_first.get(i, set()) & out_idx_set:
            continue
        hits.add(i)
        events.append({
            "tx_idx": i,
            "tx_id": r["transaction_id"],
            "kind": "split",
            "account": r["receiver_account"],
            "related_tx_ids": list(outs["transaction_id"]),
            "count": int(outs["receiver_account"].nunique()),
            "ratio": round(ratio, 4),
            "span_min": round((outs["timestamp"].max() - r["timestamp"]).total_seconds() / 60, 1),
        })

    return hits, events


def find_cycles(v, max_step_h=6, max_total_h=24, ratio_lo=0.70, ratio_hi=1.10,
                retain_lo=0.60, retain_hi=1.15, min_len=3, max_len=5, p75=None):
    """Ищет строгие хронологические циклы длиной 3–5 уникальных счетов.

    Дедупликация выполняется по кортежу transaction_id.
    Возвращает (hits, cycle_events).
    """
    hits = set()
    events = []
    if v.empty:
        return hits, events
    if p75 is None:
        p75 = v["amount"].quantile(0.75)

    v_sorted = v.sort_values("timestamp")
    tx_by_sender = {}
    for idx, r in v_sorted.iterrows():
        tx_by_sender.setdefault(r["sender_account"], []).append((idx, r))

    max_step_td = pd.Timedelta(hours=max_step_h)
    max_total_td = pd.Timedelta(hours=max_total_h)
    seen_keys = set()

    def record_cycle(path):
        key = tuple(r["transaction_id"] for _, r in path)
        if key in seen_keys:
            return
        first_amt = float(path[0][1]["amount"])
        last_amt = float(path[-1][1]["amount"])
        if first_amt <= 0:
            return
        retention = last_amt / first_amt
        if not (retain_lo <= retention <= retain_hi):
            return
        total_td = path[-1][1]["timestamp"] - path[0][1]["timestamp"]
        if total_td > max_total_td:
            return
        seen_keys.add(key)
        tx_indices = [idx for idx, _ in path]
        hits.update(tx_indices)
        accounts = [path[0][1]["sender_account"]] + [r["receiver_account"] for _, r in path]
        events.append({
            "tx_indices": tx_indices,
            "tx_ids": list(key),
            "accounts": accounts,
            "route": " → ".join(accounts),
            "initiator": accounts[0],
            "participants": accounts[1:-1],
            "length": len(path),
            "total_min": round(total_td.total_seconds() / 60, 1),
            "retention": round(retention, 4),
            "first_amount": first_amt,
            "last_amount": last_amt,
        })

    def dfs(path, start_acc, start_ts, visited):
        if len(path) >= max_len:
            return
        _, cur_r = path[-1]
        cur_ts = cur_r["timestamp"]
        cur_amt = float(cur_r["amount"])
        for nxt_idx, nxt_r in tx_by_sender.get(cur_r["receiver_account"], ()):
            dt = nxt_r["timestamp"] - cur_ts
            if dt <= pd.Timedelta(0) or dt > max_step_td:
                continue
            if nxt_r["timestamp"] - start_ts > max_total_td:
                continue
            ratio = float(nxt_r["amount"]) / cur_amt
            if not (ratio_lo <= ratio <= ratio_hi):
                continue
            rc = nxt_r["receiver_account"]
            if rc == start_acc and len(path) + 1 >= min_len:
                record_cycle(path + [(nxt_idx, nxt_r)])
            elif rc not in visited and len(path) + 1 < max_len:
                dfs(path + [(nxt_idx, nxt_r)], start_acc, start_ts, visited | {rc})

    for idx, r in v_sorted.iterrows():
        if float(r["amount"]) < p75:
            continue
        if r["sender_account"] == r["receiver_account"]:
            continue
        dfs([(idx, r)], r["sender_account"], r["timestamp"], {r["sender_account"], r["receiver_account"]})

    return hits, events


def analyze_full(raw, window_min=60):
    """Полный анализ: явно возвращает (out, clean, pairs, split_agg_events, cycle_events)."""
    out = raw.reset_index(drop=True).copy()
    df = out.copy()
    for c in TEXT:
        df[c] = df[c].fillna("").str.strip()
    df["timestamp"], tz_conflict, ts_warnings = parse_timestamps(df["timestamp"])
    df["amount"] = pd.to_numeric(df["amount"].map(parse_amount), errors="coerce")

    error = pd.Series("", index=df.index)
    for c in TEXT:
        error[df[c] == ""] += f"пустое {c}; "
    error[tz_conflict] += "смешанный часовой пояс; "
    error[df["timestamp"].isna() & ~tz_conflict] += "неверная дата; "
    error[~((df["amount"] > 0) & (df["amount"] < float("inf")))] += "неверная сумма; "
    error[(df["transaction_id"] != "") & df["transaction_id"].duplicated()] += "повтор ID; "
    v = df[error == ""].sort_values("timestamp")
    hits = {k: set() for k in RULES}
    pairs = []
    split_agg_events = []
    cycle_events = []
    structuring_events = []
    large_detail_by_tx = {}

    if not v.empty:
        p95, p75 = v["amount"].quantile([0.95, 0.75])
        hits["night"] = set(v.index[v["timestamp"].dt.hour < 6])
        if "sender_account_age_days" in v:
            age = pd.to_numeric(v["sender_account_age_days"], errors="coerce")
            hits["new"] = set(v.index[(age >= 0) & (age < 30) & (v["amount"] >= p75)])

        for _, g in v.groupby("sender_account"):
            for i, t in g["timestamp"].items():
                win = g[(g["timestamp"] >= t - pd.Timedelta("60min")) & (g["timestamp"] <= t)]
                if len(win) >= 5:
                    hits["burst"].update(win.index)
        for _, g in v.groupby("receiver_account"):
            for t in g["timestamp"]:
                win = g[(g["timestamp"] >= t - pd.Timedelta("24h")) & (g["timestamp"] <= t)]
                if win["sender_account"].nunique() >= 5:
                    hits["fan_in"].update(win.index)

        hits["structuring"], structuring_events = find_structuring_with_details(v, p75=p75)

        # large: исходное правило сохраняется полностью; дополнительно устраняем самоотравление медианы
        # во время burst/structuring только при наличии достаточной чистой истории (>= 3 операций вне серии).
        stats = v.groupby("sender_account")["amount"]
        orig_big = (v["amount"] > p95) | (
            (stats.transform("count") >= 5)
            & (v["amount"] >= 5 * stats.transform("median"))
            & (v["amount"] >= p75)
        )
        orig_large_set = set(v.index[orig_big])
        hits["large"] = set(orig_large_set)
        burst_or_struct = hits["burst"] | hits["structuring"]
        if burst_or_struct:
            affected_senders = set(v.loc[v.index.isin(burst_or_struct), "sender_account"])
            for _, g in v[v["sender_account"].isin(affected_senders)].groupby("sender_account"):
                in_bs_mask = g.index.isin(burst_or_struct)
                hist = g[~in_bs_mask]
                if len(hist) < LARGE_MIN_HIST_OUTSIDE_BURST:
                    continue
                hist_med = float(hist["amount"].median())
                if hist_med <= 0:
                    continue
                for idx, amt in g.loc[in_bs_mask, "amount"].items():
                    if idx in orig_large_set:
                        continue
                    if amt >= 5 * hist_med and amt >= p75:
                        hits["large"].add(idx)
                        large_detail_by_tx[idx] = (
                            f"В рамках всплеска/серии сумма в {amt / hist_med:.1f}× выше медианы отправителя "
                            f"вне серии ({_fmt_num(hist_med)}, {len(hist)} оп.) и не ниже 75-го процентиля."
                        )

        by_sender = dict(tuple(v.groupby("sender_account")))
        limit = pd.Timedelta(minutes=window_min)
        for i, r in v.iterrows():
            nxt = by_sender.get(r["receiver_account"])
            if nxt is None or r["sender_account"] == r["receiver_account"]:
                continue
            m = nxt[(nxt["timestamp"] > r["timestamp"]) & (nxt["timestamp"] <= r["timestamp"] + limit)
                    & nxt["amount"].between(0.7 * r["amount"], 1.1 * r["amount"])
                    & ~nxt["receiver_account"].isin([r["sender_account"], r["receiver_account"]])]
            for j in m.index:
                pairs.append((i, j))
                hits["transit"].update([i, j])

        hits["split_agg"], split_agg_events = find_split_agg(v, pairs=pairs, window_min=window_min, p75=p75)
        hits["cycle"], cycle_events = find_cycles(v, p75=p75)

    split_agg_by_tx = {}
    for ev in split_agg_events:
        split_agg_by_tx.setdefault(ev["tx_idx"], []).append(ev)

    cycle_by_tx = {}
    for ev in cycle_events:
        for tx_idx in ev["tx_indices"]:
            cycle_by_tx.setdefault(tx_idx, []).append(ev)

    struct_near_by_tx = {}
    for ev in structuring_events:
        nt = ev.get("near_threshold")
        if nt:
            for tx_idx in ev["tx_indices"]:
                struct_near_by_tx.setdefault(tx_idx, nt)

    transit_pairs_by_tx = {}
    for ti, tj in pairs:
        transit_pairs_by_tx.setdefault(ti, []).append((ti, tj))
        if tj != ti:
            transit_pairs_by_tx.setdefault(tj, []).append((ti, tj))

    scores, names, reasons = [], [], []
    for i in df.index:
        found = [k for k in RULES if i in hits[k]]
        has_transit = "transit" in found
        total_pts = 0
        row_reasons = []
        for k in found:
            if k == "cycle":
                pts = CYCLE_WITH_TRANSIT_POINTS if has_transit else RULES[k][1]
            else:
                pts = RULES[k][1]
            total_pts += pts
            if k == "large" and i in large_detail_by_tx:
                row_reasons.append(f"+{pts}: {large_detail_by_tx[i]}")
            elif k == "transit" and i in transit_pairs_by_tx:
                chain_texts = [format_transit_chain_text(df, ti, tj) for ti, tj in transit_pairs_by_tx[i]]
                row_reasons.append(f"+{pts}: {' / '.join(chain_texts)}.")
            elif k == "structuring" and i in struct_near_by_tx:
                nt_text = _format_near_threshold_text(struct_near_by_tx[i], capitalize=True)
                row_reasons.append(f"+{pts}: {RULES[k][2]} {nt_text}.")
            elif k == "split_agg" and i in split_agg_by_tx:
                ev_texts = []
                for ev in split_agg_by_tx[i]:
                    pct = ev["ratio"] * 100
                    if ev["kind"] == "agg":
                        ev_texts.append(
                            f"Сбор средств от {ev['count']} счетов за {ev['span_hours']:.1f} ч "
                            f"с выводом {pct:.0f}% суммы через {ev['delay_hours']:.1f} ч"
                        )
                    else:
                        ev_texts.append(
                            f"Разделение входящего перевода на {ev['count']} исходящих "
                            f"({pct:.0f}% суммы) за {ev['span_min']:.1f} мин"
                        )
                row_reasons.append(f"+{pts}: {' / '.join(ev_texts)}.")
            elif k == "cycle" and i in cycle_by_tx:
                ev_texts = []
                for ev in cycle_by_tx[i]:
                    pct = ev["retention"] * 100
                    ev_texts.append(
                        f"Операция входит в хронологический цикл из {ev['length']} счетов "
                        f"({ev['route']}) за {ev['total_min']:.1f} мин, сохранение {pct:.1f}% суммы"
                    )
                suffix = " (совпадает с транзитом: начислено +15 вместо +30)" if has_transit else ""
                row_reasons.append(f"+{pts}: {' / '.join(ev_texts)}{suffix}.")
            else:
                row_reasons.append(f"+{pts}: {RULES[k][2]}")
        scores.append(min(100, total_pts))
        names.append("; ".join(RULES[k][0] for k in found))
        reasons.append("; ".join(row_reasons))
    ok = error == ""
    out["risk_score"] = pd.Series(scores, index=df.index).where(ok).astype("Int64")
    out["risk_level"] = [level(s) if good else "Не оценено" for s, good in zip(scores, ok)]
    out["rules"] = names
    out["reasons"] = reasons
    out["data_error"] = error

    clean = df[ok].join(out[["risk_score", "risk_level", "rules", "reasons"]][ok])
    out.attrs["warnings"] = ts_warnings
    clean.attrs["warnings"] = ts_warnings
    return out, clean, pairs, split_agg_events, cycle_events


def analyze_with_events(raw, window_min=60):
    """Расширенный вариант analyze(): явно возвращает (out, clean, pairs, split_agg_events)."""
    out, clean, pairs, split_agg_events, _ = analyze_full(raw, window_min=window_min)
    return out, clean, pairs, split_agg_events


def analyze(raw, window_min=60):
    """Возвращает все строки файла; некорректные не получают оценку."""
    out, clean, pairs, _, _ = analyze_full(raw, window_min=window_min)
    return out, clean, pairs


SENDER_ONLY_RULES = {"new", "burst", "structuring"}
RECEIVER_ONLY_RULES = {"fan_in"}
RULE_NAME_TO_CODE = {v[0]: k for k, v in RULES.items()}


def _build_transit_roles(clean, pairs):
    """Определяет роль счёта в транзитных парах: инициатор, промежуточный узел, конечный получатель."""
    roles_by_tx_acc = {}
    if not pairs:
        return roles_by_tx_acc
    sender = clean["sender_account"]
    receiver = clean["receiver_account"]
    for i, j in pairs:
        if i not in sender.index or j not in sender.index:
            continue
        a, b, c = sender.loc[i], receiver.loc[i], receiver.loc[j]
        roles_by_tx_acc.setdefault((i, a), set()).add("initiator")
        roles_by_tx_acc.setdefault((i, b), set()).add("middle")
        roles_by_tx_acc.setdefault((j, b), set()).add("middle")
        roles_by_tx_acc.setdefault((j, c), set()).add("terminal")
    return roles_by_tx_acc


def _format_transit_roles(role_codes):
    labels = []
    if "middle" in role_codes:
        labels.append("Промежуточный узел транзита")
    if "initiator" in role_codes:
        labels.append("Инициатор транзита")
    if "terminal" in role_codes and "middle" not in role_codes and "initiator" not in role_codes:
        labels.append("Конечный получатель транзита")
    elif "terminal" in role_codes:
        labels.append("Конечный получатель транзита")
    return "; ".join(labels)


def _build_split_agg_roles(split_agg_events):
    """Определяет инициаторов событий split_agg: (tx_idx, account) -> {'agg' | 'split'}."""
    roles = {}
    if not split_agg_events:
        return roles
    for ev in split_agg_events:
        roles.setdefault((ev["tx_idx"], ev["account"]), set()).add(ev["kind"])
    return roles


def _build_cycle_roles(cycle_events):
    """Определяет роли в циклах отдельно от транзита: (tx_idx, account) -> {'initiator' | 'participant'}."""
    roles = {}
    if not cycle_events:
        return roles
    for ev in cycle_events:
        initiator = ev["initiator"]
        participants = set(ev["participants"])
        tx_indices = ev["tx_indices"]
        for pos, tx_idx in enumerate(tx_indices):
            if pos == 0 or pos == len(tx_indices) - 1:
                roles.setdefault((tx_idx, initiator), set()).add("initiator")
            if pos < len(participants):
                roles.setdefault((tx_idx, participants_acc := ev["participants"][pos]), set()).add("participant")
            if pos > 0 and pos - 1 < len(ev["participants"]):
                roles.setdefault((tx_idx, ev["participants"][pos - 1]), set()).add("participant")
    return roles


def _format_cycle_roles(role_codes):
    labels = []
    if "initiator" in role_codes:
        labels.append("Инициатор цикла")
    if "participant" in role_codes:
        labels.append("Участник цикла")
    return "; ".join(labels)


def _attributed_rules_for_account(acc, tx_idx, row, transit_roles_map, split_agg_roles_map, cycle_roles_map):
    """Возвращает (score, rule_codes, excluded_codes, tx_transit_roles, tx_sa_roles, tx_cycle_roles, cycle_pts)."""
    raw_names = [x for x in str(row["rules"]).split("; ") if x]
    raw_codes = [RULE_NAME_TO_CODE[n] for n in raw_names if n in RULE_NAME_TO_CODE]
    is_sender = row["sender_account"] == acc
    is_receiver = row["receiver_account"] == acc

    kept = []
    excluded = []
    tx_sa_roles = set(split_agg_roles_map.get((tx_idx, acc), ()))
    tx_cycle_roles = set(cycle_roles_map.get((tx_idx, acc), ()))
    for code in raw_codes:
        if code in SENDER_ONLY_RULES and not is_sender:
            excluded.append(code)
            continue
        if code in RECEIVER_ONLY_RULES and not is_receiver:
            excluded.append(code)
            continue
        if code == "split_agg" and not tx_sa_roles:
            excluded.append(code)
            continue
        if code == "cycle" and not tx_cycle_roles:
            excluded.append(code)
            continue
        kept.append(code)

    tx_transit_roles = set(transit_roles_map.get((tx_idx, acc), ()))
    if not tx_transit_roles and "transit" in kept:
        if is_sender and not is_receiver:
            tx_transit_roles.add("initiator")
        elif is_receiver and not is_sender:
            tx_transit_roles.add("terminal")

    has_transit = "transit" in kept
    cycle_pts = None
    total_pts = 0
    for k in kept:
        if k == "cycle":
            pts = CYCLE_WITH_TRANSIT_POINTS if has_transit else RULES[k][1]
            cycle_pts = pts
        else:
            pts = RULES[k][1]
        total_pts += pts
    op_score = min(100, total_pts)
    return op_score, kept, excluded, tx_transit_roles, tx_sa_roles, tx_cycle_roles, cycle_pts


def account_risk(clean, pairs=None, split_agg_events=None, cycle_events=None, window_min=60, structuring_events=None):
    """60% максимального риска + 40% среднего по 5 самым рискованным операциям.

    Атрибуция правил учитывает сторону операции:
    - new, burst, structuring относятся только к отправителю;
    - fan_in относится только к получателю;
    - split_agg относится к инициатору (agg -> отправитель вывода, split -> получатель входа);
    - cycle относится к участникам цикла с отдельной ролью cycle_role (инициатор / участник);
    - large, night, transit учитываются для вовлечённого счёта с указанием роли.
    """
    transit_roles_map = _build_transit_roles(clean, pairs)
    if split_agg_events is None and "rules" in clean.columns:
        sa_name = RULES["split_agg"][0]
        if clean["rules"].astype(str).str.contains(sa_name, regex=False).any():
            _, split_agg_events = find_split_agg(clean, pairs=pairs, window_min=window_min)
    split_agg_roles_map = _build_split_agg_roles(split_agg_events)

    if cycle_events is None and "rules" in clean.columns:
        cy_name = RULES["cycle"][0]
        if clean["rules"].astype(str).str.contains(cy_name, regex=False).any():
            _, cycle_events = find_cycles(clean)
    cycle_roles_map = _build_cycle_roles(cycle_events)

    if structuring_events is None and "rules" in clean.columns:
        st_name = RULES["structuring"][0]
        if clean["rules"].astype(str).str.contains(st_name, regex=False).any():
            _, structuring_events = find_structuring_with_details(clean)
    acc_struct_near = {}
    if structuring_events:
        for ev in structuring_events:
            nt = ev.get("near_threshold")
            if nt:
                acc_struct_near.setdefault(ev["sender_account"], []).append(nt)

    acc_cycles_info = {}
    if cycle_events:
        for ev in cycle_events:
            acc_cycles_info.setdefault(ev["initiator"], []).append(("initiator", ev))
            for p_acc in ev["participants"]:
                acc_cycles_info.setdefault(p_acc, []).append(("participant", ev))

    acc_entries = {}
    for tx_idx, row in clean.iterrows():
        s_acc = row["sender_account"]
        r_acc = row["receiver_account"]
        involved = (s_acc,) if s_acc == r_acc else (s_acc, r_acc)
        for acc in involved:
            acc_entries.setdefault(acc, []).append((tx_idx, row))

    rows = []
    for acc, entries in acc_entries.items():
        seen_tx = set()
        op_scores = []
        raw_tx_scores = []
        kept_codes = set()
        excluded_codes = set()
        acc_transit_roles = set()
        acc_sa_roles = set()
        acc_cycle_roles = set()
        acc_cycle_pts = set()
        role_flags = {k: set() for k in RULES}

        for tx_idx, row in entries:
            tx_id = row["transaction_id"]
            if tx_id in seen_tx:
                continue
            seen_tx.add(tx_id)
            op_score, kept, excluded, t_roles, sa_roles, cy_roles, cy_pts = _attributed_rules_for_account(
                acc, tx_idx, row, transit_roles_map, split_agg_roles_map, cycle_roles_map
            )
            op_scores.append(op_score)
            raw_tx_scores.append(int(row["risk_score"]))
            kept_codes.update(kept)
            excluded_codes.update(excluded)
            acc_transit_roles.update(t_roles)
            acc_sa_roles.update(sa_roles)
            acc_cycle_roles.update(cy_roles)
            if cy_pts is not None:
                acc_cycle_pts.add(cy_pts)
            side = "обе стороны" if (row["sender_account"] == acc and row["receiver_account"] == acc) else (
                "отправитель" if row["sender_account"] == acc else "получатель"
            )
            for code in kept:
                role_flags[code].add(side)

        scores_s = pd.Series(op_scores, dtype="float64")
        score = int(max(0, min(100, round(0.6 * scores_s.max() + 0.4 * scores_s.nlargest(5).mean()))))
        tx_max = max(raw_tx_scores) if raw_tx_scores else 0
        transit_role = _format_transit_roles(acc_transit_roles)
        cycle_role = _format_cycle_roles(acc_cycle_roles)

        ordered_kept = [k for k in RULES if k in kept_codes]
        explanation_parts = []
        for k in ordered_kept:
            name, pts, _ = RULES[k]
            sides = sorted(role_flags[k])
            if k == "transit" and transit_role:
                if acc_transit_roles == {"terminal"}:
                    explanation_parts.append(
                        f"{name} (+{pts}): конечный получатель транзитной цепочки (дальнейшую пересылку не выполнял)"
                    )
                else:
                    explanation_parts.append(f"{name} (+{pts}): {transit_role.lower()}")
            elif k == "cycle":
                pts_label = "/".join(f"+{p}" for p in sorted(acc_cycle_pts, reverse=True)) or f"+{pts}"
                cy_role_text = cycle_role.lower() if cycle_role else "участник цикла"
                cy_items = acc_cycles_info.get(acc, [])
                if cy_items:
                    _, first_ev = cy_items[0]
                    pct = first_ev["retention"] * 100
                    extra_cnt = f" (всего циклов: {len(cy_items)})" if len(cy_items) > 1 else ""
                    explanation_parts.append(
                        f"{name} ({pts_label}): {cy_role_text} замкнутого маршрута "
                        f"{first_ev['route']} за {first_ev['total_min']:.1f} мин, "
                        f"сохранение {pct:.1f}% суммы{extra_cnt}"
                    )
                else:
                    explanation_parts.append(f"{name} ({pts_label}): {cy_role_text}")
            elif k == "split_agg":
                sa_parts = []
                if "agg" in acc_sa_roles:
                    sa_parts.append("сбор средств и последующий вывод (N → 1 → 1)")
                if "split" in acc_sa_roles:
                    sa_parts.append("разделение крупного входящего перевода (1 → N)")
                explanation_parts.append(f"{name} (+{pts}): {', '.join(sa_parts) or ', '.join(sides)}")
            elif k == "structuring":
                nt_list = acc_struct_near.get(acc, [])
                if nt_list:
                    nt_texts = [_format_near_threshold_text(nt, capitalize=False) for nt in nt_list]
                    explanation_parts.append(
                        f"{name} (+{pts}): исходящая серия похожих переводов этого счёта ({' / '.join(nt_texts)})"
                    )
                else:
                    explanation_parts.append(f"{name} (+{pts}): исходящая серия похожих переводов этого счёта")
            elif k in SENDER_ONLY_RULES:
                explanation_parts.append(f"{name} (+{pts}): признак исходящих операций этого счёта")
            elif k in RECEIVER_ONLY_RULES:
                explanation_parts.append(f"{name} (+{pts}): признак входящих операций этого счёта")
            elif k == "large":
                if sides == ["получатель"]:
                    explanation_parts.append(f"{name} (+{pts}): получена крупная сумма (входящая операция)")
                elif sides == ["отправитель"]:
                    explanation_parts.append(f"{name} (+{pts}): отправлена крупная сумма (исходящая операция)")
                else:
                    explanation_parts.append(f"{name} (+{pts}): крупная сумма ({', '.join(sides)})")
            elif k == "night":
                if sides == ["получатель"]:
                    explanation_parts.append(f"{name} (+{pts}): входящая операция в ночное время (00:00–05:59)")
                elif sides == ["отправитель"]:
                    explanation_parts.append(f"{name} (+{pts}): исходящая операция в ночное время (00:00–05:59)")
                else:
                    explanation_parts.append(f"{name} (+{pts}): операция в ночное время ({', '.join(sides)})")
            else:
                explanation_parts.append(f"{name} (+{pts}): {', '.join(sides)}")

        excluded_names = [RULES[k][0] for k in RULES if k in excluded_codes and k not in kept_codes]
        if excluded_names:
            explanation_parts.append(
                f"Не учтены признаки контрагентов: {', '.join(excluded_names)}"
            )

        rows.append({
            "account": acc,
            "risk_score": score,
            "risk_level": level(score),
            "operations": len(op_scores),
            "flagged": int((scores_s >= 30).sum()),
            "rules": "; ".join(sorted(RULES[k][0] for k in kept_codes)),
            "transit_role": transit_role,
            "cycle_role": cycle_role,
            "account_explanation": "; ".join(explanation_parts),
            "tx_max_score": tx_max,
        })
    return pd.DataFrame(rows).sort_values(["risk_score", "flagged"], ascending=False)


def _escape_formula(value):
    if isinstance(value, str) and value.startswith(("=", "+", "-", "@", "\t", "\r")):
        if _PURE_NUMBER_RE.match(value):
            return value
        return "'" + value
    return value


def to_csv(df):
    safe = df.copy()
    for c in safe.columns:  # защита от формул в Excel без порчи служебных колонок (reasons) и чисел
        if c in SAFE_EXPORT_COLS:
            continue
        safe[c] = safe[c].map(_escape_formula)
    return safe.to_csv(index=False).encode("utf-8-sig")
