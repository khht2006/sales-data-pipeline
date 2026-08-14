"""Start here.

    python run.py           build the report
    python run.py open      open the dashboard in your browser
    python run.py test      run the tests
    python run.py where     show where it's looking for the CMHC data

This project reports on data built by cmhc-housing-analytics. Run that
project first:

    cd ../cmhc-housing-analytics && python run_all.py
"""

import os
import sys
import webbrowser

# Work from the project folder no matter where this was run from.
PROJECT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, PROJECT)
os.chdir(PROJECT)


def open_dashboard():
    from reporting import config

    if not os.path.exists(config.DASHBOARD):
        print("No dashboard yet. Run:  python run.py")
        return 1
    print(f"Opening {config.DASHBOARD}")
    webbrowser.open("file:///" + config.DASHBOARD.replace("\\", "/"))
    return 0


def show_where():
    from reporting import config, source

    print(f"Looking for the CMHC exports in:\n    {config.CMHC_EXPORTS}")
    print()
    try:
        source.find_exports()
        age = source.exports_age_hours()
        print(f"Found them. Last exported {age:.1f} hours ago.")
        return 0
    except source.MissingExports as error:
        print(error)
        return 1


def run_tests():
    import subprocess
    return subprocess.call([sys.executable, "-m", "pytest", "tests", "-q"])


def main():
    command = sys.argv[1] if len(sys.argv) > 1 else "run"

    if command == "open":
        return open_dashboard()
    if command == "where":
        return show_where()
    if command == "test":
        return run_tests()
    if command in ("run", ""):
        from reporting.main import run
        return run()

    print(__doc__)
    return 1


if __name__ == "__main__":
    sys.exit(main())
