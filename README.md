# TRACE Lite

**Transparent, rule-based financial transaction analysis and graph investigation tool built with Python, Streamlit, Pandas, NetworkX, and Plotly.**

TRACE Lite helps analysts inspect tabular transfer datasets, surface potentially anomalous patterns with plain-language explanations, explore directional account networks, and flag items for manual review — without black-box scoring or automated enforcement decisions.

---

## Problem Statement

Financial operations and compliance analysts frequently review large exports of account-to-account transfers to identify patterns worth further investigation, such as sudden spikes, rapid pass-through transfers, circular routing, or repeated similar-value transfers. Reviewing raw CSV tables row by row makes it difficult to:

- prioritize which transactions and accounts deserve manual review first;
- trace multi-step relationships (transit chains and chronological cycles) across accounts;
- understand *why* a transaction or account was flagged without opaque scores;
- separate an account's own behavioral signals from those of its counterparties.

## Solution

TRACE Lite processes an uploaded CSV file locally in a multi-page Streamlit application and runs a transparent, deterministic pipeline:

1. **Validate and normalize** incoming CSV data (UTF-8 / CP1251 encodings, flexible amount formats such as `1000`, `1,000`, `1 000`, `1 234,50`, `1,234.50`, and timezone-aware / ambiguous timestamp checks).
2. **Score each transaction** from `0` to `100` across **9 explainable rules** with explicit point contributions and plain-language reasons.
3. **Attribute risk to accounts** based on the account's actual role (sender, receiver, intermediary, initiator, or participant) so counterparty-only signals are not falsely blamed on the opposite side.
4. **Visualize transfer networks** using directed ego-graphs (depth 1–3), transit chain highlighting, chronological cycle detection, and optional Louvain structural community detection.
5. **Support Human-in-the-Loop review** by allowing analysts to navigate seamlessly from a transaction to its sender/receiver accounts and graph, mark items for manual review, and export annotated results.

---

## Key Features

- **CSV Upload & Data Quality Checks** — accepts UTF-8 (including BOM) or CP1251 CSV files, auto-detects delimiters, reports row-level validation errors (`data_error`) and timestamp warnings, and retains invalid rows in the full export.
- **9 Anomaly Detection Rules** — transparent weighted heuristics covering large amounts, night activity, transfer bursts, rapid transit chains, new accounts, fan-in aggregation, structuring (with optional near-round-threshold context), split/aggregation flows, and chronological cycles.
- **Explainable Risk Score (`0–100`)** — capped sum of triggered rule points mapped to three tiers: **Low** (`0–29`), **Medium** (`30–59`), and **High** (`60–100`).
- **Detailed Rule Explanations** — every flagged transaction lists the exact point contribution and rationale for each triggered rule, including detailed transit chain summaries (transaction IDs, intermediary, next receiver, amounts, ratio, and interval in minutes; missing values are labeled rather than fabricated).
- **Role-Aware Account Risk Analysis** — scores accounts as `60%` of their highest role-attributed operation risk plus `40%` of the average of their top 5 role-attributed operations, separating `transit_role` and `cycle_role` and explicitly listing excluded counterparty rules.
- **Interactive Connection Graph & Transit Chains** — directed NetworkX + Plotly ego-graphs (`depth 1–3`) with account search, `All edges / Main edges` toggle, subgraph trimming (`MAX_NODES = 200`, `MAX_EDGES = 900`) preserving cycle/transit priority, directional arrowheads, and hover details.
- **Chronological Cycle Detection** — identifies strict time-ordered cycles of 3–5 unique accounts (`≤ 6 h` per hop, `≤ 24 h` total, step ratio `0.70–1.10`, total retention `0.60–1.15`, starting transfer `≥ P75`), awarding `+15` instead of `+30` when overlapping with a transit hit.
- **Louvain Community Detection** — separate **Communities** page using `networkx.community.louvain_communities` to display structural groups across three visual modes (*Overview*, *Selected community* with account highlighting, and *Inter-community flows*). Does not affect Risk Score or rules.
- **Human-in-the-Loop Analyst Workflow** — one-click navigation from a transaction card to its sender/receiver accounts and graph with filter-preserving return, plus manual review checkboxes for transactions and accounts with a live sidebar counter. No automated blocking or guilt verdicts.
- **CSV Export (`results.csv`)** — downloads the complete analyzed table (all rows, 13 columns, UTF-8 with BOM) with spreadsheet formula-injection protection that preserves `reasons` strings intact.

---

## Screenshots

Captured from the running Streamlit app in Google Chrome against the synthetic demo dataset (`transactions.csv`).

### Dashboard
![TRACE Lite Dashboard](docs/screenshots/dashboard.png)

### Transactions & Workflow Navigation
![TRACE Lite Transactions detail and navigation buttons](docs/screenshots/transactions.png)

### Connection Graph & Cycle Tables
![TRACE Lite Connection Graph with cycle highlight and route tables](docs/screenshots/graph.png)

### Louvain Communities (Desktop & Mobile)
| Desktop (`1440×900`) | Mobile (`390×844`) |
| :---: | :---: |
| ![TRACE Lite Louvain Communities Overview](docs/screenshots/communities.png) | ![TRACE Lite Louvain Communities Mobile](docs/screenshots/communities-mobile.png) |

---

## Anomaly Detection Rules

All rule definitions and point weights come directly from `analysis.py`. The total transaction `risk_score` is `min(100, sum(triggered_points))`.

| Code | Rule (UI name) | Points | Summary Logic | Account Attribution |
| --- | --- | :---: | --- | --- |
| `large` | Крупный перевод | `+30` | Amount in top 5% (`> P95`), **or** `≥ 5×` sender median (with `≥ 5` ops) and `≥ P75`, **or** inside burst/structuring `≥ 5×` sender median outside the burst/series (with `≥ 3` independent ops). | Sender & receiver |
| `night` | Ночная операция | `+10` | Local timestamp between `00:00:00` and `05:59:59`. | Sender & receiver |
| `burst` | Всплеск активности | `+20` | Sender makes `≥ 5` outgoing transfers within a rolling 60-minute window. | Sender only |
| `transit` | Транзит средств | `+35` | Account receives funds and sends `70–110%` to a third account within the configurable transit window (default `60` min). | Role-tracked (`initiator`, `middle`, `terminal`) |
| `new` | Новый счёт, заметная сумма | `+20` | `sender_account_age_days < 30` and `amount ≥ P75` (optional column). | Sender only |
| `fan_in` | Много источников | `+20` | Receiver gets transfers from `≥ 5` unique senders within a rolling 24-hour window. | Receiver only |
| `structuring` | Серийное дробление (структурирование) | `+30` | Same directed pair `sender → receiver` makes `≥ 4` transfers in 6 h with `CV ≤ 0.15` and total `≥ 2 × P75`. Adds a neutral near-round-threshold note (no extra points) if `≥ 80%` fall in `[0.95T, T)` of a round reference value. | Sender only |
| `split_agg` | Сбор или разделение средств | `+30` | **Aggregation (`N → 1 → 1`):** `≥ 3` senders in 48 h, output `≥ 2 × P75` (`70–110%` of inflows) within 6 h. **Split (`1 → N`):** inflow `≥ 2 × P75` distributed to `≥ 2` distinct receivers (`70–110%`) within the transit window, excluding returns. Deduplicated against identical `transit` pairs. | Initiator only (aggregator / splitter) |
| `cycle` | Циклический маршрут | `+30` / `+15` | Strict chronological cycle of 3–5 unique accounts (`≤ 6 h` step, `≤ 24 h` total, step ratio `0.70–1.10`, retention `0.60–1.15`, first transfer `≥ P75`). Awards `+15` instead of `+30` when the transaction also triggers `transit`. | Role-tracked (`initiator` / `participant`) |

> Note: The application UI is currently localized in Russian (`Dashboard`, `Транзакции`, `Счета`, `Граф связей`, `Сообщества`, `Правила`).

---

## Technology Stack

- **Language:** Python 3.12 (tested on `3.12.10`)
- **UI Framework:** Streamlit (`>=1.69`)
- **Data Processing:** Pandas (`>=3.0`)
- **Graph & Community Analysis:** NetworkX (`>=3.7`)
- **Visualization:** Plotly (`>=7.3`)

See [requirements.txt](requirements.txt) for exact package specifications. No paid APIs, external services, or LLMs are used.

---

## Project Structure

```text
TRACE-Lite/
├── app.py                          # Main Streamlit app (6 pages, navigation state, analyst workflow)
├── analysis.py                     # CSV parsing, validation, 9 detection rules, scoring, account attribution, export
├── graph.py                        # NetworkX directed graph, trimming, edge filtering, Louvain communities, Plotly figures
├── ui.py                           # Dark FinTech theme CSS, KPI/score/rule cards, legends, table helpers
├── requirements.txt                # Python dependencies
├── transactions.csv                # Synthetic demo dataset (1,000 rows, 205 accounts)
├── results.csv                     # Precomputed 2-column submission output (transaction_id, risk_score)
├── TRACE_Lite_Analyst_Report.pdf   # Summary analyst PDF report with limitations
├── .streamlit/
│   └── config.toml                 # Streamlit dark theme configuration
├── docs/
│   └── screenshots/                # Screenshots referenced by this README
└── README.md                       # Project documentation
```

---

## Installation

1. Ensure **Python 3.12** (or compatible Python 3.10+) is installed.
2. Create and activate a virtual environment:

   **Windows (PowerShell):**
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   ```

   **macOS / Linux:**
   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   ```

3. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```

---

## Run Application

From the project root directory, run:

```bash
streamlit run app.py
```

By default, Streamlit opens the app locally at `http://localhost:8501`. To use a custom port:

```bash
streamlit run app.py --server.port 8502
```

Then upload `transactions.csv` (or any compatible CSV file) using the sidebar uploader and optionally adjust the transit window slider (`10–360` minutes; default `60`).

---

## Input CSV Format

The uploader accepts UTF-8 (with or without BOM) and CP1251 CSV files. Column names are matched case-insensitively and must be unique.

### Required Columns

| Column | Description |
| --- | --- |
| `transaction_id` | Unique identifier for each transfer (string). |
| `timestamp` | Date and time of the transfer. Mixed timezone-aware and naive timestamps are flagged; ambiguous date formats generate a warning. |
| `sender_account` | Originating account identifier. |
| `receiver_account` | Destination account identifier. |
| `amount` | Positive transfer amount. Supports `1000`, `1,000`, `1 000`, `1 234,50`, `1,234.50`. |

### Optional Columns

| Column | Description |
| --- | --- |
| `channel` | Payment channel (displayed for context only; not scored). |
| `city` | City label (displayed for context only; not scored). |
| `sender_account_age_days` | Age of the sender account in days; enables the `new` rule when `< 30` and `amount ≥ P75`. |

---

## Output

TRACE Lite produces two distinct CSV formats with the exact same `risk_score` calculation:

1. **Repository submission file — `results.csv` (2 columns, UTF-8 without BOM)**
   - Columns: `transaction_id,risk_score`
   - Rows: `1,000` (all rows from the demo `transactions.csv`, `0` missing values, integer scores in `[0, 100]`).
2. **Interactive sidebar export — downloaded as `results.csv` (13 columns, UTF-8 with BOM)**
   - Preserves all input columns plus:
     `risk_score`, `risk_level`, `rules`, `reasons`, `data_error`.
   - Formula-injection escaping (`=`, `+`, `-`, `@`, `\t`, `\r`) is applied to non-exempt text columns while keeping `reasons`, `rules`, `risk_level`, `data_error`, and numeric strings intact.

### Reference Output on Included Demo Dataset (`transactions.csv`, `window = 60` min)

- **Transactions:** `1,000` valid rows (`2026-11-01` to `2026-11-30`), `205` unique accounts, `800` directed edges.
- **Transaction risk distribution:** `888` Low (`0–29`), `65` Medium (`30–59`), `47` High (`60–100`), including `21` transactions with `risk_score >= 70` (mean `7.79`, max `85`).
- **Account risk distribution:** `152` Low, `23` Medium, `30` High.
- **Network patterns:** `24` transit pairs, `3` split/aggregation events, `2` chronological cycles, `13` Louvain communities (modularity `0.360`).

---

## Ethics, Limitations & Responsible Use

- **Synthetic Demo Data:** `transactions.csv` contains synthetic demonstration records and does not include real customer personal data, bank account numbers, or API credentials.
- **Not Proof of Fraud:** A high Risk Score or community membership indicates a statistical or structural pattern worth reviewing — **not** proof of fraud, collusion, or wrongdoing. Legitimate events (for example, a large transfer to purchase a vehicle, merchant collections, or business netting) can trigger rules.
- **Human-in-the-Loop Only:** TRACE Lite does not automatically block accounts, freeze funds, or issue guilt verdicts. Analysts can mark transactions or accounts for manual review, and all final decisions must be made by a human.
- **No Ground-Truth Evaluation:** Because the demonstration dataset does not include verified ground-truth fraud labels, this project **cannot and does not claim** validated precision, recall, F1 score, or real-world detection accuracy.
- **Fairness Considerations:** `channel` and `city` are used strictly for display and are excluded from scoring. Account age (`sender_account_age_days < 30`) never acts alone — it only triggers in combination with `amount ≥ P75` and contributes at most `+20` points.
- **Community Interpretation:** Louvain communities reflect structural density in the transfer graph only; they do not imply shared ownership or suspicious intent.

---

## Team

**Team name:** Aqqu

| Name | Role | Contributions |
| --- | --- | --- |
| Nursultan Akhmetov (Ахметов Нурсултан) | Team Lead, Frontend, Backend, Design | Built the working web application according to the hackathon criteria. |
| Yerasyl Uzembay (Узембай Ерасыл) | Testing, Pitch, Presentation | Tested the application and created the demonstration video. |
