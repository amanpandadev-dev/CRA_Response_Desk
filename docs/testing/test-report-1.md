# Test report, round 1

27 December 2026. Plan: [test-plan.md](test-plan.md), version 2. Five testers without knowledge of the project, on separate copies of the app. The author then repeated the findings on fresh copies.

## Result: no-go

68 checks: 51 passed, 16 failed, 1 only recorded what happens (A3k). 9 blockers and 14 major problems are open.
The way from a signal to a closed case works, for a vulnerability through the API and in the browser up to the first filing.

| Area | Checks | Failed |
|---|---|---|
| A1, A2 Reporting story | 16 | A1h, A1m |
| A3 Deadlines | 11 | A3d, A3h, A3j |
| A4 Limits and learning | 7 | none (problem 8 was found off the script) |
| B Access and separation | 11 | B1, B4 |
| C Failures and proof | 15 | C1, C2, C10, C13 |
| D Web page | 8 | D2, D3, D4, D7, D8 |
| E Automatic tests | 149 backend, 22 web | none |

**What held:** deadline arithmetic including the end of summer time; separation of companies (41 calls each by three people of another company, no data and no hint); 696 of 700 role checks; no double filing or ticket under simultaneous requests; forged requests, lockout, ended sessions; hostile text; the story with AI unreachable and switched off; changes to the ledger itself.

## Blockers

“Repeated” means the author saw it again on a fresh copy.

| # | Problem | How to see it | Repeated |
|---|---|---|---|
| 1 | **Someone who wrote the text can approve it.** Only the person who created or submitted the report is refused | Jonas writes the summary, Lena submits, Tom makes Jonas an approver, Jonas approves: accepted | yes |
| 2 | **A final report without a measure or user advice can be filed.** The empty fields are filled with “The measure has been available since …” and “This applies to RX-100 firmware 4.2.” | Record only the fix date, then prepare, approve, file | yes |
| 3 | **A late report is shown as on time.** The due time of a filed report is never recalculated | File at 23 h, then move awareness to 28 h ago and confirm: still “met”. The same after correcting a fix date | yes, awareness |
| 4 | **Changing the CSIRT after approval or filing alerts nobody.** The approval stays, no difference is listed, and the packet of the filed report names the new authority | Approve with DE, change to FR, file | yes |
| 5 | **A case closes while a promised update is still a draft** | File, add a version, choose “update now”, file the other two, close | yes |
| 6 | **Overdue cases announce time that is not there:** “due in 1 h 00 min” one hour after the deadline, beside the correct “overdue” | Awareness 25 h ago, wait a minute | yes |
| 7 | **Typed text is lost silently.** Send and Approve ignore an open edit. Two tabs overwrite each other. Leaving or reloading drops the edit | Edit the title, do not save, press “Send for approval”: the old title goes out, the new one stays on screen | first part |
| 8 | **A learned correction hides vulnerable versions.** Rejecting one fixed version teaches “this name is never a match” | Reject 2.24.1 of a part as fixed, accept the correction, add a product with 2.14.1: not suggested, nobody told | yes |
| 9 | **Filed reports can be changed in the database without “verify” noticing.** Needs database superuser rights. The ledger is protected, the filing and report tables are not compared with it | Change a receipt number by SQL: verify says fine, and the evidence pack shows the false number beside “The ledger verifies” | yes |

## Major

| # | Problem | Repeated |
|---|---|---|
| 10 | Two people working at the same moment get a server error, and one person's text is not saved (database deadlock). 12 of 12 when editing while a fact changes, 1 of 6 when filing | yes |
| 11 | After a “wrong fact” rejection the unchanged report can be sent back, and the approver is not told | yes |
| 12 | The marked step skips the CSIRT. It is noticed only after approval, when filing is blocked | yes |
| 13 | The sign-in page resets itself about every 30 seconds: form emptied, scrolled to the top | yes |
| 14 | A NUL character in any text, or an unknown document id on a fact, gives a server error | yes |
| 15 | Background work cut off by a crash waits 10 minutes, and nothing says so | in the code |
| 16 | An auditor cannot recompute the ledger from the evidence pack: two hashed fields and the instructions are missing | fields |
| 17 | An earlier awareness time is refused while a later one waits for approval | yes |
| 18 | When every match is rejected, the case says “Not found yet” instead of “no product left” | no |
| 19 | If a fact changes between the filing on the ENISA platform and its record in the Desk, the filing can only be recorded with a false time | no |
| 20 | Several support grants at the same moment block the server for 10 seconds and fail. Seen with 4 at once and a pool of 4 connections; the normal pool is 10 | yes |
| 21 | A change made in the first instant of a case discards the AI comparison, and the page says “No match” | no |
| 22 | An approver may edit wording but may not keep a marked sentence | in the code |
| 23 | The evidence pack's column “Due (UTC)” shows local time with its offset | yes |

## Minor

- Filing something unapproved says “Reload the packet and compare”, not that it is not approved.
- A filing time without a zone is refused with the wrong reason. A fix date in 1999 is accepted.
- “Next report” can be chosen for a difference after the final report. One receipt number is accepted for two reports.
- Cancelled approvals send no notice; done work leaves old notices unread.
- After confirming one match, the next moves under the pointer. The awareness time is prefilled with now.
- The action bar covers the open edit box; focus is lost after approving.
- At phone width the “Proof” tab is hidden without a hint and “Show parts” is cut. At about 300 pixels the “Sign in” button is cut.
- Signals tells people to open a case who may not. All case pages share one browser title.
- One line in “How it works” is dark grey on black in the light theme. The demo password is hard to find.
- Signed out, the console shows an error every 30 seconds.
- Repeating a filing with other details answers as if accepted, though nothing changes. A PDF that contains HTML is accepted as proof.
- Failed AI runs use up the three investigations. The request limit counts per company. Password guesses inside a session are not limited, and the signed-out limit can be avoided with a changing `X-Forwarded-For`.

## Not run

Live GitHub. A real AI model. Docker. Safari and Firefox. Rewriting the whole ledger chain with correct hashes from the outside (C14c; the project's own tests cover cutting the end and a forged checkpoint). Final report and closing in the browser.

## For the owner

- An approver can reword a waiting report and then approve and file it alone. The requirements allow it (“an approver edits and approves”). Is that wanted?
- The app never lets an approver change facts. The requirements allow it with a logged reason.
- With a match left undecided, nobody was told within 8 minutes. The requirements name the backup analyst but no time.

## Next

Fix the blockers and majors with a test for each, then round 2 with new testers who have not seen this report.
