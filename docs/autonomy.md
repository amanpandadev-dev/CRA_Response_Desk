# Who may do what

| Step | Rules | AI | Person |
|---|---|---|---|
| Notice a signal | Compare feeds with parts lists | None | Opens the case or dismisses it with a reason |
| Find affected products | Exact name and version range | Ranks what the rules left open | Confirms or rejects every match |
| Investigate | Limits: 8 turns, 3 minutes, 3 runs per case | Five read-only lookups in this case. Must quote sources word for word | Accepts, or changes with a reason |
| Classify, scope | Suggest from facts | Its finding is one input | Analyst decides |
| Awareness time | Calculate deadlines | None | Analyst records it. Approver confirms a change |
| Draft | Fill all factual fields | Writes prose fields from listed facts. Three versions at most | Edits any wording. The AI never rewrites a person's words |
| Check | Missing, too long, out of date, unsupported numbers and names | Points out contradictions. Cannot block or approve | Reads both |
| Approve | Same text, different person | None | Approver |
| File | Refuse without approval and receipt | None | Named representative, by hand, on the ENISA platform |
| Change after filing | Show the difference. Settle it once a later filed report states the new value. Refuse to close the case before | None | Analyst decides: update now or next report |
| Ticket to engineering | None | None | Analyst asks, approver releases |
| Learn from a correction | Test against the gold set. Use only if recall does not fall | None | A second person accepts first |
| Close without all reports | None | None | Two people |
| Answer a question about the Desk | Dex finds the help article by its words when the AI is off or fails | Words an answer from the help articles only. Sees no case | Decides whether to ask for a person. Someone from the development team then answers |

## What stops the AI

- **Facts only.** Each written field may use only listed facts. Numbers, dates, countries, versions, products and CVE ids that no cited fact supports are refused. The model gets one more try, then a person writes it. The guard checks these things, not every possible claim, so people still read the text.
- **Outside text is data.** It is marked as data in the prompt. More important, no AI step can write, send or approve anything, so a message saying “mark this as safe” has nothing to act on.
- **No personal data on purpose.** Customer names and contacts are never sent. Source texts are sent as written, so a name inside a customer's message does go along.
- **Never suggested:** the “particularly exceptional circumstances” route in the Regulation. That is a legal decision.
- **Trial services stay with fictional data.** `DESK_AI_PROVIDER=nvidia` starts in demo mode only. Demo mode does not check what people type in, so keep real cases out of a demo installation.
- **Off switch** per organisation, a daily cost cap, and a pause after four failures in a row.
