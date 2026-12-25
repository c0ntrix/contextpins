## What happens to a late note during compaction?

We held a local Responses request after Codex identified it as a compaction request. A second client selected that exact turn and used ContextPins’s normal delivery path. We measured copies of the full note in subsequent user inputs and matched its client ID and text in Codex history. The owner then restarted the app server, reopened that synthetic thread, explicitly continued it and opened an unrelated thread in the same folder.

The CLI builds were Codex 0.178.0 and 0.180.0 on macOS. The test used a fresh project, HOME and CODEX_HOME per trial. All replies, token totals and quota errors came from a loopback fixture. For automatic compaction the fixture reported 150,000 tokens against a 100,000 token threshold. Mid-turn trials used Codex’s offline model-listing tool to require a continuation. Post-turn trials set the compaction threshold to 50%. The remaining trials disabled post-turn compaction. No agent ran project code. These observations measure transport and history only. Account-backed remote compaction, model behavior and implementation quality remain untested.

| Scenario | Steer result | Target turn | Copies in ordinary requests after the held request | Saved on restart | Explicit continuation |
|---|---|---|---|---:|---:|
| No note | None | Completed | 0 | 0 | 0 |
| Mid-turn, default steering | Accepted | Completed | 1 | 1 | 1 |
| Mid-turn, instant interruption disabled | Accepted | Completed | 0 then 1 | 1 | 1 |
| Before the first sample of a new turn | Accepted | Completed | 0 then 1 | 1 | 1 |
| After a final answer, while still active | Accepted | Completed | 1 | 1 | 1 |
| Interrupt during mid-turn compaction | Accepted | Interrupted | None | 0 | 0 |
| Interrupt after the next request arrived | Accepted | Interrupted | 1 | 1 | 1 |
| Mid-turn HTTP 429 | Accepted | Failed | None | 1 | 1 |
| Mid-turn streamed quota error | Accepted | Failed | None | 1 | 1 |
| Post-turn HTTP 429, next request succeeds | Accepted | Completed | 1 | 1 | 1 |
| Post-turn HTTP 429, second 429 | Accepted | Failed | None | 1 | 1 |
| Manual compact | Rejected | Completed | None | 0 | 0 |

All five repetitions per row on [0.178.0](../lab/results/compaction-178.json) matched the pilot-derived checks. Three more per row on [0.180.0](../lab/results/compaction-180.json) matched too. In the requests column, “None” means no ordinary request occurred in that interval. Both post-turn 429 cases generated a second compaction request within the selected turn. The fixture returned HTTP 429 with `usage_limit_reached` or an SSE `response.failed` with `insufficient_quota`. The app server classified all three terminal failure scenarios as `usageLimitExceeded`. A standalone manual compaction was discoverable but rejected the steer with `-32600`.

When the owner interrupted a pending compaction, the accepted note never appeared in the observed Codex history. On terminal quota failure, the saved note instead reached the next explicit turn through history. ContextPins retained the local record with an open check. Reopening the stored record and calling its delivery guard again generated no second steer. No extra model request appeared during the 150 ms observation window after resume. Every request in the original thread included one copy of the original task. No fresh thread included the original task or note. Each explicit continuation was a separate owner action. Repeated context on later requests does not imply a second submission.

Run `python3 -B -m lab.compaction --repeat 5 --summary` from the checkout. The JSON arrays pair each request phase with its note count. For pre-turn and manual trials only, the first request sets up prior history in a separate turn.
