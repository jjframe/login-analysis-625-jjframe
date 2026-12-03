"""Login audit bot.

Applies rule-based tests to the login log and employee list, and regenerates
FACTS.md from scratch on every run. Never hand-edit FACTS.md.

Usage:
    python3 bot.py
"""

from pathlib import Path

import matplotlib

matplotlib.use("Agg")  # render charts to files, no display needed
import matplotlib.pyplot as plt
import pandas as pd

COURSE = "625"
NETID = "jjframe"

ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"
LOGIN_LOG = DATA_DIR / "login_log.csv.gz"
EMPLOYEES = DATA_DIR / "employee_data.csv"
FACTS = ROOT / "FACTS.md"
CHARTS_DIR = ROOT / "charts"
EMPLOYEE_LOGINS_CSV = ROOT / "employee_logins.csv"

DAY_ORDER = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]

# Chart styling (single-series bar chart on a light surface)
BAR_COLOR = "#257de0"
TEXT_PRIMARY = "#191919"
TEXT_SECONDARY = "#666666"
GRID_COLOR = "#e5e5e5"


# ---------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------

def load_logins() -> pd.DataFrame:
    """Read the compressed login log and add a combined Timestamp column."""
    df = pd.read_csv(LOGIN_LOG, compression="gzip")
    df["Date"] = pd.to_datetime(df["Date"], format="%Y-%m-%d")
    df["Timestamp"] = pd.to_datetime(
        df["Date"].dt.strftime("%Y-%m-%d") + " " + df["LoginTime"],
        format="%Y-%m-%d %H:%M:%S",
    )
    return df


def load_employees() -> pd.DataFrame:
    """Read the employee list; dates are M/D/YYYY, blank EndDate = still employed."""
    df = pd.read_csv(EMPLOYEES)
    df["StartDate"] = pd.to_datetime(df["StartDate"], format="%m/%d/%Y")
    df["EndDate"] = pd.to_datetime(df["EndDate"], format="%m/%d/%Y")  # blank -> NaT
    return df


# ---------------------------------------------------------------------------
# Sections of FACTS.md — each returns a list of markdown lines
# ---------------------------------------------------------------------------

def section_overview(logins: pd.DataFrame, employees: pd.DataFrame) -> list[str]:
    still_employed = employees["EndDate"].isna().sum()
    return [
        "## Data overview",
        "",
        "| Fact | Value |",
        "|---|---|",
        f"| Login attempts | {len(logins):,} |",
        f"| Employees | {len(employees):,} |",
        f"| Employees still employed (blank EndDate) | {still_employed:,} |",
        f"| Employees terminated | {len(employees) - still_employed:,} |",
        f"| First login date | {logins['Date'].min():%Y-%m-%d} |",
        f"| Last login date | {logins['Date'].max():%Y-%m-%d} |",
        f"| Lowest LogEntry | {logins['LogEntry'].min():,} |",
        f"| Highest LogEntry | {logins['LogEntry'].max():,} |",
        "",
    ]


def chart_logins_by_day(counts: pd.Series) -> Path:
    """Bar chart of login attempts by day of week; returns the PNG path."""
    CHARTS_DIR.mkdir(exist_ok=True)
    path = CHARTS_DIR / "logins_by_day_of_week.png"

    fig, ax = plt.subplots(figsize=(8, 4.5), dpi=150)
    labels = [d[:3] for d in counts.index]
    bars = ax.bar(labels, counts.values, color=BAR_COLOR, width=0.7, zorder=2)
    for bar, value in zip(bars, counts.values):
        ax.annotate(f"{value:,}", (bar.get_x() + bar.get_width() / 2, value),
                    xytext=(0, 4), textcoords="offset points",
                    ha="center", va="bottom", fontsize=9, color=TEXT_PRIMARY)

    ax.set_title("Login attempts by day of week", loc="left",
                 fontsize=13, color=TEXT_PRIMARY, pad=12)
    ax.set_ylabel("Login attempts", color=TEXT_SECONDARY)
    ax.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v:,.0f}"))
    ax.grid(axis="y", color=GRID_COLOR, linewidth=0.8, zorder=0)
    ax.tick_params(colors=TEXT_SECONDARY, length=0)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(TEXT_SECONDARY)
    ax.set_ylim(0, counts.max() * 1.12)

    fig.tight_layout()
    fig.savefig(path, facecolor="white")
    plt.close(fig)
    return path


def section_part2(logins: pd.DataFrame, employees: pd.DataFrame) -> list[str]:
    """Part 2: totals, failure rate, logins by day of week, attempts per active day."""
    # a. Total login attempts
    total = len(logins)

    # b. Percentage of all logins that failed
    failures = (logins["LoginSuccess"] == "Failure").sum()
    failure_pct = round(failures / total * 100, 2)

    # c. Login attempts by day of week (Monday-Sunday order)
    by_day = logins["Date"].dt.day_name().value_counts().reindex(DAY_ORDER, fill_value=0)
    chart_path = chart_logins_by_day(by_day)
    chart_rel = chart_path.relative_to(ROOT).as_posix()

    # d. Average attempts per employee per day they were active.
    #    Only usernames in employee_data.csv count; an "active day" is a
    #    (UserName, Date) pair with at least one attempt (success or failure).
    emp_logins = logins[logins["UserName"].isin(employees["UserName"])]
    active_days = emp_logins.groupby(["UserName", "Date"]).size()
    avg_per_active_day = round(len(emp_logins) / len(active_days), 2)

    lines = [
        "## Part 2 — Login volume",
        "",
        "| Fact | Value |",
        "|---|---|",
        f"| a. Total login attempts | {total:,} |",
        f"| b. Failed login attempts | {failures:,} |",
        f"| b. Percentage of all logins that failed | {failure_pct:.2f}% |",
        f"| d. Average login attempts per employee per active day | {avg_per_active_day:.2f} |",
        "",
        "_d. counts only usernames in `employee_data.csv` "
        f"({len(emp_logins):,} attempts over {len(active_days):,} employee-days with at least one attempt)._",
        "",
        "### c. Login attempts by day of week",
        "",
        "| Day | Login attempts |",
        "|---|---|",
    ]
    lines += [f"| {day} | {count:,} |" for day, count in by_day.items()]
    lines += [
        "",
        f"![Login attempts by day of week]({chart_rel})",
        "",
    ]
    return lines


def section_employee_logins(logins: pd.DataFrame, employees: pd.DataFrame) -> list[str]:
    """Join employees to the log; write per-employee success/failure counts to CSV."""
    # Count Success / Failure attempts per username.
    counts = (
        logins.groupby(["UserName", "LoginSuccess"]).size()
        .unstack("LoginSuccess")
        .reindex(columns=["Success", "Failure"])
    )

    # Left join: every employee gets a row, even with no attempts in the log.
    joined = employees.merge(counts, left_on="UserName", right_index=True, how="left")

    # An employee with no matching log rows made zero attempts: that is a real
    # count of 0, not a missing field. Only these two count columns are filled;
    # nothing else from the join is defaulted.
    result = pd.DataFrame({
        "UserName": joined["UserName"],
        "EmployeeName": joined["FirstName"] + " " + joined["LastName"],
        "SuccessfulLogins": joined["Success"].fillna(0).astype(int),
        "FailedLogins": joined["Failure"].fillna(0).astype(int),
    })

    # Most successful logins first; ties broken by UserName A-Z for a stable order.
    result = result.sort_values(
        ["SuccessfulLogins", "UserName"], ascending=[False, True], kind="stable"
    )
    result.to_csv(EMPLOYEE_LOGINS_CSV, index=False)

    no_attempts = ((result["SuccessfulLogins"] == 0) & (result["FailedLogins"] == 0)).sum()
    return [
        "## Employee login totals",
        "",
        f"Saved to [`{EMPLOYEE_LOGINS_CSV.name}`]({EMPLOYEE_LOGINS_CSV.name}) — one row per employee, "
        "sorted by SuccessfulLogins (descending), ties by UserName (A–Z).",
        "",
        "| Fact | Value |",
        "|---|---|",
        f"| Rows in {EMPLOYEE_LOGINS_CSV.name} | {len(result):,} |",
        f"| Employees with no login attempts at all | {no_attempts:,} |",
        "",
    ]


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> None:
    logins = load_logins()
    employees = load_employees()

    lines = [
        "# FACTS",
        "",
        f"**Course/NetID:** ACC {COURSE}, {NETID}",
        "",
        "_Generated by `bot.py` — do not edit by hand. Re-run `python3 bot.py` to refresh._",
        "",
    ]
    lines += section_overview(logins, employees)
    lines += section_part2(logins, employees)
    lines += section_employee_logins(logins, employees)

    FACTS.write_text("\n".join(lines))
    print(f"Wrote {FACTS.name}")


if __name__ == "__main__":
    main()
