"""Builds the dashboard.

Makes charts with matplotlib, turns them into text so they can sit inside the
HTML, and writes one .html file you can open in a browser.

Putting the images inside the file means the dashboard is self-contained -
you can email it and it still works, and it doesn't need Power BI to view.
"""

import base64
import io
import os
from datetime import datetime

import matplotlib

matplotlib.use("Agg")            # draw to a file, don't open a window
import matplotlib.pyplot as plt  # noqa: E402

from reporting import config, warehouse  # noqa: E402

BLUE = "#2a78d6"
RED = "#d03b3b"
GREY = "#898781"


def figure_to_text(fig):
    """Turn a matplotlib chart into text we can put inside the HTML."""
    buffer = io.BytesIO()
    fig.savefig(buffer, format="png", dpi=110, bbox_inches="tight")
    plt.close(fig)
    return base64.b64encode(buffer.getvalue()).decode()


def style_axes(ax):
    ax.grid(axis="y", color="#e1e0d9", linewidth=1)
    ax.set_axisbelow(True)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.tick_params(colors=GREY)


def make_starts_chart(monthly, unusual_months):
    """Housing starts per month, across the whole history."""
    fig, ax = plt.subplots(figsize=(9.5, 3.2))

    months = list(monthly["year_month"])
    starts = [float(v or 0) for v in monthly["starts"]]

    ax.plot(range(len(months)), starts, color=BLUE, linewidth=1.4)
    ax.fill_between(range(len(months)), starts, color=BLUE, alpha=0.10)

    for i, month in enumerate(months):
        if month in unusual_months:
            ax.plot(i, starts[i], "o", color=RED, markersize=7, zorder=5)

    ax.set_ylabel("Homes started")
    style_axes(ax)

    # One label per year-ish, otherwise 437 months of labels overlap
    step = max(1, len(months) // 10)
    ax.set_xticks(range(0, len(months), step))
    ax.set_xticklabels([months[i][:4] for i in range(0, len(months), step)])
    ax.set_xlim(-2, len(months) + 1)

    return figure_to_text(fig)


def make_province_chart(provinces):
    """Housing starts by province over the last 12 months."""
    fig, ax = plt.subplots(figsize=(9.5, 3.4))

    names = list(provinces["province_name"])[::-1]
    starts = [float(v or 0) for v in provinces["starts_12m"]][::-1]

    ax.barh(names, starts, color=BLUE, height=0.66)
    ax.set_xlabel("Homes started, last 12 months")
    ax.grid(axis="x", color="#e1e0d9", linewidth=1)
    ax.set_axisbelow(True)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.tick_params(colors=GREY)

    for i, value in enumerate(starts):
        ax.text(value, i, f"  {value:,.0f}", va="center", fontsize=9, color="#52514e")
    ax.set_xlim(0, max(starts) * 1.16 if starts else 1)

    return figure_to_text(fig)


def make_arrears_chart(arrears):
    """Share of mortgages 90+ days behind, nationally."""
    fig, ax = plt.subplots(figsize=(9.5, 2.6))

    months = list(arrears["year_month"])
    rates = [float(v or 0) for v in arrears["arrears_rate"]]

    ax.plot(range(len(months)), rates, color=BLUE, linewidth=1.8)
    ax.set_ylabel("% in arrears")
    style_axes(ax)

    step = max(1, len(months) // 10)
    ax.set_xticks(range(0, len(months), step))
    ax.set_xticklabels([months[i][:4] for i in range(0, len(months), step)])
    ax.set_xlim(-2, len(months) + 1)

    return figure_to_text(fig)


def make_backlog_chart(metro):
    """How many months to finish everything under construction."""
    fig, ax = plt.subplots(figsize=(9.5, 2.6))

    data = metro.dropna(subset=["backlog_months"])
    months = list(data["year_month"])
    values = [float(v) for v in data["backlog_months"]]

    ax.plot(range(len(months)), values, color=BLUE, linewidth=1.8)
    ax.set_ylabel("Months")
    style_axes(ax)

    step = max(1, len(months) // 10)
    ax.set_xticks(range(0, len(months), step))
    ax.set_xticklabels([months[i][:4] for i in range(0, len(months), step)])
    ax.set_xlim(-2, len(months) + 1)

    return figure_to_text(fig)


def build_dashboard(con, results, published=True, exports_age=None):
    """Write the dashboard HTML file."""
    monthly = warehouse.read(
        con, "SELECT * FROM national_monthly ORDER BY date_key")
    provinces = warehouse.read(
        con, "SELECT * FROM province_recent ORDER BY starts_12m DESC")
    arrears = warehouse.read(
        con, "SELECT * FROM arrears_monthly ORDER BY date_key")
    metro = warehouse.read(
        con, "SELECT * FROM metro_pipeline ORDER BY date_key")
    upstream = warehouse.read(
        con, "SELECT * FROM upstream_checks ORDER BY checks_run DESC")

    # Which months did the anomaly check flag? Pull them out of its message
    # so the chart and the check always agree with each other.
    unusual_months = set()
    for result in results:
        if result.name.startswith("unusual_") and not result.passed:
            for word in result.message.replace(",", " ").split():
                if len(word) == 7 and word[4] == "-":
                    unusual_months.add(word)

    starts_chart = make_starts_chart(monthly, unusual_months)
    province_chart = make_province_chart(provinces)
    arrears_chart = make_arrears_chart(arrears)
    backlog_chart = make_backlog_chart(metro)

    # --- headline numbers ---
    #
    # All four come from the metro table, on purpose. That's the one place
    # where starts, completions and under-construction all run to the same
    # month, so the four figures describe the same universe and can be
    # compared to each other. Mixing coverages here would put two numbers
    # side by side that count different places over different periods.
    metro_latest = metro.dropna(subset=["backlog_months"]).iloc[-1]
    starts_12m = float(metro_latest["starts_12m"])
    completions_12m = float(metro_latest["completions_12m"])
    under_construction = float(metro_latest["under_construction"])
    backlog_months = float(metro_latest["backlog_months"])
    metro_month = metro_latest["year_month"]

    # The long-run chart uses the national series instead, which covers more
    # of the country. Its last month is later than the metro one.
    latest = monthly.dropna(subset=["starts"]).iloc[-1]
    latest_month = latest["year_month"]

    latest_arrears = arrears.iloc[-1] if len(arrears) else None
    arrears_rate = float(latest_arrears["arrears_rate"]) if latest_arrears is not None else 0
    arrears_month = latest_arrears["year_month"] if latest_arrears is not None else "-"

    upstream_run = int(upstream["checks_run"].sum()) if len(upstream) else 0
    upstream_failed = int(upstream["checks_failed"].sum()) if len(upstream) else 0

    passed = sum(1 for r in results if r.passed)

    # --- banner ---
    errors = [r for r in results if not r.passed and r.severity == "error"]
    if not published:
        banner_class, banner_title = "bad", "Not updated - a serious check failed"
        banner_text = (
            f"{len(errors)} check(s) failed with severity 'error', so the numbers below "
            f"are from the last good run. The failing checks are listed further down.")
    elif passed < len(results):
        banner_class, banner_title = "warn", "Updated, with some warnings"
        banner_text = (
            f"{len(results) - passed} of {len(results)} checks failed, but none were "
            f"serious, so the numbers were updated.")
    else:
        banner_class, banner_title = "good", "All checks passed"
        banner_text = (
            f"All {len(results)} structural checks passed, on top of "
            f"{upstream_run:,} checks already run by the CMHC pipeline.")

    age_note = ""
    if exports_age is not None:
        age_note = (f" Source data was exported {exports_age:.0f} hours ago."
                    if exports_age >= 1 else " Source data was exported minutes ago.")

    # --- tables ---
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
            f"<td>{result.name}</td><td>{result.message}</td></tr>")

    upstream_rows = ""
    for _, row in upstream.iterrows():
        failed = int(row["checks_failed"])
        css = "pass" if failed == 0 else "fail"
        label = "PASS" if failed == 0 else f"{failed} FAILED"
        upstream_rows += (
            f"<tr><td><span class='tag {css}'>{label}</span></td>"
            f"<td>{row['check_name']}</td>"
            f"<td class='num'>{int(row['checks_run']):,}</td></tr>")

    province_rows = ""
    for _, row in provinces.iterrows():
        change = row["change_pct"]
        arrow = "" if change is None else ("▲" if float(change) >= 0 else "▼")
        css = "up" if change is not None and float(change) >= 0 else "down"
        change_text = "—" if change is None else f"{arrow} {abs(float(change)):.1f}%"
        province_rows += (
            f"<tr><td>{row['province_name']}</td>"
            f"<td class='num'>{float(row['starts_12m']):,.0f}</td>"
            f"<td class='num'>{float(row['starts_prev_12m']):,.0f}</td>"
            f"<td class='num {css}'>{change_text}</td></tr>")

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Canadian Housing Report</title>
<style>
  body {{ font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
         background: #f9f9f7; color: #0b0b0b; margin: 0; padding: 30px 20px; }}
  .page {{ max-width: 1000px; margin: 0 auto; }}
  h1 {{ font-size: 25px; margin: 0 0 4px; }}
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
          padding: 14px 18px; flex: 1; min-width: 155px; }}
  .box .label {{ color: #52514e; font-size: 12px; text-transform: uppercase;
                 letter-spacing: .04em; }}
  .box .value {{ font-size: 25px; font-weight: 600; margin-top: 4px;
                 font-variant-numeric: tabular-nums; }}
  .box .sub {{ color: #898781; font-size: 12px; margin-top: 2px; }}
  h2 {{ font-size: 16px; margin: 0 0 4px; }}
  .hint {{ color: #52514e; font-size: 13.5px; margin: 0 0 14px; }}
  img {{ width: 100%; height: auto; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 14px; }}
  th {{ text-align: left; color: #52514e; font-size: 11.5px; text-transform: uppercase;
        letter-spacing: .04em; padding: 0 8px 8px; border-bottom: 1px solid #e1e0d9; }}
  td {{ padding: 8px; border-bottom: 1px solid #f0efec; }}
  td.num {{ text-align: right; font-variant-numeric: tabular-nums; }}
  td.up {{ color: #0a7a0a; }}  td.down {{ color: #b32020; }}
  .tag {{ font-size: 11px; font-weight: 700; padding: 2px 7px; border-radius: 20px;
          white-space: nowrap; }}
  .tag.pass {{ background: #e6f5e6; color: #0a7a0a; }}
  .tag.warn {{ background: #fdf3dc; color: #8a5d00; }}
  .tag.fail {{ background: #fbe6e6; color: #b32020; }}
  footer {{ color: #898781; font-size: 13px; margin-top: 24px; line-height: 1.6; }}
</style>
</head>
<body>
<div class="page">

  <h1>Canadian Housing Report</h1>
  <p class="subtitle">Built automatically on {datetime.now().strftime('%d %B %Y at %H:%M')}
     &middot; data from the CMHC warehouse, {monthly['year_month'].iloc[0]} to {latest_month}</p>
  <p class="subtitle" style="margin-top:-16px;">The four figures below cover
     <strong>big metro areas</strong>, where all three construction stages run to the same
     month. The charts below them cover <strong>towns of 10,000 and over</strong>, a wider
     area with a longer history.</p>

  <div class="card banner {banner_class}">
    <h2>{banner_title}</h2>
    <p>{banner_text}{age_note}</p>
  </div>

  <div class="boxes">
    <div class="box"><div class="label">Homes started</div>
      <div class="value">{starts_12m:,.0f}</div><div class="sub">12 months to {metro_month}</div></div>
    <div class="box"><div class="label">Homes finished</div>
      <div class="value">{completions_12m:,.0f}</div><div class="sub">12 months to {metro_month}</div></div>
    <div class="box"><div class="label">Under construction</div>
      <div class="value">{under_construction:,.0f}</div><div class="sub">as of {metro_month}</div></div>
    <div class="box"><div class="label">Backlog</div>
      <div class="value">{backlog_months:.1f}</div><div class="sub">months to clear it</div></div>
    <div class="box"><div class="label">Mortgages in arrears</div>
      <div class="value">{arrears_rate:.2f}%</div><div class="sub">as of {arrears_month}</div></div>
    <div class="box"><div class="label">Checks passed</div>
      <div class="value">{passed}/{len(results)}</div><div class="sub">+ {upstream_run:,} upstream</div></div>
  </div>

  <div class="card">
    <h2>Homes started each month</h2>
    <p class="hint">Towns of 10,000 and over, all dwelling types. Red dots are months
       the anomaly check flagged as unusual against the rest of the series.</p>
    <img src="data:image/png;base64,{starts_chart}" alt="Housing starts per month since 1990">
  </div>

  <div class="card">
    <h2>Where homes are being started</h2>
    <p class="hint">Last 12 months of data, by province.</p>
    <img src="data:image/png;base64,{province_chart}" alt="Housing starts by province">
    <table style="margin-top:14px;">
      <tr><th>Province</th><th class="num">Last 12 months</th>
          <th class="num">12 months before</th><th class="num">Change</th></tr>
      {province_rows}
    </table>
  </div>

  <div class="card">
    <h2>How long to finish what's being built</h2>
    <p class="hint">Homes under construction across big metro areas, divided by how fast
       they're being finished. It has roughly doubled since 2015 &mdash; more is being
       started than finished.</p>
    <img src="data:image/png;base64,{backlog_chart}" alt="Backlog months over time">
  </div>

  <div class="card">
    <h2>Mortgages 90+ days behind</h2>
    <p class="hint">Share of all mortgages, nationally. A slow-moving number and an
       early warning sign for housing stress.</p>
    <img src="data:image/png;base64,{arrears_chart}" alt="Mortgage arrears rate over time">
  </div>

  <div class="card">
    <h2>Our structural checks ({passed} of {len(results)} passed)</h2>
    <p class="hint">These check the shape of the warehouse: unique keys, joins that hold,
       values in sensible ranges, no missing months.</p>
    <table>
      <tr><th>Status</th><th>Check</th><th>Details</th></tr>
      {check_rows}
    </table>
  </div>

  <div class="card">
    <h2>The CMHC pipeline's own checks</h2>
    <p class="hint">Run upstream, before this report ever sees the data. These compare
       every total against the figures Statistics Canada published.</p>
    <table>
      <tr><th>Status</th><th>Check</th><th class="num">Times run</th></tr>
      {upstream_rows}
    </table>
  </div>

  <footer>
    This report reads the parquet files exported by
    <strong>cmhc-housing-analytics</strong>. That project only writes those files when
    its own checks pass, so this dashboard can only ever show data it was willing to
    publish.<br>
    Sources: CMHC, Statistics Canada, Bank of Canada, Canadian Bankers Association.
  </footer>
</div>
</body>
</html>"""

    os.makedirs(os.path.dirname(config.DASHBOARD), exist_ok=True)
    with open(config.DASHBOARD, "w", encoding="utf-8") as f:
        f.write(html)

    return config.DASHBOARD
