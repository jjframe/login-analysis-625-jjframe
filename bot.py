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
import numpy as np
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
FAILURE_RATES_CSV = ROOT / "username_failure_rates.csv"
POST_TERMINATION_CSV = ROOT / "post_termination_logins.csv"
INACTIVE_CSV = ROOT / "inactive_accounts.csv"
MISSING_LOG_CSV = ROOT / "missing_log_entries.csv"
HOLIDAY_CSV = ROOT / "holiday_summary.csv"

# Company holidays in 2022 (company closed).
HOLIDAYS = {
    "Memorial Day": "2022-05-30",
    "Independence Day": "2022-07-04",
    "Labor Day": "2022-09-05",
    "Thanksgiving": "2022-11-24",
}
HOLIDAY_BASELINE_WEEKS = 4   # baseline = same weekday within +/- this many weeks
HOME_COUNTRY = "United States"

DISTANCE_CSV = ROOT / "distance_flags.csv"
EARTH_RADIUS_MILES = 3958.8
TRAVEL_MIN_MILES = 100.0     # ignore moves shorter than this (approximate-coordinate jitter)
TRAVEL_MAX_DRIVE_MPH = 65.0  # faster than this between logins = could not have driven
AIRLINER_MPH = 500.0         # faster than this = physically impossible
# IP-geolocation placeholder for "somewhere in the US" — not a real location.
PLACEHOLDER_LATLON = (38.0, -97.0)

STREAKS_CSV = ROOT / "failure_streaks.csv"
LOCKOUT_REFERENCE = 5       # a typical lockout blocks the account after this many failures in a row
LOCKOUT_WINDOW_MIN = 30     # a time-based lockout of this length would still block a quick retry
STREAK_CHART_CAP = 11       # streak lengths at or above this are grouped into one "11+" bar

INACTIVE_AS_OF = pd.Timestamp("2022-12-01")   # "as of" date for the inactivity test
INACTIVE_MIN_DAYS = 30                         # flag at or above this many days

FAILURE_CHART_TOP_N = 15         # usernames shown in the failure-rate chart
FAILURE_HIGHLIGHT_PCT = 75.0     # bars at or above this failure rate are highlighted

DAY_ORDER = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]

# Chart styling (single-series bar chart on a light surface)
BAR_COLOR = "#257de0"
TEXT_PRIMARY = "#191919"
TEXT_SECONDARY = "#666666"
GRID_COLOR = "#e5e5e5"
FLAG_COLOR = "#dc3c3d"     # highlighted (flagged) bars
MUTED_COLOR = "#b4b4b4"    # everything else


# ---------------------------------------------------------------------------
# Charts
# ---------------------------------------------------------------------------

def save_chart(fig, path: Path) -> None:
    """Save a figure byte-for-byte reproducibly (no version/timestamp metadata)."""
    fig.savefig(path, facecolor="white", metadata={"Software": None})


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
    save_chart(fig, path)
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


def chart_username_failure_rates(top: pd.DataFrame, overall_pct: float) -> Path:
    """Horizontal bars of the highest failure-rate usernames; flagged bars in red."""
    CHARTS_DIR.mkdir(exist_ok=True)
    path = CHARTS_DIR / "username_failure_rates.png"

    data = top.iloc[::-1]  # barh draws bottom-up; reverse so rank 1 is on top
    flagged = data["FailureRatePct"] >= FAILURE_HIGHLIGHT_PCT
    colors = [FLAG_COLOR if f else MUTED_COLOR for f in flagged]

    fig, ax = plt.subplots(figsize=(9, 6.5), dpi=150)
    bars = ax.barh(data["UserName"], data["FailureRatePct"], color=colors,
                   height=0.7, zorder=2)

    for bar, (_, row), is_flag in zip(bars, data.iterrows(), flagged):
        ax.annotate(
            f"{row['FailureRatePct']:.1f}%  ({row['FailedLogins']:,} of {row['TotalAttempts']:,})",
            (bar.get_width(), bar.get_y() + bar.get_height() / 2),
            xytext=(5, 0), textcoords="offset points", ha="left", va="center",
            fontsize=8.5, color=TEXT_PRIMARY, fontweight="bold" if is_flag else "normal",
        )

    ax.axvline(overall_pct, color=TEXT_SECONDARY, linestyle="--", linewidth=1, zorder=3)
    ax.annotate(f"Overall failure rate {overall_pct:.2f}%", (overall_pct, 1.0),
                xycoords=("data", "axes fraction"), xytext=(4, -2),
                textcoords="offset points", ha="left", va="top",
                fontsize=8.5, color=TEXT_SECONDARY)

    ax.set_title(f"Top {len(top)} usernames by login failure rate", loc="left",
                 fontsize=13, color=TEXT_PRIMARY, pad=24)
    ax.text(0, 1.02,
            f"Red = failure rate \u2265 {FAILURE_HIGHLIGHT_PCT:.0f}%   \u00b7   "
            "labels show failed of total attempts",
            transform=ax.transAxes, fontsize=9, color=TEXT_SECONDARY, va="bottom")
    ax.set_xlabel("Failure rate (% of that username's attempts)", color=TEXT_SECONDARY)
    ax.set_xlim(0, 125)
    ax.set_xticks(range(0, 101, 25))
    ax.xaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v:.0f}%"))
    ax.grid(axis="x", color=GRID_COLOR, linewidth=0.8, zorder=0)
    ax.tick_params(colors=TEXT_SECONDARY, length=0)
    for label, is_flag in zip(ax.get_yticklabels(), flagged):
        label.set_color(TEXT_PRIMARY)
        if is_flag:
            label.set_fontweight("bold")
    for side in ("top", "right", "bottom"):
        ax.spines[side].set_visible(False)
    ax.spines["left"].set_color(TEXT_SECONDARY)

    fig.tight_layout()
    save_chart(fig, path)
    plt.close(fig)
    return path


def section_username_failure_rates(logins: pd.DataFrame) -> list[str]:
    """Failure rate for every username in the log (employees and non-employees)."""
    rates = (
        logins.assign(Failed=logins["LoginSuccess"] == "Failure")
        .groupby("UserName")
        .agg(TotalAttempts=("Failed", "size"), FailedLogins=("Failed", "sum"))
        .reset_index()
    )
    rates["FailedLogins"] = rates["FailedLogins"].astype(int)
    rates["FailureRatePct"] = (rates["FailedLogins"] / rates["TotalAttempts"] * 100).round(2)

    # Highest rate first; ties by more attempts, then UserName A-Z.
    rates = rates.sort_values(
        ["FailureRatePct", "TotalAttempts", "UserName"],
        ascending=[False, False, True], kind="stable",
    ).reset_index(drop=True)
    rates.insert(0, "Rank", range(1, len(rates) + 1))
    rates.to_csv(FAILURE_RATES_CSV, index=False)

    overall_pct = (logins["LoginSuccess"] == "Failure").mean() * 100
    median_pct = rates["FailureRatePct"].median()
    top = rates.head(FAILURE_CHART_TOP_N)
    chart_rel = chart_username_failure_rates(top, overall_pct).relative_to(ROOT).as_posix()
    n_flagged = (rates["FailureRatePct"] >= FAILURE_HIGHLIGHT_PCT).sum()

    lines = [
        "## Username failure rates",
        "",
        f"Full ranking of all usernames in the log saved to "
        f"[`{FAILURE_RATES_CSV.name}`]({FAILURE_RATES_CSV.name}) "
        "(sorted by failure rate descending; ties by more attempts, then UserName A–Z).",
        "",
        "| Fact | Value |",
        "|---|---|",
        f"| Usernames ranked | {len(rates):,} |",
        f"| Fewest attempts by any username | {rates['TotalAttempts'].min():,} |",
        f"| Overall failure rate (all attempts) | {overall_pct:.2f}% |",
        f"| Median username failure rate | {median_pct:.2f}% |",
        f"| Usernames at or above {FAILURE_HIGHLIGHT_PCT:.0f}% failure | {n_flagged:,} |",
        "",
        f"### Top {len(top)} by failure rate",
        "",
        "| Rank | UserName | Attempts | Failed | Failure rate |",
        "|---|---|---|---|---|",
    ]
    lines += [
        f"| {r.Rank} | {r.UserName} | {r.TotalAttempts:,} | {r.FailedLogins:,} | {r.FailureRatePct:.2f}% |"
        for r in top.itertuples()
    ]
    lines += [
        "",
        f"![Top {len(top)} usernames by login failure rate]({chart_rel})",
        "",
    ]
    return lines


def section_post_termination_logins(logins: pd.DataFrame, employees: pd.DataFrame) -> list[str]:
    """Logins dated 1+ days after the employee's EndDate."""
    # Inner join: only logins whose username is an employee. Employees with a
    # blank EndDate (still employed) keep NaT, and NaT comparisons are False,
    # so they can never be flagged — a missing EndDate is never treated as a date.
    joined = logins.merge(employees, on="UserName", how="inner")
    days_after = (joined["Date"] - joined["EndDate"]).dt.days
    post = joined[days_after >= 1]

    result = pd.DataFrame({
        "LogEntry": post["LogEntry"],
        "EmployeeName": post["FirstName"] + " " + post["LastName"],
        "EndDate": post["EndDate"].dt.strftime("%Y-%m-%d"),
        "LoginDate": post["Date"].dt.strftime("%Y-%m-%d"),
        "LoginSuccess": post["LoginSuccess"],
    }).sort_values("LogEntry", kind="stable")
    result.to_csv(POST_TERMINATION_CSV, index=False)

    same_day = (days_after == 0).sum()
    succeeded = (post["LoginSuccess"] == "Success").sum()
    by_person = (
        post.groupby("UserName")
        .agg(EmployeeName=("FirstName", "first"), LastName=("LastName", "first"),
             EndDate=("EndDate", "first"), FirstAfter=("Date", "min"),
             LastAfter=("Date", "max"), Attempts=("LogEntry", "size"),
             Succeeded=("LoginSuccess", lambda x: (x == "Success").sum()))
        .sort_values(["Attempts", "EndDate"], ascending=[False, True])
    )

    lines = [
        "## Post-termination logins",
        "",
        "Rule: login `Date` is 1 or more days after the employee's `EndDate`. "
        f"Full list saved to [`{POST_TERMINATION_CSV.name}`]({POST_TERMINATION_CSV.name}) "
        "(sorted by LogEntry ascending).",
        "",
        "| Fact | Value |",
        "|---|---|",
        f"| Post-termination login attempts | {len(result):,} |",
        f"| — succeeded | {succeeded:,} |",
        f"| — failed | {len(result) - succeeded:,} |",
        f"| Former employees involved | {len(by_person):,} |",
        f"| Logins on the termination day itself (not flagged) | {same_day:,} |",
        "",
        "| UserName | EmployeeName | EndDate | First login after | Last login after | Attempts | Succeeded |",
        "|---|---|---|---|---|---|---|",
    ]
    lines += [
        f"| {u} | {r.EmployeeName} {r.LastName} | {r.EndDate:%Y-%m-%d} | {r.FirstAfter:%Y-%m-%d} "
        f"| {r.LastAfter:%Y-%m-%d} | {r.Attempts:,} | {r.Succeeded:,} |"
        for u, r in by_person.iterrows()
    ]
    lines.append("")
    return lines


def section_inactive_accounts(logins: pd.DataFrame, employees: pd.DataFrame) -> list[str]:
    """Current employees with logins whose last attempt is 30+ days before the as-of date."""
    current = employees.loc[employees["EndDate"].isna(), "UserName"]
    current_logins = logins[logins["UserName"].isin(current)]

    def last_dates(df: pd.DataFrame) -> pd.Series:
        return df.groupby("UserName")["Date"].max()

    # "Logged in" = any attempt. Success-only is computed as a cross-check.
    last_any = last_dates(current_logins)
    last_success = last_dates(current_logins[current_logins["LoginSuccess"] == "Success"])

    def flag(last: pd.Series) -> pd.DataFrame:
        df = last.rename("LastLoginDate").reset_index()
        df["TimeToLogin"] = (INACTIVE_AS_OF - df["LastLoginDate"]).dt.days
        return df[df["TimeToLogin"] >= INACTIVE_MIN_DAYS].sort_values(
            ["TimeToLogin", "UserName"], ascending=[False, True], kind="stable")

    result = flag(last_any)
    success_only = flag(last_success)
    same = sorted(result["UserName"]) == sorted(success_only["UserName"])

    out = result.assign(LastLoginDate=result["LastLoginDate"].dt.strftime("%Y-%m-%d"))
    out.to_csv(INACTIVE_CSV, index=False)

    lines = [
        "## Inactive accounts (not terminated)",
        "",
        f"Rule: blank `EndDate`, at least one login attempt, and last attempt "
        f"{INACTIVE_MIN_DAYS}+ days before {INACTIVE_AS_OF:%Y-%m-%d}. "
        f"Saved to [`{INACTIVE_CSV.name}`]({INACTIVE_CSV.name}).",
        "",
        "| Fact | Value |",
        "|---|---|",
        f"| Current employees | {len(current):,} |",
        f"| Current employees with at least one attempt | {len(last_any):,} |",
        f"| Flagged inactive ({INACTIVE_MIN_DAYS}+ days) | {len(result):,} |",
        f"| Same result using successful logins only | {'Yes' if same else 'No'} |",
        "",
        "| UserName | LastLoginDate | TimeToLogin (days) |",
        "|---|---|---|",
    ]
    lines += [f"| {r.UserName} | {r.LastLoginDate} | {r.TimeToLogin} |" for r in out.itertuples()]
    lines.append("")
    return lines


def section_non_employee_logins(logins: pd.DataFrame, employees: pd.DataFrame) -> list[str]:
    """Login attempts whose UserName is not in the employee file."""
    non_emp = logins[~logins["UserName"].isin(employees["UserName"])]
    succeeded = (non_emp["LoginSuccess"] == "Success").sum()
    failed = non_emp[non_emp["LoginSuccess"] == "Failure"]
    by_country = failed["Country"].value_counts()
    by_country = by_country.sort_index().sort_values(ascending=False, kind="stable")
    usernames = ", ".join(f"`{u}`" for u in sorted(non_emp["UserName"].unique()))

    lines = [
        "## Non-employee logins",
        "",
        "Login attempts whose `UserName` does not appear in `employee_data.csv`.",
        "",
        "| Fact | Value |",
        "|---|---|",
        f"| Attempts not matching any employee | {len(non_emp):,} |",
        f"| — succeeded | {succeeded:,} |",
        f"| — failed | {len(failed):,} |",
        f"| Usernames involved | {usernames or 'none'} |",
        f"| Countries the failures came from | {len(by_country):,} |",
        "",
        "### Failures by country",
        "",
        "| Country | Failed attempts |",
        "|---|---|",
    ]
    lines += [f"| {c} | {n:,} |" for c, n in by_country.items()]
    lines.append("")
    return lines


def section_missing_log_entries(logins: pd.DataFrame) -> list[str]:
    """Missing LogEntry IDs (should increase by exactly 1) plus evidence on whose records they were."""
    ids = logins["LogEntry"]
    duplicates = ids.duplicated().sum()
    full_range = pd.RangeIndex(ids.min(), ids.max() + 1)
    missing = full_range.difference(pd.Index(ids)).sort_values()
    pd.DataFrame({"LogEntry": missing}).to_csv(MISSING_LOG_CSV, index=False)

    lines = [
        "## Missing LogEntry records",
        "",
        "Rule: `LogEntry` should increase by exactly 1 per attempt with no gaps. "
        f"Every missing ID saved to [`{MISSING_LOG_CSV.name}`]({MISSING_LOG_CSV.name}) (ascending).",
        "",
        "| Fact | Value |",
        "|---|---|",
        f"| Expected IDs ({ids.min():,} to {ids.max():,}) | {len(full_range):,} |",
        f"| Rows in the log | {len(ids):,} |",
        f"| Duplicate LogEntry IDs | {duplicates:,} |",
        f"| **Missing LogEntry IDs** | **{len(missing):,}** |",
    ]
    if len(missing) == 0:
        return lines + [""]

    # Group consecutive missing IDs into gaps.
    m = pd.Series(missing)
    gap_id = (m.diff() != 1).cumsum()
    gaps = m.groupby(gap_id).agg(Start="min", End="max", Size="size").reset_index(drop=True)

    # Locate each gap by the record just before it and the record just after it.
    by_id = logins.set_index("LogEntry")
    before = by_id.loc[gaps["Start"] - 1]
    after = by_id.loc[gaps["End"] + 1]
    gaps["GapDate"] = before["Date"].dt.strftime("%Y-%m-%d").to_numpy()
    gaps["Before"] = before["Timestamp"].to_numpy()
    gaps["After"] = after["Timestamp"].to_numpy()

    size_counts = gaps["Size"].value_counts().sort_index()
    by_date = gaps.groupby("GapDate").agg(
        Gaps=("Size", "size"), Missing=("Size", "sum"),
        FirstGapAfter=("Before", "min"), LastGapBefore=("After", "max"),
    )

    lines += [
        f"| Separate gaps | {len(gaps):,} |",
        "| Gap sizes | " + ", ".join(f"{n:,} gap(s) of {k}" for k, n in size_counts.items()) + " |",
        f"| Days with gaps | {len(by_date):,} |",
        "",
        "### Gaps by date",
        "",
        "Each gap is dated by the record just before it. Times are the record before the "
        "first gap and the record after the last gap that day.",
        "",
        "| Date | Day | Gaps | Missing IDs | First gap after | Last gap before |",
        "|---|---|---|---|---|---|",
    ]
    lines += [
        f"| {d} | {pd.Timestamp(d):%a} | {r.Gaps} | {r.Missing} | {r.FirstGapAfter:%H:%M:%S} "
        f"| {r.LastGapBefore:%Y-%m-%d %H:%M:%S} |"
        for d, r in by_date.iterrows()
    ]

    # Evidence: whose records could be missing? Usernames active in the log that
    # have no attempts at all on any gap date, ranked by how active they normally are.
    gap_dates = pd.to_datetime(by_date.index)
    on_gap_days = set(logins.loc[logins["Date"].isin(gap_dates), "UserName"])
    profile = logins.groupby("UserName").agg(
        ActiveDays=("Date", "nunique"), Attempts=("LogEntry", "size"),
        FirstActive=("Date", "min"), LastActive=("Date", "max"),
        EarliestHour=("Timestamp", lambda t: t.dt.hour.min()),
    )
    absent = profile[~profile.index.isin(on_gap_days)].copy()
    absent["AvgPerActiveDay"] = (absent["Attempts"] / absent["ActiveDays"]).round(1)
    absent = absent.sort_values(["ActiveDays", "Attempts"], ascending=False)
    missing_per_gap_day = len(missing) / len(by_date)

    lines += [
        "",
        "### Usernames with no attempts on any gap date",
        "",
        f"Usernames in the log that made zero attempts on all {len(by_date)} gap dates, "
        "ranked by active days. Compare their usual daily volume with "
        f"**{missing_per_gap_day:.1f} missing IDs per gap date** "
        f"({len(missing):,} ÷ {len(by_date)}).",
        "",
        "| UserName | Active days | Attempts | Avg attempts per active day | Earliest login hour "
        "| First active | Last active |",
        "|---|---|---|---|---|---|---|",
    ]
    lines += [
        f"| {u} | {r.ActiveDays} | {r.Attempts:,} | {r.AvgPerActiveDay} | {r.EarliestHour:02d}:00 "
        f"| {r.FirstActive:%Y-%m-%d} | {r.LastActive:%Y-%m-%d} |"
        for u, r in absent.iterrows()
    ] or ["| _none_ | | | | | | |"]

    # For each such username: last active day before and first after each gap stretch.
    for u in absent.index[:3]:
        days = pd.Series(sorted(logins.loc[logins["UserName"] == u, "Date"].unique()))
        lines += ["", f"**{u} — activity around the gap dates**", "",
                  "| Gap date | Last active before | Next active after |", "|---|---|---|"]
        for d in gap_dates:
            prev = days[days < d].max()
            nxt = days[days > d].min()
            lines.append(f"| {d:%Y-%m-%d} | {prev:%Y-%m-%d} | {nxt:%Y-%m-%d} |"
                         if pd.notna(prev) and pd.notna(nxt) else f"| {d:%Y-%m-%d} | — | — |")
    lines.append("")
    return lines


def chart_holidays(summary: pd.DataFrame) -> Path:
    """Grouped bars: one group per holiday, actual vs baseline side by side."""
    CHARTS_DIR.mkdir(exist_ok=True)
    path = CHARTS_DIR / "holiday_logins_vs_baseline.png"

    fig, ax = plt.subplots(figsize=(9, 5), dpi=150)
    x = range(len(summary))
    w = 0.36
    gap = 0.01  # small surface gap between the paired bars
    actual = ax.bar([i - w / 2 - gap for i in x], summary["ActualAttempts"], w,
                    color=BAR_COLOR, label="Actual attempts on the holiday", zorder=2)
    base = ax.bar([i + w / 2 + gap for i in x], summary["BaselineAttempts"], w,
                  color=MUTED_COLOR, label=f"Baseline: avg same weekday \u00b1{HOLIDAY_BASELINE_WEEKS} weeks",
                  zorder=2)
    for bars in (actual, base):
        for bar in bars:
            h = bar.get_height()
            ax.annotate(f"{h:,.0f}", (bar.get_x() + bar.get_width() / 2, h),
                        xytext=(0, 3), textcoords="offset points",
                        ha="center", va="bottom", fontsize=9, color=TEXT_PRIMARY)

    # Call out any holiday where most attempts came from outside the home country.
    for i, r in enumerate(summary.itertuples()):
        if r.NonHomeCountryAttempts > r.ActualAttempts / 2:
            ax.annotate(
                f"{r.NonHomeCountryAttempts:,} of these from outside the US\n"
                f"(without them: {r.ActualAttempts - r.NonHomeCountryAttempts:,})",
                (i - w / 2 - gap, r.ActualAttempts), xytext=(0, 18), textcoords="offset points",
                ha="center", va="bottom", fontsize=8.5, color=TEXT_SECONDARY,
            )

    ax.set_xticks(list(x))
    ax.set_xticklabels([f"{r.Holiday}\n{pd.Timestamp(r.Date):%a %b %-d}" for r in summary.itertuples()])
    ax.set_title("Holiday login attempts vs. a normal same-weekday", loc="left",
                 fontsize=13, color=TEXT_PRIMARY, pad=12)
    ax.set_ylabel("Login attempts", color=TEXT_SECONDARY)
    ax.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v:,.0f}"))
    ax.set_ylim(0, max(summary["ActualAttempts"].max(), summary["BaselineAttempts"].max()) * 1.3)
    ax.grid(axis="y", color=GRID_COLOR, linewidth=0.8, zorder=0)
    ax.tick_params(colors=TEXT_SECONDARY, length=0)
    for label in ax.get_xticklabels():
        label.set_color(TEXT_PRIMARY)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(TEXT_SECONDARY)
    ax.legend(loc="upper right", frameon=False, fontsize=9, labelcolor=TEXT_PRIMARY)

    fig.tight_layout()
    save_chart(fig, path)
    plt.close(fig)
    return path


def section_holidays(logins: pd.DataFrame) -> list[str]:
    """Holiday login volume vs a same-weekday baseline from surrounding weeks."""
    holiday_dates = {name: pd.Timestamp(d) for name, d in HOLIDAYS.items()}
    all_holidays = set(holiday_dates.values())

    daily = logins.groupby("Date").agg(
        Attempts=("LogEntry", "size"),
        Users=("UserName", "nunique"),
        Successes=("LoginSuccess", lambda s: (s == "Success").sum()),
        NonHome=("Country", lambda c: (c != HOME_COUNTRY).sum()),
    )
    normal = daily[~daily.index.isin(all_holidays)]
    weekend_avg = normal[normal.index.dayofweek >= 5]["Attempts"].mean()
    sunday_avg = normal[normal.index.dayofweek == 6]["Attempts"].mean()

    rows = []
    for name, d in holiday_dates.items():
        same_wd = normal[normal.index.dayofweek == d.dayofweek]
        window = same_wd[(same_wd.index - d).days.map(abs) <= 7 * HOLIDAY_BASELINE_WEEKS]
        act = daily.loc[d] if d in daily.index else None
        attempts = int(act["Attempts"]) if act is not None else 0
        successes = int(act["Successes"]) if act is not None else 0
        non_home = int(act["NonHome"]) if act is not None else 0
        baseline = window["Attempts"].mean()
        rows.append({
            "Holiday": name,
            "Date": f"{d:%Y-%m-%d}",
            "Weekday": f"{d:%A}",
            "ActualAttempts": attempts,
            "ActualSuccesses": successes,
            "ActualFailures": attempts - successes,
            "ActualDistinctUsers": int(act["Users"]) if act is not None else 0,
            "NonHomeCountryAttempts": non_home,
            "ActualExclNonHomeCountry": attempts - non_home,
            "BaselineAttempts": round(baseline, 1),
            "BaselineDistinctUsers": round(window["Users"].mean(), 1),
            "BaselineDays": len(window),
            "BaselineDates": " ".join(f"{x:%Y-%m-%d}" for x in window.index),
            "PctOfBaseline": round(attempts / baseline * 100, 1),
            "AllYearSameWeekdayAvg": round(same_wd["Attempts"].mean(), 1),
        })
    summary = pd.DataFrame(rows)
    summary.to_csv(HOLIDAY_CSV, index=False)
    chart_rel = chart_holidays(summary).relative_to(ROOT).as_posix()

    lines = [
        "## Holidays",
        "",
        "**Expectation:** the company is closed, so a holiday should look like a quiet weekend day — "
        "far below a normal weekday. **Baseline:** the average of the same weekday within "
        f"\u00b1{HOLIDAY_BASELINE_WEEKS} weeks of the holiday, excluding the holidays themselves "
        "(fewer days where the log's date range cuts the window short). "
        f"Saved to [`{HOLIDAY_CSV.name}`]({HOLIDAY_CSV.name}).",
        "",
        "| Holiday | Date | Actual attempts | Baseline | % of baseline | Distinct users (baseline) "
        "| Non-US attempts | Actual excl. non-US |",
        "|---|---|---|---|---|---|---|---|",
    ]
    lines += [
        f"| {r.Holiday} | {r.Date} ({r.Weekday[:3]}) | {r.ActualAttempts:,} | {r.BaselineAttempts:,.1f} "
        f"({r.BaselineDays} days) | {r.PctOfBaseline:.1f}% | {r.ActualDistinctUsers} "
        f"({r.BaselineDistinctUsers:.1f}) | {r.NonHomeCountryAttempts:,} | {r.ActualExclNonHomeCountry:,} |"
        for r in summary.itertuples()
    ]
    lines += [
        "",
        "| Comparison point (non-holiday days) | Avg attempts |",
        "|---|---|",
        f"| Weekend day | {weekend_avg:,.1f} |",
        f"| Sunday | {sunday_avg:,.1f} |",
        "",
    ]

    # Detail for any holiday dominated by attempts from outside the home country.
    for r in summary.itertuples():
        if r.NonHomeCountryAttempts <= r.ActualAttempts / 2:
            continue
        d = pd.Timestamp(r.Date)
        day = logins[logins["Date"] == d]
        foreign = day[day["Country"] != HOME_COUNTRY]
        by_user = foreign.groupby("UserName").agg(
            Attempts=("LogEntry", "size"),
            Failed=("LoginSuccess", lambda s: (s == "Failure").sum()),
            IPs=("IPAddress", "nunique"),
            First=("LoginTime", "min"), Last=("LoginTime", "max"),
        ).sort_values("Attempts", ascending=False)
        where = foreign.groupby(["Country", "State"]).size().sort_values(ascending=False)
        lines += [
            f"### {r.Holiday}: attempts from outside the US",
            "",
            f"{r.NonHomeCountryAttempts:,} of {r.ActualAttempts:,} attempts came from outside the US. "
            "Top locations: " + ", ".join(f"{s}, {c} ({n:,})" for (c, s), n in where.head(3).items()) + ".",
            "",
            "| UserName | Attempts | Failed | Distinct IPs | First | Last |",
            "|---|---|---|---|---|---|",
        ]
        lines += [f"| {u} | {x.Attempts:,} | {x.Failed:,} | {x.IPs} | {x.First} | {x.Last} |"
                  for u, x in by_user.head(5).iterrows()]
        for u in by_user.index[:1]:
            ok = day[(day["UserName"] == u) & (day["LoginSuccess"] == "Success")]
            lines += ["", f"Successful logins by {u} that day: {len(ok):,}"
                      + ("" if ok.empty else " — " + "; ".join(
                          f"{t} from {s}, {c}" for t, s, c in
                          ok[["LoginTime", "State", "Country"]].itertuples(index=False))) + "."]
        lines.append("")

    lines += [f"![Holiday login attempts vs. baseline]({chart_rel})", ""]
    return lines


def haversine_miles(lat1, lon1, lat2, lon2):
    """Great-circle distance in miles between two lat/long points (vectorised)."""
    lat1, lon1, lat2, lon2 = map(np.radians, (lat1, lon1, lat2, lon2))
    a = (np.sin((lat2 - lat1) / 2) ** 2
         + np.cos(lat1) * np.cos(lat2) * np.sin((lon2 - lon1) / 2) ** 2)
    return 2 * EARTH_RADIUS_MILES * np.arcsin(np.sqrt(a))


def chart_distance_vs_time(moves: pd.DataFrame, flagged: pd.DataFrame) -> Path:
    """Log-log scatter of elapsed hours vs miles; flagged pairs in red, speed lines dashed."""
    CHARTS_DIR.mkdir(exist_ok=True)
    path = CHARTS_DIR / "login_distance_vs_time.png"

    fig, ax = plt.subplots(figsize=(9, 6), dpi=150)
    normal = moves[~moves.index.isin(flagged.index)]
    ax.scatter(normal["ElapsedHours"], normal["DistanceMiles"], s=8, color=MUTED_COLOR,
               alpha=0.35, linewidths=0, zorder=2,
               label=f"Ordinary location change ({len(normal):,} pairs)")
    ax.scatter(flagged["ElapsedHours"], flagged["DistanceMiles"], s=36, color=FLAG_COLOR,
               edgecolors="white", linewidths=1, zorder=4,
               label=f"Flagged ({len(flagged):,} pairs)")

    x_min = max(moves["ElapsedHours"].min() * 0.8, 0.01)
    x_max = moves["ElapsedHours"].max() * 1.2
    y_min, y_max = 0.5, moves["DistanceMiles"].max() * 3
    xs = np.geomspace(x_min, x_max, 50)
    for mph, label in ((TRAVEL_MAX_DRIVE_MPH, "driving limit"), (AIRLINER_MPH, "airliner")):
        ax.plot(xs, xs * mph, linestyle="--", linewidth=1, color=TEXT_SECONDARY, zorder=3)
        # Label each line where it crosses the top of the plot (or the right edge).
        x_at = min(y_max / mph / 1.6, x_max / 1.5)
        ax.annotate(f"{mph:.0f} mph ({label})", (x_at, x_at * mph), xytext=(4, -2),
                    textcoords="offset points", fontsize=8.5, color=TEXT_SECONDARY,
                    rotation=0, ha="left", va="top")

    ax.set_xscale("log")
    ax.set_yscale("log")
    ax.set_xlim(x_min, x_max)
    ax.set_ylim(y_min, y_max)
    ax.xaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v:g}"))
    ax.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v:,.0f}" if v >= 1 else f"{v:g}"))
    ax.set_title("Distance vs. time between a user's consecutive U.S. logins", loc="left",
                 fontsize=13, color=TEXT_PRIMARY, pad=24)
    ax.text(0, 1.02, "Each dot is a pair of logins where the location changed. "
            "Above a dashed line = faster than that speed.",
            transform=ax.transAxes, fontsize=9, color=TEXT_SECONDARY, va="bottom")
    ax.set_xlabel("Hours since the user's previous login (log scale)", color=TEXT_SECONDARY)
    ax.set_ylabel("Distance from previous login, miles (log scale)", color=TEXT_SECONDARY)
    ax.grid(color=GRID_COLOR, linewidth=0.8, zorder=0)
    ax.tick_params(colors=TEXT_SECONDARY, length=0)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(TEXT_SECONDARY)
    legend = ax.legend(loc="upper right", bbox_to_anchor=(1.0, 0.8), frameon=True,
                       facecolor="white", edgecolor="none", framealpha=0.9,
                       fontsize=9, labelcolor=TEXT_PRIMARY, markerscale=1.5)
    for handle in legend.legend_handles:
        handle.set_alpha(1)

    fig.tight_layout()
    save_chart(fig, path)
    plt.close(fig)
    return path


def section_distance_flags(logins: pd.DataFrame) -> list[str]:
    """Flag consecutive U.S. logins whose distance/time implies impossible-by-car travel."""
    us = logins[logins["Country"] == HOME_COUNTRY].sort_values(
        ["UserName", "Timestamp", "LogEntry"], kind="stable")
    prev = us.groupby("UserName")[
        ["LogEntry", "Timestamp", "State", "Latitude", "Longitude", "IPAddress"]].shift()
    pairs = pd.DataFrame({
        "UserName": us["UserName"],
        "PrevLogEntry": prev["LogEntry"], "PrevTimestamp": prev["Timestamp"],
        "PrevState": prev["State"], "PrevLatitude": prev["Latitude"],
        "PrevLongitude": prev["Longitude"], "PrevIPAddress": prev["IPAddress"],
        "LogEntry": us["LogEntry"], "Timestamp": us["Timestamp"], "State": us["State"],
        "Latitude": us["Latitude"], "Longitude": us["Longitude"], "IPAddress": us["IPAddress"],
    }).dropna(subset=["PrevLogEntry"])  # each user's first login has no previous login
    pairs["PrevLogEntry"] = pairs["PrevLogEntry"].astype(int)

    pairs["DistanceMiles"] = haversine_miles(pairs["PrevLatitude"], pairs["PrevLongitude"],
                                             pairs["Latitude"], pairs["Longitude"])
    pairs["ElapsedHours"] = (pairs["Timestamp"] - pairs["PrevTimestamp"]).dt.total_seconds() / 3600
    # Speed is undefined (left null, not 0 or infinity) when no time elapsed.
    pairs["ImpliedMPH"] = (pairs["DistanceMiles"] / pairs["ElapsedHours"]).where(pairs["ElapsedHours"] > 0)
    pairs["SameDay"] = pairs["Timestamp"].dt.normalize() == pairs["PrevTimestamp"].dt.normalize()

    def is_placeholder(lat, lon):
        return (lat.round(3) == PLACEHOLDER_LATLON[0]) & (lon.round(3) == PLACEHOLDER_LATLON[1])

    placeholder = (is_placeholder(pairs["Latitude"], pairs["Longitude"])
                   | is_placeholder(pairs["PrevLatitude"], pairs["PrevLongitude"]))
    moved = pairs["DistanceMiles"] > 0
    real_moves = pairs[moved & ~placeholder]
    zero_elapsed_moves = (moved & (pairs["ElapsedHours"] <= 0)).sum()

    flag_mask = (
        ~placeholder
        & (pairs["DistanceMiles"] >= TRAVEL_MIN_MILES)
        & ((pairs["ImpliedMPH"] > TRAVEL_MAX_DRIVE_MPH) | (moved & (pairs["ElapsedHours"] <= 0)))
    )
    flagged = pairs[flag_mask].sort_values(["UserName", "LogEntry"], kind="stable")
    impossible = (~placeholder & (pairs["DistanceMiles"] >= TRAVEL_MIN_MILES)
                  & (pairs["ImpliedMPH"] > AIRLINER_MPH)).sum()

    out = flagged.copy()
    for c in ("PrevTimestamp", "Timestamp"):
        out[c] = out[c].dt.strftime("%Y-%m-%d %H:%M:%S")
    out["DistanceMiles"] = out["DistanceMiles"].round(1)
    out["ElapsedHours"] = out["ElapsedHours"].round(2)
    out["ImpliedMPH"] = out["ImpliedMPH"].round(1)
    out.to_csv(DISTANCE_CSV, index=False)

    chart_rel = chart_distance_vs_time(real_moves, flagged).relative_to(ROOT).as_posix()

    others = real_moves[(real_moves["DistanceMiles"] >= TRAVEL_MIN_MILES)
                        & ~real_moves.index.isin(flagged.index)]
    next_fastest = others["ImpliedMPH"].max()
    fastest_any = pairs.loc[~placeholder, "ImpliedMPH"].max()
    same_day_moves = (moved & pairs["SameDay"]).sum()

    lines = [
        "## Travel distance between consecutive U.S. logins",
        "",
        "**Method:** U.S. logins only, each username's logins in time order; every consecutive pair "
        "is compared. Distance uses the haversine (great-circle) formula, Earth radius "
        f"{EARTH_RADIUS_MILES:,} miles. Implied speed = distance \u00f7 hours between the logins.",
        "",
        "**Expectation:** logging in from two places far apart means the person travelled between "
        "them, so the time between the logins must be long enough for that trip. "
        f"**A pair is flagged when** the distance is at least {TRAVEL_MIN_MILES:.0f} miles (well above "
        "approximate-coordinate jitter) **and** the implied speed is over "
        f"{TRAVEL_MAX_DRIVE_MPH:.0f} mph (faster than anyone could drive, so they would have to fly). "
        f"Pairs involving the IP-geolocation placeholder point {PLACEHOLDER_LATLON} "
        "(\"somewhere in the U.S.\", labelled Kansas) are excluded — it is not a real location. "
        f"Flagged pairs saved to [`{DISTANCE_CSV.name}`]({DISTANCE_CSV.name}).",
        "",
        "| Fact | Value |",
        "|---|---|",
        f"| U.S. logins | {len(us):,} |",
        f"| Consecutive pairs compared | {len(pairs):,} |",
        f"| Pairs where the location changed | {moved.sum():,} |",
        f"| — of those, same-day | {same_day_moves:,} |",
        f"| Pairs excluded (placeholder location) | {placeholder.sum():,} |",
        f"| Location changes with zero elapsed time | {zero_elapsed_moves:,} |",
        f"| **Flagged pairs** | **{len(flagged):,}** |",
        f"| **— flagged on the same day** | **{flagged['SameDay'].sum():,}** |",
        f"| Usernames flagged | {flagged['UserName'].nunique():,} |",
        f"| Pairs over {AIRLINER_MPH:.0f} mph (physically impossible) | {impossible:,} |",
        f"| Fastest implied speed of any pair | {fastest_any:,.1f} mph |",
        f"| Fastest unflagged pair of {TRAVEL_MIN_MILES:.0f}+ miles | {next_fastest:,.1f} mph |",
        "",
    ]
    if len(flagged):
        summary = flagged.assign(Route=flagged["PrevState"] + " \u2192 " + flagged["State"]).groupby(
            "UserName").agg(Pairs=("LogEntry", "size"),
                            MinMiles=("DistanceMiles", "min"), MaxMiles=("DistanceMiles", "max"),
                            MinHours=("ElapsedHours", "min"), MaxHours=("ElapsedHours", "max"),
                            MinMPH=("ImpliedMPH", "min"), MaxMPH=("ImpliedMPH", "max"),
                            Routes=("Route", lambda r: ", ".join(
                                f"{k} ({v})" for k, v in r.value_counts().sort_index().items())))
        lines += [
            "| UserName | Flagged pairs | Miles | Hours between | Implied mph | Routes |",
            "|---|---|---|---|---|---|",
        ]
        lines += [
            f"| {u} | {r.Pairs} | {r.MinMiles:,.0f}–{r.MaxMiles:,.0f} | {r.MinHours:.1f}–{r.MaxHours:.1f} "
            f"| {r.MinMPH:.0f}–{r.MaxMPH:.0f} | {r.Routes} |"
            for u, r in summary.iterrows()
        ]
        lines.append("")
    lines += [f"![Distance vs. time between consecutive U.S. logins]({chart_rel})", ""]
    return lines


def chart_failure_streaks(runs: pd.DataFrame) -> Path:
    """Bars: number of failure streaks by length (log scale); lengths past the lockout point in red."""
    CHARTS_DIR.mkdir(exist_ok=True)
    path = CHARTS_DIR / "failure_streaks.png"

    bucket = runs["Length"].clip(upper=STREAK_CHART_CAP)
    stats = runs.groupby(bucket).agg(Streaks=("Length", "size"),
                                     ThenSuccess=("ThenSuccess", "sum"))
    stats = stats.reindex(range(1, STREAK_CHART_CAP + 1), fill_value=0)  # empty length = 0 streaks
    labels = [str(k) if k < STREAK_CHART_CAP else f"{k}+" for k in stats.index]
    past = stats.index >= LOCKOUT_REFERENCE
    colors = [FLAG_COLOR if p else MUTED_COLOR for p in past]

    fig, ax = plt.subplots(figsize=(9, 5.5), dpi=150)
    bars = ax.bar(labels, stats["Streaks"].where(stats["Streaks"] > 0), color=colors,
                  width=0.7, zorder=2)
    for bar, (k, r), p in zip(bars, stats.iterrows(), past):
        if r.Streaks == 0:
            continue
        text = f"{r.Streaks:,}"
        if p:
            text += f"\n{r.ThenSuccess:,} got in"
        ax.annotate(text, (bar.get_x() + bar.get_width() / 2, r.Streaks), xytext=(0, 3),
                    textcoords="offset points", ha="center", va="bottom", fontsize=8.5,
                    color=TEXT_PRIMARY, fontweight="bold" if p else "normal")

    ax.axvline(LOCKOUT_REFERENCE - 1.5, color=TEXT_SECONDARY, linestyle="--", linewidth=1, zorder=3)
    ax.annotate(f"A {LOCKOUT_REFERENCE}-failure lockout\nwould stop streaks here",
                (LOCKOUT_REFERENCE - 1.5, 1.0), xycoords=("data", "axes fraction"),
                xytext=(6, -4), textcoords="offset points", ha="left", va="top",
                fontsize=8.5, color=TEXT_SECONDARY)

    ax.set_yscale("log")
    ax.set_ylim(0.7, stats["Streaks"].max() * 8)
    ax.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v:,.0f}"))
    ax.set_title("Unbroken runs of failed logins on one account, by length", loc="left",
                 fontsize=13, color=TEXT_PRIMARY, pad=24)
    ax.text(0, 1.02, f"Red = {LOCKOUT_REFERENCE}+ failures in a row; labels: streaks, and how many "
            "were followed directly by a successful login",
            transform=ax.transAxes, fontsize=9, color=TEXT_SECONDARY, va="bottom")
    ax.set_xlabel("Failed attempts in a row (same username)", color=TEXT_SECONDARY)
    ax.set_ylabel("Number of streaks (log scale)", color=TEXT_SECONDARY)
    ax.grid(axis="y", color=GRID_COLOR, linewidth=0.8, zorder=0)
    ax.tick_params(colors=TEXT_SECONDARY, length=0)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(TEXT_SECONDARY)

    fig.tight_layout()
    save_chart(fig, path)
    plt.close(fig)
    return path


def section_failure_streaks(logins: pd.DataFrame) -> list[str]:
    """Part 7: runs of consecutive failed logins per account, and whether a success followed."""
    x = logins.sort_values(["UserName", "Timestamp", "LogEntry"], kind="stable").copy()
    x["Failed"] = x["LoginSuccess"] == "Failure"
    by_user = x.groupby("UserName")
    # A new run starts whenever the outcome changes (or the username changes).
    x["RunId"] = ((x["Failed"] != by_user["Failed"].shift())
                  | (x["UserName"] != x["UserName"].shift())).cumsum()
    x["NextFailed"] = by_user["Failed"].shift(-1)       # null when this is the user's last attempt
    x["NextTimestamp"] = by_user["Timestamp"].shift(-1)
    x["NextLogEntry"] = by_user["LogEntry"].shift(-1)
    x["NextState"] = by_user["State"].shift(-1)

    runs = x[x["Failed"]].groupby("RunId").agg(
        UserName=("UserName", "first"), Length=("Failed", "size"),
        FirstFailure=("Timestamp", "min"), LastFailure=("Timestamp", "max"),
        FirstLogEntry=("LogEntry", "min"), LastLogEntry=("LogEntry", "max"),
        DistinctIPs=("IPAddress", "nunique"),
    )
    # What came right after each run: read from the run's final row. (groupby "last" would skip
    # nulls and pick up an earlier row's value when the run ends the user's log.)
    final_rows = x[x["Failed"]].groupby("RunId").tail(1).set_index("RunId")
    runs = runs.join(final_rows[["NextFailed", "NextTimestamp", "NextLogEntry", "NextState"]])
    # A run followed by no attempt at all (end of the log) has no outcome: left null, not "failed".
    runs["ThenSuccess"] = runs["NextFailed"].eq(False)
    runs["NoLaterAttempt"] = runs["NextFailed"].isna()
    runs["MinutesFirstFailureToSuccess"] = (
        (runs["NextTimestamp"] - runs["FirstFailure"]).dt.total_seconds() / 60
    ).where(runs["ThenSuccess"])

    long_runs = runs[runs["Length"] >= LOCKOUT_REFERENCE]
    got_in = long_runs[long_runs["ThenSuccess"]]
    quick = (got_in["MinutesFirstFailureToSuccess"] <= LOCKOUT_WINDOW_MIN).sum()

    out = long_runs.sort_values(["Length", "FirstLogEntry"], ascending=[False, True], kind="stable")
    out = pd.DataFrame({
        "UserName": out["UserName"],
        "FailuresInARow": out["Length"],
        "FirstFailureLogEntry": out["FirstLogEntry"],
        "FirstFailure": out["FirstFailure"].dt.strftime("%Y-%m-%d %H:%M:%S"),
        "LastFailureLogEntry": out["LastLogEntry"],
        "LastFailure": out["LastFailure"].dt.strftime("%Y-%m-%d %H:%M:%S"),
        "DistinctIPs": out["DistinctIPs"],
        "NextAttemptSucceeded": out["NextFailed"].map({False: "Yes", True: "No"}).fillna("No later attempt"),
        "SuccessLogEntry": out["NextLogEntry"].where(out["ThenSuccess"]).astype("Int64"),
        "SuccessTime": out["NextTimestamp"].where(out["ThenSuccess"]).dt.strftime("%Y-%m-%d %H:%M:%S"),
        "SuccessState": out["NextState"].where(out["ThenSuccess"]),
        "MinutesFirstFailureToSuccess": out["MinutesFirstFailureToSuccess"].round(1),
    })
    out.to_csv(STREAKS_CSV, index=False)
    chart_rel = chart_failure_streaks(runs).relative_to(ROOT).as_posix()

    no_success = long_runs[~long_runs["ThenSuccess"]]
    ever_succeeded = set(x.loc[~x["Failed"], "UserName"])
    by_len = runs.groupby(runs["Length"].clip(upper=STREAK_CHART_CAP)).agg(
        Streaks=("Length", "size"), ThenSuccess=("ThenSuccess", "sum"))

    lines = [
        "## Part 7 — Failed-login streaks (no sign of account lockout)",
        "",
        "**What was checked:** for every username, attempts in time order, split into unbroken runs "
        "of failures; for each run, whether the very next attempt on that account succeeded. "
        f"**Expectation:** with an account-lockout control (commonly {LOCKOUT_REFERENCE} failures in a row), "
        f"a run of {LOCKOUT_REFERENCE}+ failures should not be followed directly by a successful login "
        "unless the account was reset. "
        f"Runs of {LOCKOUT_REFERENCE}+ failures saved to [`{STREAKS_CSV.name}`]({STREAKS_CSV.name}).",
        "",
        "| Fact | Value |",
        "|---|---|",
        f"| Failure runs (any length) | {len(runs):,} |",
        f"| Runs of {LOCKOUT_REFERENCE}+ failures in a row | {len(long_runs):,} |",
        f"| **— next attempt succeeded** | **{len(got_in):,}** |",
        f"| **— success within {LOCKOUT_WINDOW_MIN} minutes of the first failure** | **{quick:,}** |",
        f"| — no success after the run | {len(no_success):,} |",
        f"| Median minutes from first failure to success | {got_in['MinutesFirstFailureToSuccess'].median():,.1f} |",
        f"| Longest run followed by a success | {got_in['Length'].max():,} |",
        "",
        "| Failures in a row | Runs | Next attempt succeeded |",
        "|---|---|---|",
    ]
    lines += [
        f"| {k if k < STREAK_CHART_CAP else f'{k}+'} | {r.Streaks:,} | {r.ThenSuccess:,} "
        f"({r.ThenSuccess / r.Streaks:.1%}) |"
        for k, r in by_len.iterrows()
    ]
    lines += [
        "",
        f"Runs of {LOCKOUT_REFERENCE}+ with no success after them: "
        + "; ".join(f"{r.UserName} ({r.Length:,} failures, "
                    + ("run continues to the end of the log" if r.NoLaterAttempt else "next attempt also failed")
                    + ("; never logged in successfully at all" if r.UserName not in ever_succeeded else "") + ")"
                    for r in no_success.itertuples()) + ".",
        "",
        "### Longest runs",
        "",
        "| UserName | Failures in a row | First failure | Last failure | Distinct IPs | Next attempt succeeded "
        "| Minutes to success |",
        "|---|---|---|---|---|---|---|",
    ]
    lines += [
        f"| {r.UserName} | {r.FailuresInARow:,} | {r.FirstFailure} | {r.LastFailure} | {r.DistinctIPs} "
        f"| {r.NextAttemptSucceeded} | "
        + ("—" if pd.isna(r.MinutesFirstFailureToSuccess) else f"{r.MinutesFirstFailureToSuccess:,.1f}") + " |"
        for r in out.head(10).itertuples()
    ]
    lines += ["", f"![Failed-login streaks by length]({chart_rel})", ""]
    return lines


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
    lines += section_username_failure_rates(logins)
    lines += section_post_termination_logins(logins, employees)
    lines += section_inactive_accounts(logins, employees)
    lines += section_non_employee_logins(logins, employees)
    lines += section_missing_log_entries(logins)
    lines += section_holidays(logins)
    lines += section_distance_flags(logins)
    lines += section_failure_streaks(logins)

    FACTS.write_text("\n".join(lines))
    print(f"Wrote {FACTS.name}")


if __name__ == "__main__":
    main()
