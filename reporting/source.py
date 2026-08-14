"""Reading the CMHC project's output.

This project doesn't download anything or talk to Statistics Canada. It reads
the parquet files that `cmhc-housing-analytics` writes when it finishes.

Why parquet files and not the CMHC database directly:

The CMHC pipeline only writes those files if its own 21,245 checks pass. If a
check fails it stops before exporting. So by reading the exports, we
automatically inherit that gate - we can only ever report on data CMHC was
willing to publish. Reaching into its database would step around that.

It also keeps the two projects loosely joined: this one needs a folder of
files, not the other project's code.
"""

import os

from reporting import config


class MissingExports(Exception):
    """The CMHC exports aren't where we expected them."""


def find_exports(folder=None):
    """Check the CMHC export folder exists and has what we need."""
    folder = folder or config.CMHC_EXPORTS

    if not os.path.isdir(folder):
        raise MissingExports(
            f"Can't find the CMHC exports at:\n    {folder}\n\n"
            f"This project reports on data built by cmhc-housing-analytics.\n"
            f"Two things to check:\n"
            f"  1. Is that project cloned next to this one?\n"
            f"  2. Has it been run?  cd ../cmhc-housing-analytics && python run_all.py\n\n"
            f"If it lives somewhere else, point us at it:\n"
            f"    set CMHC_EXPORTS=<path>\\data\\exports"
        )

    missing = [
        name for name in config.REQUIRED_TABLES
        if not os.path.exists(os.path.join(folder, name + ".parquet"))
    ]
    if missing:
        raise MissingExports(
            f"The folder {folder} exists but these files are missing:\n"
            + "\n".join(f"    {m}.parquet" for m in missing)
            + "\n\nThat usually means the CMHC pipeline stopped early because one of\n"
              "its checks failed. Run it and look at the output:\n"
              "    cd ../cmhc-housing-analytics && python run_all.py"
        )

    return folder


def copy_into_warehouse(con, folder=None):
    """Copy each parquet file into our own database as a table.

    We copy rather than reading the files in place so the report is a
    snapshot. If CMHC re-runs halfway through our run, our numbers don't
    change underneath us.
    """
    folder = find_exports(folder)
    loaded = {}

    for name in config.REQUIRED_TABLES:
        path = os.path.join(folder, name + ".parquet").replace("\\", "/")
        con.execute(
            f"CREATE OR REPLACE TABLE {name} AS SELECT * FROM read_parquet('{path}')"
        )
        loaded[name] = con.execute(f"SELECT count(*) FROM {name}").fetchone()[0]

    return loaded


def exports_age_hours(folder=None):
    """How old is the CMHC data we're about to report on?

    Worth knowing: a dashboard built from three-week-old exports looks
    exactly like a dashboard built from fresh ones.
    """
    import time

    folder = folder or config.CMHC_EXPORTS
    path = os.path.join(folder, "fact_housing_activity.parquet")
    if not os.path.exists(path):
        return None
    return (time.time() - os.path.getmtime(path)) / 3600
