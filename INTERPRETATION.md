# Findings and Interpretation

**Acc 625/jjframe:** 

This file is entirely yours — `bot.py` never reads or writes it. `FACTS.md`, the CSVs, and the charts are the computed half of this lab; this file is the judgment half. Replace every bracketed placeholder below with your actual answer. A few sentences per item is normally enough.

## Part 2 — Logins by day of week

Yes, the numbers make sense as there may be less employee's logins on the weekend as they may not be working. The chart makes it easier to see as its more visually appearing than just seeing the numbers.

## Part 3 — The failure-rate list

I noticed that Admin had a 100% failure rate. This is suspicious because it wasn't in the employee data csv so it could come from people trying to get into the account by guessing a random username.

**Post-termination logins:** There were 4,595 logins by 5 former employees: 3,413 succeeded and 1,182 failed.

**Inactive accounts (30+ days, not terminated):** 2 Accounts were flagged that were inactive, AFilon70 and EJeanneau51

**Non-employee logins:** There were 1277 attempts for non-employee logins all from the Admin username 

## Part 4 — Who deleted the records

Your candidate and one-sentence reasoning:

My answer of who deleted the records is David Sketch because they have no activity on the 13 gap days and no other users were heavily absent on the gap days. He also never logs in before 11 am and on gap days the gap starts at 11:50.

The agent's take:
- Agent's answer: Justification: David Sketch is the only user with no logins on any of the 13 gap days, no other user is heavily absent on those days, and the gaps all begin at 11:50, which falls within his normal working hours since he never logs in before 11:00. This is circumstantial, though, since deleted records would make anyone active in the gap window look absent, so I treat it as grounds for further testing and not as proof.

Additional test: Check whether his account has permission to delete log records, using the log system's access-control list and the admin audit trail of delete or truncate commands around 11:50 on each gap day. If a different account executed the deletes, or he lacks the rights, the pattern is coincidence. If his credentials appear, the case is much stronger.

- Do you agree? Yes I agree with this as it isn't 100% proof that David sketch did it but gives us more reasons to want to test it and find out.

## Part 5 — Holidays

Your baseline/expectation and what the bot found:

I was expecting for all of the holidays to have far less attempts than normal. The bot found that on 3 of the holidays they reached about 2% of normal attempts on that day but on Independence Day they actually exceeded the normal baseline at 104%.

The agent's take:
- Agent's answer: Independence Day (2022-07-04) is the one that doesn't match. The other three holidays ran at about 2% of baseline (164 to 180 attempts against roughly 8,000 to 8,450). July 4 had 8,533 attempts, or 103.8% of baseline, as if it were a normal workday.

The composition is also abnormal. Of those 8,533 attempts, 8,458 failed and only 75 succeeded. And 8,444 came from outside the home country. Excluding those, July 4 had only 89 attempts, which is in line with the other holidays. So the normal-looking total is almost entirely foreign failed logins layered on top of a quiet holiday. That pattern is typical of a brute-force or password-spraying attempt, not of staff working.

What I'd investigate:

Did any foreign attempt succeed? Failures are 8,458 against 8,444 non-home attempts, which suggests none did. I'd confirm that by filtering LoginSuccess = Success and Country != home. If there are any, treat it as a potential breach.
Source profile. Look at the distinct IPs, countries, and ranges, and whether a few IPs account for most attempts. Also look at the timing: a steady rate points to automation, and bursts point to a campaign.
Targeting. The 73 distinct usernames on that day raise two questions. Which usernames were hit, and were they valid employees, former employees (EndDate before 7/4), or non-employee names? Spraying a few passwords across many accounts looks different from hammering a few accounts.
Follow-through. Check whether the same IPs or usernames appear on 7/5 and later, and whether any targeted account had a successful login or a location change afterward.
Log integrity. Check the LogEntry sequence for July 4 for gaps, since a failed-login flood could also be used to mask or bury other activity.
Controls. Check whether lockout, rate-limiting, or geo-blocking should have triggered. If 8,000+ failures went through unchecked, that is a control finding in itself.

Separately, the baseline you chose for Independence Day includes 7/11 through 8/1 (after the holiday) and 6/6 through 6/27 (before it), which is reasonable. But I'd confirm that no other attack days are inflating those baseline dates, since an inflated baseline would understate how unusual the other holidays look.


- Do you agree? Yes, I agree that Independence Say is the one that sticks outs and that following up with this investigation could reveal something.

## Part 6 — Travel distance

Your threshold and what the bot flagged:

I ended up using the haversine formula which measures the standard great-circle distance between two points on a sphere. The bot flagged 46 pairs and all of them come from MPiddlesden66 as the account switches location a lot over too great of distances to be real.

The agent's take:
- Agent's answer: [paste it]
- Do you agree? [yes/no, and why or why not]

## Part 7 — What we found on our own

[What did you look for? What (if anything) did you find? Do you think it's worth escalating? What's one additional check that would help you decide?]
