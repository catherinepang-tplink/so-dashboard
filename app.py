# ============================================================
# SECTION 1: IMPORT LIBRARIES AND CONFIGURE DASHBOARD
# Purpose: Import the required libraries, configure the
# dashboard appearance, and locate the processed SO data.
# ============================================================

import streamlit as st
import duckdb
import pandas as pd
import plotly.express as px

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
# Use actual SO data locally and simulated data when the
# actual dataset is unavailable on the hosted environment.
# ============================================================

LOCAL_DATA_PATH = (
    BASE_DIR / "processed_data" / "SO.parquet"
)

DEMO_DATA_PATH = (
    BASE_DIR / "demo_data" / "SO_demo.parquet"
)

if LOCAL_DATA_PATH.exists():
    DATA_PATH = LOCAL_DATA_PATH
else:
    DATA_PATH = DEMO_DATA_PATH
    st.warning("Demo Mode — Simulated Sales Data")

# Stop if the processed data file is missing
if not DATA_PATH.exists():
    st.error("SO.parquet not found. Please run the data preparation notebook.")
    st.stop()
    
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
        ).create_view("SO")

        return con.execute(query, params).df()


# Use the file modification time to identify data updates
data_version = DATA_PATH.stat().st_mtime_ns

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

st.plotly_chart(
    fig,
    use_container_width=True
)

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
    model_df,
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
        )
    }
)

# Download model-level SO results
st.download_button(
    label="Download Model Summary",
    data=model_df.to_csv(index=False).encode("utf-8-sig"),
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