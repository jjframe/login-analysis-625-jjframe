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
FAILURE_RATES_CSV = ROOT / "username_failure_rates.csv"
POST_TERMINATION_CSV = ROOT / "post_termination_logins.csv"
INACTIVE_CSV = ROOT / "inactive_accounts.csv"
MISSING_LOG_CSV = ROOT / "missing_log_entries.csv"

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
    fig.savefig(path, facecolor="white")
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

    FACTS.write_text("\n".join(lines))
    print(f"Wrote {FACTS.name}")


if __name__ == "__main__":
    main()
