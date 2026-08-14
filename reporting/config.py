"""Where everything lives.

The only setting that usually needs changing is where the CMHC project is.
By default we look for it next to this folder:

    Projects/
      cmhc-housing-analytics/     <- the project that builds the warehouse
      cmhc-reporting/             <- this project

Override it with an environment variable if yours is somewhere else:

    set CMHC_EXPORTS=D:\\some\\other\\path\\data\\exports
"""

import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Where the CMHC project writes its parquet files.
DEFAULT_EXPORTS = os.path.join(
    os.path.dirname(ROOT), "cmhc-housing-analytics", "data", "exports"
)
CMHC_EXPORTS = os.environ.get("CMHC_EXPORTS", DEFAULT_EXPORTS)

# Our own database. This is a copy of what we read, so the report is
# reproducible even if the CMHC project rebuilds underneath us.
WAREHOUSE = os.path.join(ROOT, "data", "reporting.duckdb")

DASHBOARD = os.path.join(ROOT, "output", "dashboard.html")
CHECKS_FILE = os.path.join(ROOT, "config", "checks.yml")
SQL_FOLDER = os.path.join(ROOT, "sql")

# The tables we need from CMHC. If one is missing we stop with a clear
# message instead of failing halfway through a join.
REQUIRED_TABLES = [
    "fact_housing_activity",
    "fact_mortgage_arrears",
    "dim_date",
    "dim_geography",
    "dim_construction_stage",
    "dim_dwelling_type",
    "dim_coverage",
    "dim_arrears_region",
    "check_results",
]
