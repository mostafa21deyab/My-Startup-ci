# Evidence page: UI notes from the demo walkthrough

Working list from walking through `embodiq demo --with-robot`. It fed the design exploration in `.open-design/embodiq-edge-warehouse-machine-stoppage-evidence/` and spec #29, built as the `/live` and `/investigate` pages (PR #38). The old `/evidence` page is unchanged, so the fix list below still applies to it.

## Decisions

- Open with one status line per machine: name, current state, and how long it has been in that state.
- The timeline shows state changes by default and folds repeats into one line, such as `×21 reports`. Every raw report stays one click away.
- Colour shows state, not machine: green Running, amber Stopped, red Faulted, grey stripes Silent or unknown.
- Normal text uses one readable font at 14–16 px. Code-style text appears only inside Inspect.
- Always name the machine next to its state. Don't use the word "down".
- Caveat wording: "Close in time; cause not established. Robot timestamp is self-reported and unverified."

## Fix list

1. Inspect jumps to the details and highlights them.
2. Move the gaps to the top.
3. Show only changes by default.
4. Use one time zone everywhere. The date boxes use local time and the rows use UTC.
5. Hide technical details until asked for.
6. Rename the page: "Conveyor investigation" leaves out the robot.
7. Show short times such as `21:35:37`, and keep the full timestamp in Inspect.
8. Add space between the **Arrived late** box and `Mode =`.
9. Reword the caveat (see Decisions).
10. Label Quiet periods, such as "Conveyor quiet for 21 s: no values changed, still connected".
11. Make fault rows stand out.
12. Put the robot and its gaps on the first chart. Today the chart and its Missing coverage box are conveyor-only, so the demo's real gaps never appear there.
13. Don't show the startup moment as a gap. Every collector start draws a Missing coverage box for the time until its subscription is ready (26 ms in the measured run).
14. Move explanation paragraphs behind a small "?".
15. Check why the chart looks empty for the first couple of minutes. A row limit is suspected, not confirmed.
16. Don't put the cause caveat on startup rows. It appears on the first `Running`, `FaultCode` and birth rows, where nothing happened.
17. State the row order on the page. Rows run oldest first, with nothing saying so.
18. Label the timeline order as "arrival order, not event order".
19. Check `during_recorded_gap`: it compares the robot's unverified time with gap times from Embodiq's clock, and the page doesn't say so.
20. Check device death time: Embodiq uses its own clock, while Sparkplug §5.7 says hosts must use the `DDEATH` payload timestamp. Choose deliberately.

## Measurements

From one run with 60-second steps, at 1440 × 900: the page was about 58,800 px tall with about 12,400 words, and the combined timeline was about 50,000 px of that.

## Known departures in the built pages (#29)

- **Not listening** is a fourth Reporting status (see GLOSSARY). The spec named only Reporting, Quiet and Silent. Our own outage must not count machines as Silent, so it gets its own status and count, and the reporting totals still add up.
- **44 px targets**: strip marks have a 44 px tall touch area, but not 44 px wide. A 1 s mark on a 15-minute strip sits a few pixels from its neighbours. The whole machine tile is the full-size target that opens Investigate.
- **Fault marks on strips** carry no "!" (too narrow at 4 px). The tile itself shows it.
