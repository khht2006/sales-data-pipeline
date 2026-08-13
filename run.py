"""Start here.

    python run.py setup     make the fake source data (run this first)
    python run.py           run the pipeline
    python run.py open      open the dashboard in your browser
    python run.py test      run the tests
    python run.py fix       fix the products CSV, so the pipeline can pass
"""

import os
import sys
import webbrowser

# Make sure Python can find the 'pipeline' folder no matter where you run
# this from, and work relative to the project folder.
PROJECT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, PROJECT)
os.chdir(PROJECT)


def setup():
    from pipeline.make_data import build
    build()
    print()
    print("Now run:  python run.py")
    return 0


def fix_products_csv():
    """Pretend finance sent us a corrected CSV.

    The first run fails because the products file has a duplicate row and a
    missing cost. This writes a clean version so the next run can pass.
    """
    import random

    import pandas as pd

    from pipeline.make_data import make_products

    products = make_products(random.Random(42))
    path = os.path.join(PROJECT, "data", "input", "products.csv")
    products.to_csv(path, index=False)

    print(f"Wrote a clean products.csv ({len(products)} products, no duplicates,")
    print("no missing costs).")
    print()
    print("Now run:  python run.py")
    return 0


def open_dashboard():
    path = os.path.join(PROJECT, "output", "dashboard.html")
    if not os.path.exists(path):
        print("No dashboard yet. Run:  python run.py")
        return 1
    print(f"Opening {path}")
    webbrowser.open("file:///" + path.replace("\\", "/"))
    return 0


def run_tests():
    import subprocess
    return subprocess.call([sys.executable, "-m", "pytest", "tests", "-q"])


def main():
    command = sys.argv[1] if len(sys.argv) > 1 else "run"

    if command == "setup":
        return setup()
    if command == "fix":
        return fix_products_csv()
    if command == "open":
        return open_dashboard()
    if command == "test":
        return run_tests()
    if command in ("run", ""):
        from pipeline.main import run
        return run()

    print(__doc__)
    return 1


if __name__ == "__main__":
    sys.exit(main())
