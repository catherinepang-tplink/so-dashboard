
# ============================================================
# SECTION 1: IMPORT LIBRARIES AND CONFIGURE DASHBOARD
# Purpose: Import required libraries, configure the dashboard,
# and locate the processed SO data.
# ============================================================

import streamlit as st
import duckdb
import pandas as pd
import numpy as np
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

st.caption(
    "Historical SO Performance & Model Analysis"
)


# ============================================================
# DATA SOURCE CONFIGURATION
# ============================================================

BASE_DIR = Path(__file__).resolve().parent

PUBLISH_DATA_PATH = BASE_DIR / "publish_data" / "SO.parquet"

LOCAL_DATA_PATH = BASE_DIR / "processed_data" / "SO.parquet"

DEMO_DATA_PATH = BASE_DIR / "demo_data" / "SO_demo.parquet"


if PUBLISH_DATA_PATH.exists():

    DATA_PATH = PUBLISH_DATA_PATH

elif LOCAL_DATA_PATH.exists():

    DATA_PATH = LOCAL_DATA_PATH

elif DEMO_DATA_PATH.exists():

    DATA_PATH = DEMO_DATA_PATH

    st.warning("Demo Mode — Simulated Sales Data")

else:

    st.error("No SO dataset found.")

    st.stop()


# ============================================================
# SECTION 2: CREATE DATABASE QUERY ENGINE
# Purpose: Execute SQL queries directly against the Parquet
# file, standardize BU names, and cache query results.
# ============================================================

@st.cache_data(show_spinner=False)
def run_query(query, params, data_version):

    with duckdb.connect() as con:

        # Load original Parquet data
        con.read_parquet(
            str(DATA_PATH)
        ).create_view("SO_RAW")

        # Standardize business unit classifications
        con.execute("""
            CREATE VIEW SO AS

            SELECT * REPLACE (

                CASE
                    WHEN UPPER(TRIM("Department Total")) IN (
                        'CEBU',
                        'CEBU(KASA)',
                        'CEBU(TAPO)'
                    )
                    THEN 'CEBU'

                    WHEN "Department Total" IS NULL
                        OR UPPER(TRIM("Department Total")) IN (
                            '0', '', 'N/A', 'NULL', 'NAN'
                        )
                    THEN 'UNMAPPED'

                    ELSE UPPER(TRIM("Department Total"))

                END AS "Department Total"

            )

            FROM SO_RAW
        """)

        return con.execute(
            query,
            params
        ).df()


# Identify data updates
data_version = (
    str(DATA_PATH),
    DATA_PATH.stat().st_mtime_ns
)

# ============================================================
# SECTION 3: RETRIEVE DASHBOARD FILTER OPTIONS
# Purpose: Retrieve available models, accounts, business
# units, categories, and dates.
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


if pd.isna(date_range.loc[0, "Min_Date"]):

    st.error("The SO dataset is empty.")

    st.stop()


min_date = pd.Timestamp(
    date_range.loc[0, "Min_Date"]
).date()

max_date = pd.Timestamp(
    date_range.loc[0, "Max_Date"]
).date()


# Retrieve globally reported dates
reported_dates_df = run_query(
    """
    SELECT DISTINCT CAST(Date AS DATE) AS SO_Date
    FROM SO
    WHERE Date IS NOT NULL
    ORDER BY SO_Date
    """,
    [],
    data_version
)

reported_dates = pd.DatetimeIndex(
    pd.to_datetime(reported_dates_df["SO_Date"])
).normalize()


# ============================================================
# SECTION 4: CREATE INTERACTIVE DASHBOARD FILTERS
# Purpose: Allow users to select date ranges, accounts,
# business units, categories, models, and time granularity.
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


# Default metric
metric = "Units"


# Select time granularity
granularity = st.sidebar.radio(
    "Time Granularity",
    ["Daily", "Weekly", "Monthly", "Quarterly", "Yearly"],
    index=2
)


# Prevent invalid date selections
if start_date > end_date:

    st.error(
        "Start Date must be before or equal to End Date."
    )

    st.stop()


# Display available data period
st.sidebar.divider()

st.sidebar.caption(
    f"Available data: {min_date} to {max_date}"
)


# ============================================================
# SECTION 5: GENERATE DYNAMIC SQL FILTERS
# Purpose: Separate product filters from date filters so
# historical comparisons can retrieve earlier SO data.
# ============================================================

dimension_conditions = []

dimension_params = []


# Function to add optional dimension filters
def add_filter(column, values):

    if values:

        placeholders = ", ".join(
            ["?"] * len(values)
        )

        dimension_conditions.append(
            f'"{column}" IN ({placeholders})'
        )

        dimension_params.extend(values)


# Apply selected dimension filters
add_filter("Account", selected_accounts)

add_filter("Department Total", selected_bu)

add_filter("Category-CTM", selected_categories)

add_filter("Model", selected_models)


# Function to generate filters for any date range
def build_date_filter(period_start, period_end):

    conditions = [
        "Date >= ?",
        "Date < CAST(? AS DATE) + INTERVAL 1 DAY"
    ]

    conditions.extend(dimension_conditions)

    query_params = [
        period_start,
        period_end
    ] + dimension_params

    return (
        " AND ".join(conditions),
        query_params
    )


# Generate current-period filters
where_clause, params = build_date_filter(
    start_date,
    end_date
)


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
# SECTION 5A: HISTORICAL COMPARISON FUNCTIONS
# Purpose: Calculate YoY and MoM comparison periods and
# provide reusable historical query functions.
# ============================================================

start_ts = pd.Timestamp(start_date)

end_ts = pd.Timestamp(end_date)


# Check whether every date in a period is globally reported
def period_available(period_start, period_end):

    if period_start is None or period_end is None:

        return False

    period_start = pd.Timestamp(period_start)

    period_end = pd.Timestamp(period_end)

    if period_start > period_end:

        return False

    if period_start.date() < min_date:

        return False

    if period_end.date() > max_date:

        return False

    expected_dates = pd.date_range(
        period_start,
        period_end,
        freq="D"
    )

    return expected_dates.isin(
        reported_dates
    ).all()


# Calculate growth percentage
def calculate_growth(current, previous):

    if pd.isna(current) or pd.isna(previous):

        return np.nan

    if previous <= 0:

        return np.nan

    return (current - previous) / previous * 100


# Format growth percentage
def format_growth(value):

    if pd.isna(value):

        return "N/A"

    return f"{value:+.1f}%"


# Determine whether the current period is complete
current_available = period_available(
    start_date,
    end_date
)


# ------------------------------------------------------------
# Calculate Year-over-Year comparison dates
# ------------------------------------------------------------

yoy_start = (
    start_ts - pd.DateOffset(years=1)
).date()

yoy_end_ts = (
    end_ts - pd.DateOffset(years=1)
)

# Preserve month-end alignment
if end_ts.is_month_end:

    yoy_end_ts = (
        yoy_end_ts + pd.offsets.MonthEnd(0)
    )

yoy_end = yoy_end_ts.date()


# ------------------------------------------------------------
# Calculate Month-over-Month comparison dates
# MoM is only calculated for selections within one month.
# ------------------------------------------------------------

mom_start = None

mom_end = None


if (
    start_ts.year == end_ts.year
    and start_ts.month == end_ts.month
):

    previous_start = (
        start_ts - pd.DateOffset(months=1)
    )

    previous_end = (
        end_ts - pd.DateOffset(months=1)
    )

    # Compare full months against full months
    if end_ts.is_month_end:

        previous_end = (
            previous_end + pd.offsets.MonthEnd(0)
        )

    # Avoid comparing dates that do not exist in the
    # previous month, unless comparing complete months
    full_month = (
        start_ts.day == 1
        and end_ts.is_month_end
    )

    valid_day_alignment = (
        previous_start.day == start_ts.day
        and previous_end.day == end_ts.day
    )

    if full_month or valid_day_alignment:

        mom_start = previous_start.date()

        mom_end = previous_end.date()


# Check historical data availability
yoy_available = period_available(
    yoy_start,
    yoy_end
)

mom_available = period_available(
    mom_start,
    mom_end
)


# Retrieve total SO for a historical period
def get_period_total(period_start, period_end):

    if not period_available(period_start, period_end):

        return np.nan

    historical_where, historical_params = build_date_filter(
        period_start,
        period_end
    )

    query = f"""
    SELECT
        COALESCE(SUM(Units), 0) AS Total_Units
    FROM SO
    WHERE {historical_where}
    """

    result = run_query(
        query,
        historical_params,
        data_version
    )

    return result.loc[0, "Total_Units"]


# Retrieve model-level SO for a historical period
def get_period_model_so(
    period_start,
    period_end,
    column_name
):

    if not period_available(period_start, period_end):

        return pd.DataFrame(
            columns=["Model", column_name]
        )

    historical_where, historical_params = build_date_filter(
        period_start,
        period_end
    )

    query = f"""
    SELECT
        Model,
        SUM(Units) AS {column_name}
    FROM SO
    WHERE {historical_where}
    GROUP BY Model
    """

    return run_query(
        query,
        historical_params,
        data_version
    )


# ============================================================
# SECTION 6: CALCULATE SUMMARY PERFORMANCE METRICS
# Purpose: Calculate current SO units, daily average SO,
# model count, selected days, YoY growth, and MoM growth.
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


# Calculate number of selected calendar days
days = (end_date - start_date).days + 1


# Calculate average daily SO
daily_avg = total_units / days


# Retrieve historical SO
prior_year_units = get_period_total(
    yoy_start,
    yoy_end
)

prior_month_units = get_period_total(
    mom_start,
    mom_end
)


# Calculate growth percentages
yoy_growth = (
    calculate_growth(
        total_units,
        prior_year_units
    )
    if current_available
    else np.nan
)

mom_growth = (
    calculate_growth(
        total_units,
        prior_month_units
    )
    if current_available
    else np.nan
)


# ------------------------------------------------------------
# Display original KPI cards
# ------------------------------------------------------------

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


# ------------------------------------------------------------
# Display historical comparison KPI cards
# ------------------------------------------------------------

col5, col6, col7, col8 = st.columns(4)


col5.metric(
    "Prior Year SO",
    (
        f"{prior_year_units:,.0f}"
        if pd.notna(prior_year_units)
        else "N/A"
    )
)

col5.caption(
    f"{yoy_start} to {yoy_end}"
)


col6.metric(
    "YoY Growth",
    format_growth(yoy_growth)
)


col7.metric(
    "Prior Month SO",
    (
        f"{prior_month_units:,.0f}"
        if pd.notna(prior_month_units)
        else "N/A"
    )
)

if mom_start is not None:

    col7.caption(
        f"{mom_start} to {mom_end}"
    )

else:

    col7.caption(
        "Select a comparable period within one month."
    )


col8.metric(
    "MoM Growth",
    format_growth(mom_growth)
)


if not current_available:

    st.warning(
        "Some selected dates have no reported data. "
        "Growth comparisons are unavailable. "
        "Daily averages use selected calendar days."
    )


st.caption(
    "Growth is calculated using comparable calendar periods. "
    "N/A indicates unavailable historical data, "
    "an unsupported comparison period, or a non-positive "
    "historical SO quantity."
)


st.divider()


# ============================================================
# SECTION 7: CALCULATE MODEL-LEVEL SO PERFORMANCE
# Purpose: Calculate current and historical SO quantities,
# daily average SO, YoY growth, and MoM growth by model.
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


# Preserve current-period model results for comparison chart
current_model_df = model_df.copy()


# Retrieve prior-year model performance
yoy_model_df = get_period_model_so(
    yoy_start,
    yoy_end,
    "Prior_Year_SO"
)


# Retrieve prior-month model performance
mom_model_df = get_period_model_so(
    mom_start,
    mom_end,
    "Prior_Month_SO"
)


# Merge historical model results
model_df = model_df.merge(
    yoy_model_df,
    on="Model",
    how="outer"
)

model_df = model_df.merge(
    mom_model_df,
    on="Model",
    how="outer"
)


# Include selected models with no recorded sales
if selected_models:

    model_df = pd.DataFrame(
        {"Model": selected_models}
    ).merge(
        model_df,
        on="Model",
        how="left"
    )


# Fill missing current SO for historical-only models
model_df["SO_Units"] = pd.to_numeric(
    model_df["SO_Units"],
    errors="coerce"
).fillna(0)


# Recalculate daily average SO
model_df["Daily_Avg_SO"] = (
    model_df["SO_Units"] / days
).round(2)


# Fill missing historical values only if the
# corresponding historical period is available
for column, available in [
    ("Prior_Year_SO", yoy_available),
    ("Prior_Month_SO", mom_available)
]:

    model_df[column] = pd.to_numeric(
        model_df[column],
        errors="coerce"
    )

    if available:

        model_df[column] = (
            model_df[column].fillna(0)
        )

    else:

        model_df[column] = np.nan


# Calculate model-level YoY growth
model_df["YoY_Growth"] = np.nan

if current_available and yoy_available:

    valid_yoy = model_df["Prior_Year_SO"] > 0

    model_df.loc[
        valid_yoy,
        "YoY_Growth"
    ] = (
        (
            model_df.loc[valid_yoy, "SO_Units"]
            - model_df.loc[valid_yoy, "Prior_Year_SO"]
        )
        / model_df.loc[valid_yoy, "Prior_Year_SO"]
        * 100
    )


# Calculate model-level MoM growth
model_df["MoM_Growth"] = np.nan

if current_available and mom_available:

    valid_mom = model_df["Prior_Month_SO"] > 0

    model_df.loc[
        valid_mom,
        "MoM_Growth"
    ] = (
        (
            model_df.loc[valid_mom, "SO_Units"]
            - model_df.loc[valid_mom, "Prior_Month_SO"]
        )
        / model_df.loc[valid_mom, "Prior_Month_SO"]
        * 100
    )


# Round growth percentages
model_df["YoY_Growth"] = (
    model_df["YoY_Growth"].round(2)
)

model_df["MoM_Growth"] = (
    model_df["MoM_Growth"].round(2)
)


# Reorder model summary columns
model_df = model_df[
    [
        "Model",
        "SO_Units",
        "Daily_Avg_SO",
        "Prior_Year_SO",
        "YoY_Growth",
        "Prior_Month_SO",
        "MoM_Growth"
    ]
]


# Sort models by current SO
model_df = model_df.sort_values(
    "SO_Units",
    ascending=False
).reset_index(drop=True)


# ============================================================
# SECTION 8: CREATE OVERALL SO TREND GRAPH
# Purpose: Visualize total SO performance based on the
# selected date range and time granularity.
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
        "SO": "SO Units"
    }
)


fig.update_traces(
    line=dict(width=2.5)
)


fig.update_layout(
    template="plotly_white",
    hovermode="x unified",
    height=400,
    yaxis_tickformat=","
)


st.plotly_chart(
    fig,
    use_container_width=True,
    key="overall_so_trend"
)


# ============================================================
# SECTION 8A: MONTHLY YEAR-OVER-YEAR COMPARISON
# Purpose: Compare complete calendar months between the
# selected end-date year and the previous year.
# ============================================================

st.subheader("Monthly SO — Year-over-Year Comparison")


comparison_year = end_date.year

previous_year = comparison_year - 1


st.caption(
    f"Comparing {previous_year} and {comparison_year}. "
    "This chart uses complete months through the selected "
    "end date and is independent of the start-date filter."
)


# Determine historical query date range
monthly_start = pd.Timestamp(
    year=previous_year,
    month=1,
    day=1
).date()

monthly_end = end_date


monthly_where, monthly_params = build_date_filter(
    monthly_start,
    monthly_end
)


# Retrieve monthly SO
monthly_query = f"""
SELECT
    DATE_TRUNC('month', Date) AS Month_Start,
    SUM(Units) AS SO_Units

FROM SO

WHERE {monthly_where}

GROUP BY Month_Start

ORDER BY Month_Start
"""


monthly_raw_df = run_query(
    monthly_query,
    monthly_params,
    data_version
)


monthly_raw_df["Month_Start"] = pd.to_datetime(
    monthly_raw_df["Month_Start"]
)


monthly_lookup = monthly_raw_df.set_index(
    "Month_Start"
)["SO_Units"]


# Generate complete and comparable months
monthly_records = []


for month_number in range(1, 13):

    current_month_start = pd.Timestamp(
        year=comparison_year,
        month=month_number,
        day=1
    )

    current_month_end = (
        current_month_start
        + pd.offsets.MonthEnd(0)
    )

    # Exclude incomplete and future months
    if current_month_end.date() > end_date:

        continue

    for year in [previous_year, comparison_year]:

        month_start = pd.Timestamp(
            year=year,
            month=month_number,
            day=1
        )

        month_end = (
            month_start
            + pd.offsets.MonthEnd(0)
        )

        if period_available(
            month_start,
            month_end
        ):

            month_units = monthly_lookup.get(
                month_start,
                0
            )

        else:

            month_units = np.nan

        monthly_records.append(
            {
                "Year": str(year),
                "Month_Number": month_number,
                "Month": month_start.strftime("%b"),
                "SO_Units": month_units
            }
        )


monthly_df = pd.DataFrame(
    monthly_records,
    columns=[
        "Year",
        "Month_Number",
        "Month",
        "SO_Units"
    ]
)


month_order = [
    "Jan", "Feb", "Mar", "Apr",
    "May", "Jun", "Jul", "Aug",
    "Sep", "Oct", "Nov", "Dec"
]


if not monthly_df.empty and monthly_df["SO_Units"].notna().any():

    monthly_fig = px.bar(
        monthly_df,
        x="Month",
        y="SO_Units",
        color="Year",
        barmode="group",
        category_orders={
            "Month": month_order,
            "Year": [
                str(previous_year),
                str(comparison_year)
            ]
        },
        color_discrete_map={
            str(previous_year): "#94A3B8",
            str(comparison_year): "#0D9488"
        },
        labels={
            "Month": "Month",
            "SO_Units": "SO Units",
            "Year": "Year"
        }
    )

    monthly_fig.update_layout(
        template="plotly_white",
        hovermode="x unified",
        height=420,
        yaxis_tickformat=",",
        legend_title_text=""
    )

    monthly_fig.update_traces(
        hovertemplate=(
            "%{y:,.0f} units"
            "<extra>%{fullData.name}</extra>"
        )
    )

    st.plotly_chart(
        monthly_fig,
        use_container_width=True,
        key="monthly_yoy_comparison"
    )


    # --------------------------------------------------------
    # Monthly YoY and MoM summary table
    # --------------------------------------------------------

    monthly_pivot = monthly_df.pivot(
        index="Month_Number",
        columns="Year",
        values="SO_Units"
    )

    monthly_pivot = monthly_pivot.reindex(
        columns=[
            str(previous_year),
            str(comparison_year)
        ]
    ).sort_index()

    monthly_pivot["YoY_Growth"] = [
        calculate_growth(current, previous)
        for current, previous in zip(
            monthly_pivot[str(comparison_year)],
            monthly_pivot[str(previous_year)]
        )
    ]

    # Calculate monthly MoM using the immediately
    # preceding calendar month
    previous_month_values = []

    for month_number in monthly_pivot.index:

        month_start = pd.Timestamp(
            year=comparison_year,
            month=int(month_number),
            day=1
        )

        previous_month_start = (
            month_start - pd.DateOffset(months=1)
        )

        previous_month_end = (
            previous_month_start
            + pd.offsets.MonthEnd(0)
        )

        if period_available(
            previous_month_start,
            previous_month_end
        ):

            previous_month_units = monthly_lookup.get(
                previous_month_start,
                0
            )

        else:

            previous_month_units = np.nan

        previous_month_values.append(
            previous_month_units
        )

    monthly_pivot["Prior_Month_SO"] = (
        previous_month_values
    )

    monthly_pivot["MoM_Growth"] = [
        calculate_growth(current, previous)
        for current, previous in zip(
            monthly_pivot[str(comparison_year)],
            monthly_pivot["Prior_Month_SO"]
        )
    ]

    monthly_pivot = monthly_pivot.reset_index()

    monthly_pivot["Month"] = (
        monthly_pivot["Month_Number"]
        .map(
            {
                i + 1: month
                for i, month in enumerate(month_order)
            }
        )
    )

    monthly_pivot = monthly_pivot[
        [
            "Month",
            str(previous_year),
            str(comparison_year),
            "YoY_Growth",
            "Prior_Month_SO",
            "MoM_Growth"
        ]
    ]

    with st.expander(
        "View Monthly YoY and MoM Summary",
        expanded=False
    ):

        st.dataframe(
            monthly_pivot,
            use_container_width=True,
            hide_index=True,
            column_config={
                str(previous_year):
                    st.column_config.NumberColumn(
                        f"{previous_year} SO",
                        format="%d"
                    ),

                str(comparison_year):
                    st.column_config.NumberColumn(
                        f"{comparison_year} SO",
                        format="%d"
                    ),

                "YoY_Growth":
                    st.column_config.NumberColumn(
                        "YoY %",
                        format="%.2f%%"
                    ),

                "Prior_Month_SO":
                    st.column_config.NumberColumn(
                        "Prior Month SO",
                        format="%d"
                    ),

                "MoM_Growth":
                    st.column_config.NumberColumn(
                        "MoM %",
                        format="%.2f%%"
                    )
            }
        )

        st.download_button(
            label="Download Monthly Comparison",
            data=monthly_pivot.to_csv(
                index=False
            ).encode("utf-8-sig"),
            file_name=(
                f"Monthly_SO_Comparison_"
                f"{previous_year}_{comparison_year}.csv"
            ),
            mime="text/csv"
        )

else:

    st.info(
        "No complete monthly data is available "
        "for the comparison chart."
    )




# ============================================================
# SECTION 9: CREATE MODEL COMPARISON GRAPH
# Purpose: Compare SO performance across selected models.
# If no models are selected, display the current top 10.
# ============================================================

st.subheader("SO Trend by Model")


# Determine which models to display
if selected_models:

    chart_models = selected_models

else:

    chart_models = (
        current_model_df
        .sort_values(
            "SO_Units",
            ascending=False
        )["Model"]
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

    if not comparison_df.empty:

        fig = px.line(
            comparison_df,
            x="Period",
            y="SO",
            color="Model",
            markers=True,
            labels={
                "Period": "Date",
                "SO": "SO Units"
            }
        )

        fig.update_layout(
            template="plotly_white",
            hovermode="x unified",
            height=500,
            yaxis_tickformat=","
        )

        st.plotly_chart(
            fig,
            use_container_width=True,
            key="model_comparison_trend"
        )

        if not selected_models:

            st.caption(
                "Showing the top 10 models "
                "based on current SO units."
            )

    else:

        st.info(
            "No model sales found for the selected period."
        )

else:

    st.info(
        "No models found for the selected filters."
    )


# ============================================================
# SECTION 10: DISPLAY MODEL PERFORMANCE SUMMARY
# Purpose: Display current SO, daily average SO, historical
# SO, YoY growth, and MoM growth in a sortable table.
# ============================================================

st.subheader("Model Performance Summary")


st.caption(
    "Includes current-period and historical models. "
    "Growth percentages use the comparison periods "
    "shown in the KPI section."
)


# ------------------------------------------------------------
# Configure table sorting
# ------------------------------------------------------------

sort_options = {
    "SO Units": "SO_Units",
    "Daily Average SO": "Daily_Avg_SO",
    "Prior Year SO": "Prior_Year_SO",
    "YoY Growth": "YoY_Growth",
    "Prior Month SO": "Prior_Month_SO",
    "MoM Growth": "MoM_Growth",
    "Model Name": "Model"
}


sort_col1, sort_col2 = st.columns(2)


with sort_col1:

    selected_sort = st.selectbox(
        "Sort Model Summary By",
        options=list(sort_options.keys()),
        index=0
    )


with sort_col2:

    sort_direction = st.selectbox(
        "Sort Direction",
        ["Descending", "Ascending"],
        index=0
    )


model_display_df = model_df.sort_values(
    sort_options[selected_sort],
    ascending=(sort_direction == "Ascending"),
    na_position="last"
).reset_index(drop=True)


# ------------------------------------------------------------
# Apply conditional formatting to growth percentages
# ------------------------------------------------------------

def growth_color(value):

    if pd.isna(value):

        return "color: #94A3B8"

    if value > 0:

        return "color: #16A34A; font-weight: bold"

    if value < 0:

        return "color: #DC2626; font-weight: bold"

    return ""


styled_model_df = (
    model_display_df.style
    .map(
        growth_color,
        subset=[
            "YoY_Growth",
            "MoM_Growth"
        ]
    )
)


# ------------------------------------------------------------
# Display model summary
# ------------------------------------------------------------

st.dataframe(
    styled_model_df,
    use_container_width=True,
    hide_index=True,
    height=450,
    column_config={

        "Model":
            st.column_config.TextColumn(
                "Model",
                pinned=True
            ),

        "SO_Units":
            st.column_config.NumberColumn(
                "SO Units",
                format="%d"
            ),

        "Daily_Avg_SO":
            st.column_config.NumberColumn(
                "Daily Average SO",
                format="%.2f"
            ),

        "Prior_Year_SO":
            st.column_config.NumberColumn(
                "Prior Year SO",
                format="%d"
            ),

        "YoY_Growth":
            st.column_config.NumberColumn(
                "YoY %",
                format="%.2f%%"
            ),

        "Prior_Month_SO":
            st.column_config.NumberColumn(
                "Prior Month SO",
                format="%d"
            ),

        "MoM_Growth":
            st.column_config.NumberColumn(
                "MoM %",
                format="%.2f%%"
            )
    }
)


# Download model-level SO results
st.download_button(
    label="Download Model Summary",
    data=model_display_df.to_csv(
        index=False
    ).encode("utf-8-sig"),
    file_name=(
        f"SO_Model_Summary_"
        f"{start_date}_{end_date}.csv"
    ),
    mime="text/csv"
)


# ============================================================
# SECTION 11: CREATE DAILY SO BREAKDOWN BY MODEL
# Purpose: Display daily SO units for each model within
# the selected date range, regardless of graph granularity.
# Include total SO, daily average SO, and grand total row.
# ============================================================

st.subheader("Daily SO Breakdown by Model")


st.caption(
    f"Daily sell-out quantities from "
    f"{start_date} to {end_date}"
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


# Generate all dates within the selected period
all_dates = pd.date_range(
    start=start_date,
    end=end_date,
    freq="D"
)


# Create daily pivot table
pivot_df = daily_df.pivot_table(
    index="Model",
    columns="SO_Date",
    values="SO_Units",
    aggfunc="sum",
    fill_value=0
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
pivot_df["Total"] = pivot_df.sum(
    axis=1
)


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
grand_total = pivot_df.sum(
    axis=0
)

grand_total["Daily Avg."] = round(
    grand_total["Total"] / len(all_dates),
    2
)

pivot_df.loc["Grand Total"] = grand_total


# Convert model index into a regular column
pivot_df.index.name = "Model"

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
column_config["Model"] = (
    st.column_config.TextColumn(
        "Model",
        pinned=True
    )
)

column_config["Total"] = (
    st.column_config.NumberColumn(
        "Total SO",
        format="%d"
    )
)

column_config["Daily Avg."] = (
    st.column_config.NumberColumn(
        "Daily Avg. SO",
        format="%.2f"
    )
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
    data=pivot_df.to_csv(
        index=False
    ).encode("utf-8-sig"),
    file_name=(
        f"Daily_SO_{start_date}_{end_date}.csv"
    ),
    mime="text/csv"
)


# ============================================================
# END OF DASHBOARD
# ============================================================

st.divider()

st.caption(
    f"Data available from {min_date} to {max_date} | "
    "SO Analytics Dashboard"
)


# Run in PowerShell:
# & "$env:USERPROFILE\miniconda3\python.exe" -m streamlit run app.py
