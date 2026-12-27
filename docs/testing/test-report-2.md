# Test report, round 2

27 December 2026. Plan: [test-plan.md](test-plan.md), version 3. Five new testers without knowledge of the project or of [round 1](test-report-1.md), on separate copies of the app.

## Result: no-go as tested

69 checks: 63 passed, 5 failed, 1 only recorded what happens (A3k). The testers found 4 blockers and 8 major problems, most of them off the script.
All 23 blockers and majors of round 1 stayed fixed, except number 9: the check of the ledger still had gaps.

All 12 have since been fixed. **Nobody but the author has tested those fixes**, so this report does not turn into a go. That takes a third round.

| Area | Checks | Failed |
|---|---|---|
| A1, A2 Reporting story | 17 | none |
| A3, A4 Deadlines, limits, learning | 18 | A3d |
| B Access and separation | 11 | none |
| C Failures and proof | 15 | C14 |
| D Web page | 8 | D7; D2 and D6 in small points |
| E Automatic tests | 187 backend, 24 web | none |

## Blockers, all fixed since

| # | Problem | Now |
|---|---|---|
| 1 | **A filing could be recorded under the wrong authority.** The same text approved again for a new CSIRT counted as the copy sent to the old one | The filing time decides which approval was used. A different authority is listed as a difference |
| 2 | **The ledger check missed changed records:** approver of a filed report, deadlines, case, matches, proof files | It compares all of these with the ledger. What it leaves out is in the [threat model](../threat-model.md#what-the-ledger-check-covers) |
| 3 | **The check inside an evidence pack could be fooled** by editing its list of files | The pack is compared with its own ledger entries. A pack rewritten as a whole shows only against `manifest_sha256` in the Desk |
| 4 | **A product nobody had decided on was left out silently.** “Affected product” was green, and the approver saw nothing | The report and the approver name the undecided product, and the step is red |

## Major, all fixed since

| # | Problem | Now |
|---|---|---|
| 5 | A case could close with undecided differences | Refused until they are decided |
| 6 | A copy filed after its approval was cancelled was noted as if it had been in order | Recorded as filed after the cancellation. Team and manager are told |
| 7 | The notification could be recorded as filed before the early warning | Refused |
| 8 | About 60 signed-out requests a minute from one address blocked sign-in for everyone | Sign-in is counted per address and account, other signed-out pages separately |
| 9 | An approver could reword a report and approve it without the analyst knowing | The analyst is told. Whether it should be allowed is a question below |
| 10 | The page of a late report did not show when it was due (A3d) | “Deadlines” on the overview shows due, filed and late |
| 11 | Text typed in a dialog was lost on Escape, Back or reload (D7) | It is kept until sent or until sign-out. Passwords and files are never kept |
| 12 | Cases without a deadline stood above urgent ones | The nearest deadline comes first |

After A3k, an undecided match also reminds the analyst and the backup analyst after 4 hours. The time is an assumption.

About 20 minor problems were fixed too, such as unclear messages, a missing proof file that gave a server error, and layouts at phone width.

## How the fixes were checked

- 226 backend tests and 26 web tests pass. 39 of them are new, in `backend/tests/test_round2.py`.
- The testers' own scripts for problems 1, 5, 6 and 7 were run again on a fresh copy. The first run showed problem 1 again when the new approval came within the same minute. That is fixed and has a test.
- 10 kinds of records were changed by SQL behind the ledger's back, among them approver, deadline, CSIRT and receipt. All 10 were found.
- An evidence pack was checked with the Python that comes with macOS (3.9).
- Problems 4, 10 and 11 were looked at in Chromium, the layouts at 1440 and 375 pixels.

## Still open

Before real use:

- 5 packages with LGPL or MPL licences need a signature (`scripts/check-licences.py`). `scripts/check.sh` fails until then, on purpose.
- A lawyer must confirm the deadlines and the content of the reports.
- Never run: a real AI model, live GitHub tickets, Safari and Firefox. The containers were first built, started and scanned after this round, on GitHub. Nobody has worked through a case in them yet.

Minor, left as they are:

- The page takes a filing time in whole minutes. If the same text is approved for two authorities within one minute, it takes the later one.
- “Not in scope” has no effect on the steps or deadlines of a case.
- The time of a fix can be corrected but not withdrawn.
- Quantities appear as “1850” in one place and “1,850” in another.

## For the owner

1. May an approver reword a report and then approve it alone? The requirements allow it.
2. Should approvers be able to change facts? The requirements allow it with a reason. The app does not.
3. After how many hours should an undecided match reach the backup analyst? 4 are assumed.
4. What should “not in scope” do: stop the deadlines, or lead to closing the case?
5. A filing that comes to light after the case is closed cannot be recorded. Should it be?
6. May someone who worked on a case confirm its closing or a new awareness time?
