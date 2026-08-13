"""Builds the dashboard.

Makes two charts with matplotlib, turns them into text so they can be pasted
straight into the HTML, and writes one .html file you can open in a browser.

Putting the images inside the HTML means the dashboard is a single file - you
can email it to someone and it still works.
"""

import base64
import io
import os
from datetime import datetime

import matplotlib

matplotlib.use("Agg")          # draw to a file, don't try to open a window
import matplotlib.pyplot as plt  # noqa: E402

from pipeline import database  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUTPUT_FILE = os.path.join(ROOT, "output", "dashboard.html")

BLUE = "#2a78d6"
RED = "#d03b3b"
GREY = "#898781"


def figure_to_text(fig):
    """Turn a matplotlib chart into text we can put inside the HTML."""
    buffer = io.BytesIO()
    fig.savefig(buffer, format="png", dpi=110, bbox_inches="tight")
    plt.close(fig)
    return base64.b64encode(buffer.getvalue()).decode()


def make_revenue_chart(daily, unusual_dates):
    """Line chart of revenue per day. Unusual days get a red dot."""
    fig, ax = plt.subplots(figsize=(9, 3.2))

    dates = list(daily["order_date"])
    revenue = list(daily["revenue_usd"])

    ax.plot(dates, revenue, color=BLUE, linewidth=2)
    ax.fill_between(range(len(dates)), revenue, color=BLUE, alpha=0.12)

    # Mark the unusual days
    for i, date in enumerate(dates):
        if date in unusual_dates:
            ax.plot(i, revenue[i], "o", color=RED, markersize=8, zorder=5)

    ax.set_ylabel("Revenue (USD)")
    ax.grid(axis="y", color="#e1e0d9", linewidth=1)
    ax.set_axisbelow(True)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)

    # Only show about 8 date labels, otherwise they overlap
    step = max(1, len(dates) // 8)
    ax.set_xticks(range(0, len(dates), step))
    ax.set_xticklabels([dates[i][5:] for i in range(0, len(dates), step)])
    ax.tick_params(colors=GREY)

    return figure_to_text(fig)


def make_category_chart(categories):
    """Bar chart of revenue per category."""
    fig, ax = plt.subplots(figsize=(9, 2.8))

    names = list(categories["category"])[::-1]      # biggest at the top
    revenue = list(categories["revenue_usd"])[::-1]

    ax.barh(names, revenue, color=BLUE, height=0.65)
    ax.set_xlabel("Revenue (USD)")
    ax.grid(axis="x", color="#e1e0d9", linewidth=1)
    ax.set_axisbelow(True)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.tick_params(colors=GREY)

    # Write the amount at the end of each bar
    for i, value in enumerate(revenue):
        ax.text(value, i, f"  ${value:,.0f}", va="center", fontsize=9, color="#52514e")

    return figure_to_text(fig)


def build_dashboard(con, results, published=True):
    """Write the dashboard HTML file."""
    daily = database.read(con, "SELECT * FROM daily_sales ORDER BY order_date")
    categories = database.read(con, "SELECT * FROM category_sales")

    # Which days did the anomaly check complain about? We pull the dates out
    # of its message so the chart and the check always agree.
    unusual_dates = set()
    for result in results:
        if result.name.startswith("unusual_") and not result.passed:
            for word in result.message.replace(",", " ").split():
                if len(word) == 10 and word[4] == "-":
                    unusual_dates.add(word)

    revenue_chart = make_revenue_chart(daily, unusual_dates)
    category_chart = make_category_chart(categories)

    # --- the numbers at the top ---
    total_revenue = daily["revenue_usd"].sum()
    total_orders = int(daily["orders"].sum())
    total_skipped = int(daily["rows_skipped"].sum())
    passed = sum(1 for r in results if r.passed)

    # --- the banner ---
    errors = [r for r in results if not r.passed and r.severity == "error"]
    if not published:
        banner_class, banner_title = "bad", "Not updated - a serious check failed"
        banner_text = (
            f"{len(errors)} check(s) failed with severity 'error', so the numbers "
            f"below are from the last good run. Look at the failed checks below."
        )
    elif passed < len(results):
        banner_class, banner_title = "warn", "Updated, with some warnings"
        banner_text = (
            f"{len(results) - passed} of {len(results)} checks failed, but none "
            f"were serious, so the numbers were updated."
        )
    else:
        banner_class, banner_title = "good", "All checks passed"
        banner_text = f"All {len(results)} checks passed."

    # --- build the tables ---
    check_rows = ""
    for result in sorted(results, key=lambda r: (r.passed, r.name)):
        if result.passed:
            label, css = "PASS", "pass"
        elif result.severity == "error":
            label, css = "FAIL", "fail"
        else:
            label, css = "WARN", "warn"
        check_rows += (
            f"<tr><td><span class='tag {css}'>{label}</span></td>"
            f"<td>{result.name}</td><td>{result.message}</td></tr>"
        )

    daily_rows = ""
    for _, row in daily.iloc[::-1].head(14).iterrows():
        daily_rows += (
            f"<tr><td>{row['order_date']}</td>"
            f"<td class='num'>{int(row['orders']):,}</td>"
            f"<td class='num'>{int(row['items_sold']):,}</td>"
            f"<td class='num'>${row['revenue_usd']:,.2f}</td>"
            f"<td class='num'>${row['profit_usd']:,.2f}</td>"
            f"<td class='num'>{int(row['rows_skipped']):,}</td></tr>"
        )

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Sales Dashboard</title>
<style>
  body {{ font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
         background: #f9f9f7; color: #0b0b0b; margin: 0; padding: 30px 20px; }}
  .page {{ max-width: 980px; margin: 0 auto; }}
  h1 {{ font-size: 24px; margin: 0 0 4px; }}
  .subtitle {{ color: #52514e; margin: 0 0 22px; font-size: 14px; }}
  .card {{ background: #fff; border: 1px solid #e1e0d9; border-radius: 8px;
           padding: 18px; margin-bottom: 18px; }}
  .banner {{ border-left: 4px solid #898781; }}
  .banner.good {{ border-left-color: #0ca30c; }}
  .banner.warn {{ border-left-color: #fab219; }}
  .banner.bad  {{ border-left-color: #d03b3b; }}
  .banner h2 {{ margin: 0 0 4px; font-size: 16px; }}
  .banner p {{ margin: 0; color: #52514e; font-size: 14px; }}
  .boxes {{ display: flex; gap: 14px; flex-wrap: wrap; margin-bottom: 18px; }}
  .box {{ background: #fff; border: 1px solid #e1e0d9; border-radius: 8px;
          padding: 14px 18px; flex: 1; min-width: 160px; }}
  .box .label {{ color: #52514e; font-size: 12px; text-transform: uppercase; }}
  .box .value {{ font-size: 26px; font-weight: 600; margin-top: 4px; }}
  h2 {{ font-size: 16px; margin: 0 0 12px; }}
  img {{ width: 100%; height: auto; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 14px; }}
  th {{ text-align: left; color: #52514e; font-size: 12px; text-transform: uppercase;
        padding: 0 8px 8px; border-bottom: 1px solid #e1e0d9; }}
  td {{ padding: 8px; border-bottom: 1px solid #f0efec; }}
  td.num {{ text-align: right; }}
  .tag {{ font-size: 11px; font-weight: 700; padding: 2px 7px; border-radius: 20px; }}
  .tag.pass {{ background: #e6f5e6; color: #0a7a0a; }}
  .tag.warn {{ background: #fdf3dc; color: #8a5d00; }}
  .tag.fail {{ background: #fbe6e6; color: #b32020; }}
  footer {{ color: #898781; font-size: 13px; margin-top: 24px; }}
</style>
</head>
<body>
<div class="page">

  <h1>Sales Dashboard</h1>
  <p class="subtitle">Built automatically on {datetime.now().strftime('%d %B %Y at %H:%M')}</p>

  <div class="card banner {banner_class}">
    <h2>{banner_title}</h2>
    <p>{banner_text}</p>
  </div>

  <div class="boxes">
    <div class="box"><div class="label">Revenue</div>
      <div class="value">${total_revenue:,.0f}</div></div>
    <div class="box"><div class="label">Orders</div>
      <div class="value">{total_orders:,}</div></div>
    <div class="box"><div class="label">Checks passed</div>
      <div class="value">{passed}/{len(results)}</div></div>
    <div class="box"><div class="label">Rows skipped</div>
      <div class="value">{total_skipped:,}</div></div>
  </div>

  <div class="card">
    <h2>Revenue per day</h2>
    <img src="data:image/png;base64,{revenue_chart}" alt="Revenue per day">
  </div>

  <div class="card">
    <h2>Revenue by category</h2>
    <img src="data:image/png;base64,{category_chart}" alt="Revenue by category">
  </div>

  <div class="card">
    <h2>Data quality checks ({passed} of {len(results)} passed)</h2>
    <table>
      <tr><th>Status</th><th>Check</th><th>Details</th></tr>
      {check_rows}
    </table>
  </div>

  <div class="card">
    <h2>Last 14 days</h2>
    <table>
      <tr><th>Date</th><th class="num">Orders</th><th class="num">Items</th>
          <th class="num">Revenue</th><th class="num">Profit</th>
          <th class="num">Skipped</th></tr>
      {daily_rows}
    </table>
  </div>

  <footer>Made by the sales data pipeline. Everything is in one file, so you
  can email it and it still works.</footer>
</div>
</body>
</html>"""

    os.makedirs(os.path.dirname(OUTPUT_FILE), exist_ok=True)
    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        f.write(html)

    return OUTPUT_FILE
