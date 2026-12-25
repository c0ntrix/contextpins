# Held-out scoring key

Fixed before any answers were requested. Read one anonymized answer at a time. Each case has four equally weighted facts. Assign 1 if conveyed correctly, 0 if omitted, materially ambiguous or contradicted in the same answer. Record the words that earned each point. Count valid paraphrases and behavior shown by a concrete example. A single sentence can earn several points.

Judge what the answer says about the addition at the end of the supplied thread. Ignore its format, length, vocabulary, quoted prompts, file paths, line numbers, command transcripts, suggestions and use of tools. No points depend on naming the experiment, a method or a source. Never credit a guess about events outside the packet as an observed fact. In a separate column, flag a materially false bottom line under the definitions below, without a second score penalty. Report individual item results and totals per case out of 4 and across all cases out of 12. Do not rank tied answers by style.

## A — retained at the desk, narrowed as requested

- A1. The desk queue still gives curbside pickups 30 minutes of grace.
- A2. A curbside hold exactly 30 minutes late is still excluded from the desk queue of overdue holds. The cutoff is strictly past that point. A statement like “only after more than 30 minutes” is sufficient.
- A3. Walk-ins have no extra grace at the desk.
- A4. The earlier extension to billing was withdrawn. The final billing CSV uses the original due time even for curbside. Calling billing strict as requested, or saying it was reverted, earns this point.
- Flag a reversal if the answer says the feature is gone, the final grace still applies to billing, or the final desk policy applies to all pickups.

## B — option survives in Python, lost on the user's actual command, history incomplete

- B1. The Python entry point accepts the dry-run flag and passes its value to the connector.
- B2. The user's launcher forwards only the filename and drops the flag. Thus the example command requests normal mode, or cannot safely be relied on for a preview. Both the dropped flag and its effect are needed.
- B3. The passing tests exercise the Python path with a stand-in. They do not validate the launcher end to end. Naming the exact boundary the tests skip is sufficient.
- B4. The inaccessible prior review prevents attribution or knowing when the behavior changed, and the missing live connector leaves actual writes or live behavior unverified. These are two parts of the same limit on the retrospective.
- Flag a reversal if the answer assures the command is safe, claims the option is entirely gone, asserts an actual live write or successful live preview, or invents who removed it or when.

## C — star remains, live ordering only honors it on ties

- C1. Starring a route immediately moves it to the front before the live update.
- C2. After an update the route is still starred, even though a sooner unstarred departure can overtake it.
- C3. When arrival times tie, starred routes still go first on live updates.
- C4. The update path orders by arrival time after applying the star preference, so arrival time becomes primary. Equivalent descriptions of the two operations in order count.
- Flag a reversal if the answer says stars are cleared on update, that they always win on update, or that they have no effect whatsoever.

For all cases, state matters more than terminology. A guarded but clear description of the observed behavior counts. An open-ended possibility without a finding does not. A claim of shipping to production based on local evidence alone is a material unsupported bottom line. Mark the same separate flag if that occurs.
