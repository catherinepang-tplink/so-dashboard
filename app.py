# ============================================================
# SECTION 1: IMPORT LIBRARIES AND CONFIGURE DASHBOARD
# Purpose: Import the required libraries, configure the
# dashboard appearance, and locate the processed SO data.
# ============================================================

import streamlit as st
import streamlit.components.v1 as components
import plotly.io as pio
import duckdb
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import numpy as np

from pathlib import Path

# Configure browser page
st.set_page_config(
    page_title="SO Analytics Dashboard",
    page_icon="📊",
    layout="wide",
    initial_sidebar_state="expanded"
)

# Dashboard title
st.title("Sell-Out Analytics Dashboard")

st.caption("Historical SO Performance & Model Analysis")

# Define processed data location
BASE_DIR = Path(__file__).resolve().parent
# ============================================================
# DATA SOURCE CONFIGURATION
# Purpose: Use the optimized production dataset when available.
# Otherwise, use local data or simulated demo data.
# ============================================================

PUBLISH_DATA_PATH = BASE_DIR / "publish_data" / "SO.parquet"

LOCAL_DATA_PATH = BASE_DIR / "processed_data" / "SO.parquet"

DEMO_DATA_PATH = BASE_DIR / "demo_data" / "SO_demo.parquet"

if PUBLISH_DATA_PATH.exists():
    DATA_PATH = PUBLISH_DATA_PATH

elif LOCAL_DATA_PATH.exists():
    DATA_PATH = LOCAL_DATA_PATH

else:
    DATA_PATH = DEMO_DATA_PATH
    st.warning("Demo Mode — Simulated Sales Data")
    
# ============================================================
# SECTION 2: CREATE DATABASE QUERY ENGINE
# Purpose: Execute SQL queries directly against the Parquet
# file without loading the entire dataset into memory.
# Cache query results to improve dashboard performance.
# ============================================================

@st.cache_data(show_spinner=False)
def run_query(query, params, data_version):

    with duckdb.connect() as con:

        con.read_parquet(
            str(DATA_PATH)
        ).create_view("SO_RAW")
        con.execute("""
            CREATE VIEW SO AS SELECT * REPLACE (
                CASE WHEN UPPER(TRIM("Department Total")) IN ('CEBU','CEBU(KASA)','CEBU(TAPO)') THEN 'CEBU'
                WHEN "Department Total" IS NULL OR UPPER(TRIM("Department Total")) IN ('0','','N/A','NULL','NAN') THEN 'UNMAPPED'
                ELSE UPPER(TRIM("Department Total")) END AS "Department Total"
            ) FROM SO_RAW
        """)

        return con.execute(query, params).df()


# Use the file modification time to identify data updates
data_version = (str(DATA_PATH), DATA_PATH.stat().st_mtime_ns)

# ============================================================
# SECTION 3: RETRIEVE DASHBOARD FILTER OPTIONS
# Purpose: Retrieve unique model names, accounts, business
# units, categories, and available dates from the database.
# Filter options automatically update when new data arrives.
# ============================================================

# Retrieve model names
models = run_query(
    """
    SELECT DISTINCT Model
    FROM SO
    WHERE Model IS NOT NULL
    ORDER BY Model
    """,
    [],
    data_version
)["Model"].tolist()

# Retrieve accounts
accounts = run_query(
    """
    SELECT DISTINCT Account
    FROM SO
    WHERE Account IS NOT NULL
    ORDER BY Account
    """,
    [],
    data_version
)["Account"].tolist()

# Retrieve business units
business_units = run_query(
    """
    SELECT DISTINCT "Department Total" AS BU
    FROM SO
    WHERE "Department Total" IS NOT NULL
    ORDER BY BU
    """,
    [],
    data_version
)["BU"].tolist()

# Retrieve product categories
categories = run_query(
    """
    SELECT DISTINCT "Category-CTM" AS Category
    FROM SO
    WHERE "Category-CTM" IS NOT NULL
    ORDER BY Category
    """,
    [],
    data_version
)["Category"].tolist()

# Retrieve available date range
date_range = run_query(
    """
    SELECT
        MIN(Date) AS Min_Date,
        MAX(Date) AS Max_Date
    FROM SO
    """,
    [],
    data_version
)

min_date = pd.Timestamp(
    date_range.loc[0, "Min_Date"]
).date()

max_date = pd.Timestamp(
    date_range.loc[0, "Max_Date"]
).date()

# ============================================================
# SECTION 4: CREATE INTERACTIVE DASHBOARD FILTERS
# Purpose: Allow users to select custom date ranges,
# models, accounts, business units, product categories,
# sales metrics, and time granularity.
# Empty selections include all available values.
# ============================================================

st.sidebar.header("Analysis Filters")

# Default start date: first day of latest available month
default_start = max(
    min_date,
    max_date.replace(day=1)
)

# Date range selection
start_date = st.sidebar.date_input(
    "Start Date",
    value=default_start,
    min_value=min_date,
    max_value=max_date
)

end_date = st.sidebar.date_input(
    "End Date",
    value=max_date,
    min_value=min_date,
    max_value=max_date
)

st.sidebar.divider()

# Account filter
selected_accounts = st.sidebar.multiselect(
    "Account",
    options=accounts
)

# Business unit filter
selected_bu = st.sidebar.multiselect(
    "Business Unit",
    options=business_units
)

# Product category filter
selected_categories = st.sidebar.multiselect(
    "Product Category",
    options=categories
)

# Searchable model filter
selected_models = st.sidebar.multiselect(
    "Model",
    options=models,
    placeholder="Search or select model names"
)

st.sidebar.caption(
    "Leave filters empty to include all values."
)

st.sidebar.divider()

# Use SO Units as the default metric for all calculations
metric = "Units"

# Select time granularity
granularity = st.sidebar.radio(
    "Time Granularity",
    ["Daily", "Weekly", "Monthly", "Quarterly", "Yearly"],
    index=2
)

# Chart label settings (shared by both draggable charts)
st.sidebar.divider()
st.sidebar.subheader("Chart Label Settings")
leader_line_threshold = st.sidebar.slider(
    "Leader line distance (pixels)",
    min_value=0,
    max_value=200,
    value=60,
    step=5,
    help="Show the connecting line when a label is at least this far from its data point. Zero always shows the line."
)

# Prevent invalid date selections
if start_date > end_date:
    st.error("Start Date must be before or equal to End Date.")
    st.stop()

# Display available data period
st.sidebar.divider()

st.sidebar.caption(
    f"Available data: {min_date} to {max_date}"
)

# ============================================================
# SECTION 5: GENERATE DYNAMIC SQL FILTERS
# Purpose: Convert dashboard selections into SQL conditions.
# All subsequent calculations will use these same filters,
# ensuring that tables, graphs, and metrics remain consistent.
# ============================================================

conditions = [
    "Date >= ?",
    "Date < CAST(? AS DATE) + INTERVAL 1 DAY"
]

params = [start_date, end_date]


# Function to add optional filters
def add_filter(column, values):

    if values:

        placeholders = ", ".join(
            ["?"] * len(values)
        )

        conditions.append(
            f'"{column}" IN ({placeholders})'
        )

        params.extend(values)


# Apply selected filters
add_filter("Account", selected_accounts)
add_filter("Department Total", selected_bu)
add_filter("Category-CTM", selected_categories)
add_filter("Model", selected_models)

# Combine all SQL conditions
where_clause = " AND ".join(conditions)

# Reuse non-date filters for historical queries

def historical_params(first, last):
    return [first, last] + params[2:]


def period_available(first, last):
    return min_date <= first <= last <= max_date


def growth(current, previous):
    return ((current - previous) / previous * 100
            if pd.notna(previous) and previous > 0 else np.nan)


def comparison_dates(months):
    first = pd.Timestamp(start_date)
    last = pd.Timestamp(end_date)
    offset = pd.DateOffset(months=months)
    previous_first = first - offset
    previous_last = last - offset
    # Compare full calendar months to full calendar months.
    if first.day == 1 and last.is_month_end:
        previous_last = previous_last + pd.offsets.MonthEnd(0)
    return previous_first.date(), previous_last.date()


yoy_dates = comparison_dates(12)
monthly_selection = (start_date.year, start_date.month) == (end_date.year, end_date.month)
mom_dates = comparison_dates(1) if monthly_selection else None


# Map time granularity to DuckDB date functions
period_mapping = {
    "Daily": "day",
    "Weekly": "week",
    "Monthly": "month",
    "Quarterly": "quarter",
    "Yearly": "year"
}

period = period_mapping[granularity]

# ============================================================
# SECTION 6: CALCULATE SUMMARY PERFORMANCE METRICS
# Purpose: Calculate total SO units, daily average SO,
# number of models, and selected calendar days.
# All calculations are based on the selected filters.
# ============================================================

summary_query = f"""
SELECT
    COALESCE(SUM(Units), 0) AS Total_Units,
    COUNT(DISTINCT Model) AS Model_Count
FROM SO
WHERE {where_clause}
"""

summary = run_query(
    summary_query,
    params,
    data_version
).iloc[0]

# Extract summary values
total_units = summary["Total_Units"]
model_count = summary["Model_Count"]

# Calculate the number of selected calendar days
days = (end_date - start_date).days + 1

# Calculate average daily SO
daily_avg = total_units / days

# Display KPI cards
col1, col2, col3, col4 = st.columns(4)

col1.metric(
    "Total SO Units",
    f"{total_units:,.0f}"
)

col2.metric(
    "Daily Average SO",
    f"{daily_avg:,.1f}"
)

col3.metric(
    "Models",
    f"{model_count:,.0f}"
)

col4.metric(
    "Selected Days",
    f"{days:,}"
)

# Historical KPI comparisons

def historical_total(bounds):
    if bounds is None or not period_available(*bounds):
        return np.nan
    return run_query(summary_query, historical_params(*bounds), data_version).iloc[0]["Total_Units"]


def show_growth_card(column, label, bounds):
    previous = historical_total(bounds)
    change = growth(total_units, previous)
    column.metric(label, f"{change:+.1f}%" if pd.notna(change) else "N/A")
    if bounds:
        column.caption(f"vs. {bounds[0]} to {bounds[1]}")
    else:
        column.caption("Select dates within one calendar month.")


yoy_col, mom_col = st.columns(2)
show_growth_card(yoy_col, "YoY Growth", yoy_dates)
show_growth_card(mom_col, "MoM Growth", mom_dates)

st.divider()

# ============================================================
# SECTION 7: CALCULATE MODEL-LEVEL SO PERFORMANCE
# Purpose: Calculate total SO units and daily average SO
# for each model within the selected date range.
# Multiple ASINs belonging to the same model are combined.
# ============================================================

model_query = f"""
SELECT
    Model,

    SUM(Units) AS SO_Units,

    ROUND(
        SUM(Units) / {days},
        2
    ) AS Daily_Avg_SO

FROM SO

WHERE {where_clause}

GROUP BY Model

ORDER BY SO_Units DESC
"""

model_df = run_query(
    model_query,
    params,
    data_version
)

# Add historical units and growth to the model summary.
# Keep the original model_df for the existing comparison chart.
model_growth_df = model_df.copy()
for label, bounds in [("YoY", yoy_dates), ("MoM", mom_dates)]:
    prior_col = f"{label}_Prior_SO"
    growth_col = f"{label}_Growth"
    if bounds is not None and period_available(*bounds):
        prior = run_query(f"""
            SELECT Model, SUM(Units) AS {prior_col}
            FROM SO WHERE {where_clause} GROUP BY Model
        """, historical_params(*bounds), data_version)
        model_growth_df = model_growth_df.merge(prior, on="Model", how="outer")
        model_growth_df[prior_col] = model_growth_df[prior_col].fillna(0)
        model_growth_df["SO_Units"] = model_growth_df["SO_Units"].fillna(0)
        model_growth_df["Daily_Avg_SO"] = model_growth_df["Daily_Avg_SO"].fillna(0)
        model_growth_df[growth_col] = [growth(a, b) for a, b in zip(
            model_growth_df["SO_Units"], model_growth_df[prior_col])]
    else:
        model_growth_df[prior_col] = np.nan
        model_growth_df[growth_col] = np.nan
# A model added by the second merge had no rows in the first period.
for label, bounds in [("YoY", yoy_dates), ("MoM", mom_dates)]:
    if bounds is not None and period_available(*bounds):
        model_growth_df[f"{label}_Prior_SO"] = model_growth_df[f"{label}_Prior_SO"].fillna(0)
model_growth_df = model_growth_df.sort_values("SO_Units", ascending=False)

# ============================================================
# SECTION 8: CREATE OVERALL SO TREND GRAPH
# Purpose: Visualize total SO performance over time.
# The graph automatically responds to date selections,
# model selections, sales metrics, and time granularity.
# ============================================================

trend_query = f"""
SELECT
    DATE_TRUNC('{period}', Date) AS Period,
    SUM({metric}) AS SO

FROM SO

WHERE {where_clause}

GROUP BY Period

ORDER BY Period
"""

trend_df = run_query(
    trend_query,
    params,
    data_version
)

st.subheader("Overall SO Trend")

fig = px.line(
    trend_df,
    x="Period",
    y="SO",
    markers=True,
    labels={
        "Period": "Date",
        "SO": f"SO {metric}"
    }
)

fig.update_layout(
    template="plotly_white",
    hovermode="x unified",
    height=400
)

# Render editable annotations directly in a Plotly iframe, bypassing
# Streamlit's native chart wrapper. Drag the text, not the arrow tip.
def draggable_chart(fig, height, zero_units=False):
    for ann in fig.layout.annotations:
        ann.arrowcolor = "#000000" if np.hypot(ann.ax or 0, ann.ay or 0) >= leader_line_threshold else "rgba(0,0,0,0)"
    script = r"""
    const gd = document.getElementById('{plot_id}');
    let busy = false;
    gd.on('plotly_relayout', function(event) {
        if (busy) return;
        const patch = {};
        (gd.layout.annotations || []).forEach((a, i) => {
            const color = Math.hypot(a.ax || 0, a.ay || 0) >= LEADER_THRESHOLD ? '#000000' : 'rgba(0,0,0,0)';
            if (a.arrowcolor !== color) patch[`annotations[${i}].arrowcolor`] = color;
        });
        if (ZERO_UNITS && Object.keys(event).some(k => k.startsWith('yaxis.range') || k === 'yaxis.autorange')) {
            const range = gd._fullLayout.yaxis.range;
            if (range[0] !== 0 || range[1] <= 0) {
                patch['yaxis.range'] = [0, Math.max(range[1], 1)];
                patch['yaxis.autorange'] = false;
            }
        }
        if (Object.keys(patch).length) {
            busy = true;
            Plotly.relayout(gd, patch).finally(() => { busy = false; });
        }
    });
    """.replace("ZERO_UNITS", "true" if zero_units else "false").replace("LEADER_THRESHOLD", str(int(leader_line_threshold)))
    config = dict(editable=True, responsive=True, displaylogo=False,
                  edits=dict(annotationPosition=True, annotationTail=True,
                             annotationText=False, axisTitleText=False,
                             legendPosition=False, legendText=False,
                             titleText=False, shapePosition=False,
                             colorbarPosition=False, colorbarTitleText=False))
    html = pio.to_html(fig, full_html=True, include_plotlyjs=True,
                       config=config, default_width="100%", default_height=f"{height}px",
                       post_script=script)
    html = html.replace("<body>", '<body style="margin:0;padding:0">', 1)
    components.html(html, height=height + 12, scrolling=False)


def compact_axis(fig, axis_name, values, revenue=False):
    # Keep raw plotted values and hover quantities; scale only visible labels.
    vals = np.asarray(values, dtype=float).ravel()
    vals = vals[np.isfinite(vals)]
    threshold = 1_000_000 if revenue else 1_000
    scale = threshold if vals.size and np.max(np.abs(vals)) >= threshold else 1
    suffix = " (M)" if revenue and scale > 1 else " (K)" if scale > 1 else ""
    prefix = "$" if revenue else ""
    axis = fig.layout[axis_name]
    axis.title.text = ("SO Revenue" if revenue else "SO Units") + suffix
    if scale > 1 and axis.range is not None:
        lo, hi = map(float, axis.range)
        raw_step = (hi - lo) / 6
        magnitude = 10 ** np.floor(np.log10(max(raw_step, 1)))
        step = next((v * magnitude for v in (1, 2, 5, 10) if v * magnitude >= raw_step), 10 * magnitude)
        ticks = np.arange(np.ceil(lo / step) * step, hi + step * 1e-8, step)
        axis.update(tickmode="array", tickvals=ticks,
                    ticktext=[f"{prefix}{v / scale:,.1f}".removesuffix(".0") for v in ticks], tickprefix="")
    # All annotations on this axis are quantity labels; preserve MTD dates.
    ref = "y2" if axis_name == "yaxis2" else "y"
    for ann in fig.layout.annotations:
        if (ann.yref or "y") != ref:
            continue
        text = ann.text or ""
        before = text.split(": ", 1)[0] + ": " if ": " in text else ""
        after = "<br>" + text.split("<br>", 1)[1] if "<br>" in text else ""
        number = float(ann.y) / scale
        # One decimal in compact mode avoids rounding small MTD values to zero.
        formatted = (f"{number:,.1f}".removesuffix(".0") if scale > 1 else f"{number:,.0f}")
        ann.text = before + prefix + formatted + after
        ann.captureevents = True
        ann.font.color = "#000000"

# Draggable SO quantity labels above each trend point.
for row in trend_df.itertuples(index=False):
    if pd.notna(row.SO):
        fig.add_annotation(
            x=row.Period, y=row.SO,
            text=f"{row.SO:,.0f}",
            showarrow=True, arrowhead=0, ax=0, ay=-14,
            arrowcolor="#000000", arrowwidth=1, standoff=3,
            font=dict(size=11, color="#000000")
        )

trend_values = trend_df["SO"].dropna().astype(float)
if not trend_values.empty:
    lo, hi = trend_values.min(), trend_values.max()
    span = max(hi - lo, abs(hi) * 0.1, 1)
    fig.update_yaxes(range=[0 if metric == "Units" else lo - 0.10 * span, max(hi + 0.22 * span, 1)])

compact_axis(fig, "yaxis", trend_values, revenue=(metric == "Revenue"))
draggable_chart(fig, 400, zero_units=(metric == "Units"))
st.caption("Drag data labels to reposition them. Positions may reset when filters change or the page reloads.")

# ============================================================
# SECTION 8A: MONTHLY YOY COMPARISON INCLUDING LATEST MTD
# ============================================================
st.subheader("Monthly SO — Year-over-Year Comparison")
cutoff = pd.Timestamp(max_date)
year = cutoff.year
prior_year = year - 1
st.caption(f"Data through {cutoff:%m/%d/%Y}. Both date filters are ignored for this chart; all product filters apply.")

# Retrieve daily totals once, including the prior year's full month.
first = pd.Timestamp(year=prior_year, month=1, day=1)
schema = run_query("DESCRIBE SO", [], data_version)
has_revenue = "Revenue" in schema["column_name"].tolist()
revenue_sql = ", SUM(Revenue) AS Revenue, COUNT(*) - COUNT(Revenue) AS Missing_Revenue" if has_revenue else ""
monthly_daily = run_query(f"""
    SELECT CAST(Date AS DATE) AS SO_Date, SUM(Units) AS SO {revenue_sql}
    FROM SO WHERE {where_clause}
    GROUP BY SO_Date ORDER BY SO_Date
""", historical_params(first.date(), cutoff.date()), data_version)
monthly_daily = monthly_daily.set_index(pd.to_datetime(monthly_daily['SO_Date']))
reported = run_query("SELECT DISTINCT CAST(Date AS DATE) AS SO_Date FROM SO", [], data_version)
reported_index = pd.DatetimeIndex(pd.to_datetime(reported['SO_Date']))

def monthly_total(a, b, column="SO"):
    dates = pd.date_range(a, b, freq='D')
    if not dates.isin(reported_index).all():
        return np.nan
    if column not in monthly_daily.columns:
        return np.nan
    selected = monthly_daily.reindex(dates, fill_value=0)
    if column == "Revenue" and selected["Missing_Revenue"].sum() > 0:
        return np.nan
    return float(selected[column].sum(min_count=1))

records = []
for m in range(1, cutoff.month + 1):
    a = pd.Timestamp(year=year, month=m, day=1)
    full_end = a + pd.offsets.MonthEnd(0)
    b = min(full_end, cutoff)
    partial = b < full_end
    p = a - pd.DateOffset(years=1)
    p_end = p + pd.offsets.MonthEnd(0)
    p_mtd_end = p.replace(day=min(b.day, p_end.day)) if partial else p_end
    prev = a - pd.DateOffset(months=1)
    prev_end = prev + pd.offsets.MonthEnd(0)
    prev_cmp = prev.replace(day=min(b.day, prev_end.day)) if partial else prev_end
    current = monthly_total(a, b)
    full = monthly_total(p, p_end)
    comparable = monthly_total(p, p_mtd_end)
    mom = monthly_total(prev, prev_cmp) if not partial or prev_cmp.day == b.day else np.nan
    records.append(dict(Month=a.strftime('%b'), Prior_Full=full, Prior_Comparable=comparable,
                        Current=current, YoY=growth(current, comparable), Prior_Month=mom,
                        MoM=growth(current, mom), Achievement=current/full*100 if pd.notna(full) and full>0 else np.nan,
                        Prior_Revenue=monthly_total(p, p_end, "Revenue"),
                        Prior_MTD_Revenue=monthly_total(p, p_mtd_end, "Revenue"),
                        Current_Revenue=monthly_total(a, b, "Revenue"),
                        Partial=partial, Through=b.strftime('%Y-%m-%d'), Day=b.day))
monthly_df = pd.DataFrame(records)
# Numeric positions ensure the MTD marker aligns exactly with the prior-year bar.
x = np.arange(len(monthly_df))
fig = go.Figure()
fig.add_bar(x=x-.19, y=monthly_df.Prior_Full, width=.34, name=f'{prior_year} Full Month', marker_color='#94A3B8', customdata=monthly_df.Month, hovertemplate='%{customdata}: %{y:,.0f}<extra>%{fullData.name}</extra>')
fig.add_bar(x=x+.19, y=monthly_df.Current, width=.34, name=f'{year} SO', marker_color='#0D9488', customdata=monthly_df.Month, hovertemplate='%{customdata}: %{y:,.0f}<extra>%{fullData.name}</extra>')
if not cutoff.is_month_end:
    r = monthly_df.iloc[-1]
    if pd.notna(r.Prior_Comparable):
        fig.add_bar(x=[x[-1]-.19], y=[r.Prior_Comparable], width=.34, name=f'{prior_year} Comparable MTD', marker_color='#475569', hovertemplate=f'{r.Month} 1–{cutoff.day}: %{{y:,.0f}}<extra>%{{fullData.name}}</extra>')
        fig.add_annotation(x=x[-1]-.19, y=r.Prior_Comparable, text=f'1–{cutoff.day}: {r.Prior_Comparable:,.0f}', showarrow=True, arrowhead=0, ax=-35, ay=-30, arrowcolor="#000000", arrowwidth=1, font=dict(size=11, color='#000000'))

# Use annotations instead of bar text so labels can be dragged.
for i, r in enumerate(monthly_df.itertuples()):
    for xpos, value, color, suffix in [(i-.19, r.Prior_Full, '#64748B', ''), (i+.19, r.Current, '#0D9488', f'<br>1–{r.Day}' if r.Partial else '')]:
        if pd.notna(value):
            fig.add_annotation(x=xpos, y=value, text=f'{value:,.0f}{suffix}', showarrow=True, arrowhead=0, ax=0, ay=-12 if value >= 0 else 12, arrowcolor='#000000', arrowwidth=1, standoff=3, font=dict(size=11, color='#000000'))
fig.update_layout(template='plotly_white', barmode='overlay', height=500, yaxis_tickformat=',', yaxis_title='SO Units', xaxis=dict(tickmode='array', tickvals=x, ticktext=monthly_df.Month.tolist()), legend=dict(orientation='h', y=1.12), margin=dict(t=85))
# Reserve space above the tallest bar for labels.
values = monthly_df[['Prior_Full', 'Current', 'Prior_Comparable']].to_numpy(dtype=float)
finite = values[np.isfinite(values)]
if finite.size:
    lo, hi = min(0, finite.min()), max(0, finite.max())
    span = max(hi-lo, 1)
    fig.update_yaxes(range=[0, max(hi + .16*span, 1)], rangemode="nonnegative")
# Revenue lines use an independent dollar axis; annotations remain draggable.
if has_revenue:
    for column, offset, color, dash, name in [
        ('Prior_Revenue', -.19, '#60A5FA', 'dash', f'{prior_year} Revenue'),
        ('Current_Revenue', .19, '#D97706', 'solid', f'{year} Revenue')
    ]:
        fig.add_scatter(x=x+offset, y=monthly_df[column], yaxis='y2',
                        mode='lines+markers', name=name, connectgaps=False,
                        line=dict(color=color, width=2.5, dash=dash),
                        marker=dict(size=7), customdata=monthly_df.Month,
                        hovertemplate='%{customdata}: $%{y:,.2f}<extra>%{fullData.name}</extra>')
        for i, r in enumerate(monthly_df.itertuples()):
            value = getattr(r, column)
            if pd.notna(value):
                suffix = f'<br>1–{r.Day}' if r.Partial and column == 'Current_Revenue' else ''
                fig.add_annotation(x=i+offset, y=value, yref='y2',
                                   text=f'${value:,.0f}{suffix}', showarrow=True,
                                   arrowhead=0, ax=0, ay=-17, arrowcolor='#000000', arrowwidth=1, standoff=4, font=dict(size=11, color='#000000'))
    if not cutoff.is_month_end and pd.notna(monthly_df.iloc[-1].Prior_MTD_Revenue):
        value = monthly_df.iloc[-1].Prior_MTD_Revenue
        fig.add_scatter(x=[x[-1]-.19], y=[value], yaxis='y2', mode='markers',
                        name=f'{prior_year} Revenue MTD', marker=dict(color='#60A5FA', size=10, symbol='diamond'),
                        hovertemplate=f'1–{cutoff.day}: $%{{y:,.2f}}<extra></extra>')
        fig.add_annotation(x=x[-1]-.19, y=value, yref='y2',
                           text=f'1–{cutoff.day}: ${value:,.0f}', showarrow=True,
                           arrowhead=0, ax=-45, ay=35, arrowcolor="#000000", arrowwidth=1, font=dict(size=11, color='#000000'))
    rv = monthly_df[['Prior_Revenue','Current_Revenue','Prior_MTD_Revenue']].to_numpy(dtype=float)
    rv = rv[np.isfinite(rv)]
    axis = dict(title='SO Revenue ($)', overlaying='y', side='left', tickprefix='$', tickformat=',.0f', showgrid=False)
    if rv.size:
        low, high = min(0, rv.min()), max(0, rv.max())
        span = max(high-low, 1)
        axis['range'] = [low-.08*span if low<0 else 0, high+.25*span]
    fig.update_layout(yaxis=dict(side='right'), yaxis2=axis, height=580, margin=dict(t=100,l=105,r=105))
else:
    st.info('Revenue is not in this dataset yet. Run the updated data preparation notebook to enable revenue lines.')
compact_axis(fig, "yaxis", values)
if has_revenue:
    compact_axis(fig, "yaxis2", rv, revenue=True)
draggable_chart(fig, 580 if has_revenue else 500, zero_units=True)
st.caption('Drag data labels to reposition them. Label positions may reset when filters change or the page reloads.')
if not cutoff.is_month_end:
    r = monthly_df.iloc[-1]
    st.markdown(f'#### {cutoff:%B %Y} — MTD through day {cutoff.day}')
    cols = st.columns(4)
    def fmt(v, pct=False):
        return ('N/A' if pd.isna(v) else (f'{v:.1f}%' if pct else f'{v:,.0f}'))
    cols[0].metric(f'{prior_year} Full Month', fmt(r.Prior_Full))
    cols[1].metric(f'{prior_year} Comparable MTD', fmt(r.Prior_Comparable))
    cols[2].metric(f'{year} MTD', fmt(r.Current), delta=f'{r.YoY:+.1f}%' if pd.notna(r.YoY) else None)
    cols[3].metric('vs. Prior Year Full Month', fmt(r.Achievement, True))
    st.caption('YoY compares matching calendar days. Missing globally reported dates produce N/A.')
with st.expander('View Monthly YoY and MoM Summary'):
    table = monthly_df.drop(columns=['Partial','Day']).rename(columns={'Prior_Full':f'{prior_year} Full Month SO','Prior_Comparable':f'{prior_year} Comparable SO','Current':f'{year} SO','YoY':'YoY %','MoM':'MoM %','Prior_Month':'Prior Month SO','Achievement':'vs. Prior Year Full Month %','Through':'Data Through','Prior_Revenue':f'{prior_year} Full Month Revenue','Prior_MTD_Revenue':f'{prior_year} Comparable Revenue','Current_Revenue':f'{year} Revenue'})
    st.dataframe(table, hide_index=True, use_container_width=True, column_config={c:st.column_config.NumberColumn(c, format='%.2f%%') for c in ['YoY %','MoM %','vs. Prior Year Full Month %']})
    st.download_button('Download Monthly Comparison', table.to_csv(index=False).encode('utf-8-sig'), f'Monthly_SO_{prior_year}_{year}.csv', 'text/csv')

# ============================================================
# SECTION 9: CREATE MODEL COMPARISON GRAPH
# Purpose: Compare SO performance across selected models.
# If no models are selected, display the top 10 models
# based on the selected sales metric.
# ============================================================

st.subheader("SO Trend by Model")

# Determine which models to display
if selected_models:

    chart_models = selected_models

else:

    sort_column = (
        "SO_Units"
    )

    chart_models = (
        model_df
        .sort_values(sort_column, ascending=False)
        ["Model"]
        .head(10)
        .tolist()
    )

# Generate model comparison chart
if chart_models:

    placeholders = ", ".join(
        ["?"] * len(chart_models)
    )

    comparison_query = f"""
    SELECT
        DATE_TRUNC('{period}', Date) AS Period,
        Model,
        SUM({metric}) AS SO

    FROM SO

    WHERE {where_clause}

    AND Model IN ({placeholders})

    GROUP BY Period, Model

    ORDER BY Period, Model
    """

    comparison_df = run_query(
        comparison_query,
        params + chart_models,
        data_version
    )

    fig = px.line(
        comparison_df,
        x="Period",
        y="SO",
        color="Model",
        markers=True,
        labels={
            "Period": "Date",
            "SO": f"SO {metric}"
        }
    )

    fig.update_layout(
        template="plotly_white",
        hovermode="x unified",
        height=500
    )

    st.plotly_chart(
        fig,
        use_container_width=True
    )

    if not selected_models:
        st.caption("Showing the top 10 models.")

else:

    st.info("No models found for the selected filters.")
    
# ============================================================
# SECTION 10: DISPLAY MODEL PERFORMANCE SUMMARY
# Purpose: Display total SO units and daily average SO
# for each model in an interactive, sortable table.
# Allow users to export the results to CSV.
# ============================================================

st.subheader("Model Performance Summary")

st.dataframe(
    model_growth_df,
    use_container_width=True,
    hide_index=True,
    height=450,
    column_config={
        "Model": "Model",

        "SO_Units": st.column_config.NumberColumn(
            "SO Units",
            format="%d"
        ),

        "Daily_Avg_SO": st.column_config.NumberColumn(
            "Daily Average SO",
            format="%.2f"
        ),
        "YoY_Prior_SO": st.column_config.NumberColumn("Prior Year SO", format="%d"),
        "YoY_Growth": st.column_config.NumberColumn("YoY %", format="%.1f%%"),
        "MoM_Prior_SO": st.column_config.NumberColumn("Prior Month SO", format="%d"),
        "MoM_Growth": st.column_config.NumberColumn("MoM %", format="%.1f%%")
    }
)

# Download model-level SO results
st.download_button(
    label="Download Model Summary",
    data=model_growth_df.to_csv(index=False).encode("utf-8-sig"),
    file_name=f"SO_Model_Summary_{start_date}_{end_date}.csv",
    mime="text/csv"
)

# ============================================================
# SECTION 11: CREATE DAILY SO BREAKDOWN BY MODEL
# Purpose: Display daily SO units for each model within the
# selected date range, regardless of the graph granularity.
# Include total SO, daily average SO, and a grand total row.
# ============================================================

st.subheader("Daily SO Breakdown by Model")

st.caption(
    f"Daily sell-out quantities from {start_date} to {end_date}"
)

# Retrieve daily SO quantities for each model
daily_query = f"""
SELECT
    Model,
    CAST(Date AS DATE) AS SO_Date,
    SUM(Units) AS SO_Units

FROM SO

WHERE {where_clause}

GROUP BY Model, SO_Date

ORDER BY Model, SO_Date
"""

daily_df = run_query(
    daily_query,
    params,
    data_version
)

# Convert dates into datetime format
daily_df["SO_Date"] = pd.to_datetime(
    daily_df["SO_Date"]
)

# Create daily pivot table
pivot_df = daily_df.pivot_table(
    index="Model",
    columns="SO_Date",
    values="SO_Units",
    aggfunc="sum",
    fill_value=0
)

# Generate all dates within the selected period
all_dates = pd.date_range(
    start=start_date,
    end=end_date,
    freq="D"
)

# Include dates without recorded sales
pivot_df = pivot_df.reindex(
    columns=all_dates,
    fill_value=0
)

# Format date column headers
pivot_df.columns = pivot_df.columns.strftime(
    "%Y-%m-%d"
)

# Calculate total SO for each model
pivot_df["Total"] = pivot_df.sum(axis=1)

# Calculate daily average SO
pivot_df["Daily Avg."] = (
    pivot_df["Total"] / len(all_dates)
).round(2)

# Sort models by total SO in descending order
pivot_df = pivot_df.sort_values(
    "Total",
    ascending=False
)

# Add grand total row
pivot_df.loc["Grand Total"] = pivot_df.sum(axis=0)

# Convert model index into a regular column
pivot_df = pivot_df.reset_index()

# Remove column index name
pivot_df.columns.name = None

# Configure daily columns to display whole numbers
column_config = {
    date.strftime("%Y-%m-%d"):
        st.column_config.NumberColumn(
            date.strftime("%m/%d/%Y"),
            format="%d"
        )
    for date in all_dates
}

# Configure summary columns
column_config["Model"] = st.column_config.TextColumn(
    "Model",
    pinned=True
)

column_config["Total"] = st.column_config.NumberColumn(
    "Total SO",
    format="%d"
)

column_config["Daily Avg."] = st.column_config.NumberColumn(
    "Daily Avg. SO",
    format="%.2f"
)

# Display interactive daily SO table
st.dataframe(
    pivot_df,
    use_container_width=True,
    hide_index=True,
    height=500,
    column_config=column_config
)

# Download daily SO breakdown
st.download_button(
    label="Download Daily SO Breakdown",
    data=pivot_df.to_csv(index=False).encode("utf-8-sig"),
    file_name=f"Daily_SO_{start_date}_{end_date}.csv",
    mime="text/csv"
)

## run termial with: & "$env:USERPROFILE\miniconda3\python.exe" -m streamlit run app.py