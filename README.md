# Capacity Cockpit

A lightweight capacity planning and workload visibility tool for finance teams and accounting firms.

Capacity Cockpit helps finance leaders answer practical questions such as:

- Who is overloaded this week?
- Do we have enough capacity to complete the month-end close on time?
- Which recurring tasks consume the most time?
- Where do we have unassigned work or hidden bottlenecks?

This starter rebuild focuses on a clean MVP: upload a team list and task list, then view weekly utilization, available capacity, and exception reports.

## Why this exists

Finance teams often run critical processes on spreadsheets, tribal knowledge, and inbox follow-ups. That makes it hard to see:

- team utilization across close, AP, AR, payroll, treasury, tax, and reporting
- bottlenecks before deadlines slip
- which tasks are unassigned or under-estimated
- whether new work can be absorbed without burnout

Capacity Cockpit brings those views together in one simple dashboard.

## MVP features

- Weekly capacity vs assigned work by team and by person
- Utilization flags for overloaded and near-capacity team members
- Unassigned work visibility
- Filters by team and week
- CSV upload support for quick experimentation
- Sample finance dataset included
- Exception export for overloaded items and unassigned tasks

## Project structure

```text
capacity-cockpit/
├── data/
│   ├── team_members.csv
│   └── tasks.csv
├── src/
│   └── capacity_cockpit/
│       ├── __init__.py
│       ├── data.py
│       └── metrics.py
├── tests/
│   └── test_metrics.py
├── streamlit_app.py
├── pyproject.toml
└── README.md
```

## Quick start

### 1. Create a virtual environment

```bash
python -m venv .venv
```

Activate it:

- Windows PowerShell:
```bash
.venv\Scripts\Activate.ps1
```

- macOS / Linux:
```bash
source .venv/bin/activate
```

### 2. Install dependencies

```bash
pip install -e .
```

### 3. Run the app

```bash
streamlit run streamlit_app.py
```

The app will open using the sample dataset by default. You can also upload your own CSV files from the sidebar.

## Sample data format

### `team_members.csv`

Required columns:

- `member_id`
- `member_name`
- `team`
- `role`
- `weekly_capacity_hours`

### `tasks.csv`

Required columns:

- `task_id`
- `task_name`
- `category`
- `team`
- `owner_id` (can be blank)
- `week_start`
- `estimated_hours`
- `priority`
- `status`

`week_start` should be in ISO date format like `2026-03-02`.

## Finance use cases

This rebuild includes examples for:

- month-end close
- AP payment runs
- bank reconciliation
- VAT return preparation
- payroll review
- management reporting
- audit support
- cash forecasting

## Next sensible upgrades

- role-based capacity assumptions
- recurring task templates
- scenario planning for new hires / resignations / leave
- entity-level views for multi-company teams
- SLA / due-date breach forecasting
- assignment optimization suggestions
- authentication and database persistence
- export to PDF or board pack summaries

## Notes

This is a reconstructed starter based on the earlier concept we discussed, not a recovered copy of any missing local code. It is meant to give you a solid, commit-ready base you can extend.

## License

Choose the license that fits how you want to share it.
