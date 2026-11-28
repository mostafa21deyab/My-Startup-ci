# Offline demo rehearsal (#60, #62)

The demo runs on this Mac with no internet. Every model runs locally (ADR 0005). The default is the physics cell's `physics-demo` story (seed 47, 4 stops). `--simulator legacy` rehearses the legacy cell's `full-story` (6 stops), the fallback. This page has two parts:

1. One-time setup on a fresh machine (needs the network once).
2. The presenter checklist for the final run with Wi-Fi off.

`uv run python -m embodiq rehearse` checks every setup piece first. A missing piece stops it before anything starts, and it prints the command that sets the piece up. It never fails silently.

## One-time setup on a fresh machine

Run these once, with the network on, from the repository folder. Sizes are measured on an Apple M4 Mac (November 2026).

| # | Step | Command | Download / disk |
|---|---|---|---|
| 1 | Install Homebrew tools | `brew install uv mosquitto ollama` | Mosquitto ~3 MB, Ollama ~64 MB |
| 2 | Python with `lzma` (pinned in `.python-version`: uv's 3.10.20) | `uv python install` | ~40 MB |
| 3 | Python packages, with the TSPulse and Chronos groups | `uv sync --group dev --group tspulse --group chronos` | ~850 MB `.venv` (torch ~340 MB) |
| 4 | Local language model file | `uv run python -m embodiq setup-model` | 5.2 GB (Gemma 4 E4B, 4-bit) |
| 5 | Serve it from Ollama | see below | ~5.2 GB more: Ollama keeps its own copy |
| 6 | TSPulse health-score weights | `uv run --group tspulse python -m embodiq setup-tspulse` | 4 MB, then ~20 s CPU to fit healthy limits |
| 7 | Chronos early-warning weights | `uv run --group chronos python -m embodiq setup-chronos` | 35 MB |
| 8 | Train the physics likely-causes model | `uv run python -m embodiq train-likely-causes --simulator physics` | no download; ~33 min |
| 9 | Calibrate the physics case memory | `uv run --group tspulse python -m embodiq calibrate-case-memory` | no download; ~13 min; 7 MB |
| 10 | Train the legacy likely-causes model (fallback) | `uv run python -m embodiq train-likely-causes --simulator legacy` | no download; ~1 min CPU; 2 MB |
| 11 | Check everything | `uv run python -m embodiq rehearse --check-only` (and `--simulator legacy`) | — |

⚠️ The case-memory calibration is keyed to the code that made it (case_memory, likely_causes, tspulse, physics and baseline modules). After a code change there the demo prints "Case memory off" and the rehearsal's "Real local models ran" line fails: run step 9 again.

Total: about 12 GB of disk, about 5.3 GB of download.

Step 5, serve the model from Ollama (once):

1. Start Ollama: `brew services start ollama`.
2. Write a file `data/models/Modelfile.gemma` with two lines: `FROM ./gemma-4-E4B_q4_0-it.gguf` and `PARAMETER num_ctx 8192`.
3. Run `ollama create gemma-4-e4b-it-q4_0 -f data/models/Modelfile.gemma` from `data/models`.

⚠️ Python `lzma`: TSPulse setup and loading need Python's `lzma` module. A pyenv Python built without `xz` (seen with pyenv 3.10.3) lacks it, and `setup-tspulse` then fails. Use uv's own Python (step 2). `.python-version` pins `3.10.20`, which only uv's build matches, so `uv sync` and `uv run` pick it. Check: `uv run python -c "import lzma"`. The rehearsal checks it too.

Model files may live in another checkout. Point at them with `--tspulse-dir`, `--chronos-dir` and `--likely-causes-model` (or `EMBODIQ_TSPULSE_DIR`, `EMBODIQ_CHRONOS_DIR`, `EMBODIQ_LIKELY_CAUSES_DIR`). A git worktree without `data/models/` reads the main checkout's copy.

## What `rehearse` does

1. Checks the setup pieces above.
2. Re-runs itself under macOS `sandbox-exec`: the OS refuses every outbound connection except to localhost. Wi-Fi can stay on. Without `sandbox-exec` it falls back to a weaker in-process guard, and the checklist says so.
3. Proves the block from inside: `1.1.1.1:443` and `huggingface.co:443` must be refused by policy ("Operation not permitted"); the Ollama port on 127.0.0.1 must answer.
4. Plays the story (60 s playback, German site language) with Gemma, TSPulse, Chronos, the likely-causes model and case memory: `physics-demo` on the physics cell (default), `full-story` with `--simulator legacy`.
5. Checks each narrated step against the dashboard API at the moment it is printed.
6. Acts as presenter and viewer: records a confirmed cause (sealer valve sticking: the first stop on the physics cell, the third on the legacy cell), asks follow-up questions, asks for English on every episode after the German runs.
7. Checks what each story really does. Legacy: an episode is flagged unfamiliar and one matches a confirmed case. Physics: the unfamiliar check and case memory ran on every episode; a flag or a match is reported, not required (the check is known weak there, issue register P77).
8. Snapshots every page and API route while the run is live and checks none shows the injected faults.
9. Writes `checklist.md`, `checklist.json` and `rehearsal.log` to `data/rehearsals/<time>/` (or `--out`).

It takes about 7 to 9 minutes at 60 s playback (measured: physics 534 s, legacy 424–502 s). Exit code 0 means every checklist line passed.

A presenter may slow playback: rehearse that speed too, e.g. `uv run python -m embodiq rehearse --run-seconds 600` (about 10 min more).

## Presenter checklist: final run with Wi-Fi off

1. Plug in the Mac's power cable.
2. Quit other heavy apps (browsers with many tabs, Spotlight indexing, other agents).
3. Open a terminal in the repository folder.
4. Run `brew services start ollama`.
5. Run `uv run python -m embodiq rehearse --check-only`. Every line must show ✅.
6. Turn Wi-Fi off in the menu bar. Unplug any network cable.
7. Run `uv run python -m embodiq rehearse`.
8. Wait for the last line, "checklist: N of N lines pass".
9. Open the printed `checklist.md`. Read every ❌ and ⚠️ line.
10. Check "Gaps seen": expect 1–2 episodes with a labelled "not asked: queue is full" fallback at 60 s playback (known, issue register G7).
11. For the live demo, run `uv run python -m embodiq demo --packaging --live-investigation --language de` (physics cell; it picks `data/models/likely-causes-physics`). Do not pass the legacy model to the physics cell. Fallback: add `--simulator legacy` (it picks `data/models/likely-causes`).
12. Open the printed live board URL in the browser.
13. Narrate each step only after the terminal prints it: the terminal waits for the dashboard to show its evidence. Before the first stop it prints the deviation; it prints the early warning when the board shows one (physics: before the pusher stop; legacy: before the first stop).
14. Record the sealer's confirmed cause in the workspace: valve sticking, fix "Cleaned and lubricated the valve", 25 min. Physics: on the first episode (sealer), soon after it opens. Legacy: after "(3 of 6)"; case memory needs this case for the last stop.
15. After "Run ended", open the printed Scorecard URL.
16. Press Ctrl-C to stop the demo.
17. Turn Wi-Fi back on.

## Conveyor overheat story (#78): 60 s, no models

A separate, shorter story on the simulated conveyor. It needs no Ollama, no Mosquitto and no network. Simulated, physics simplified (docs/conveyor-motor.md). `rehearse` does not play it; rehearse it by running it once.

1. Run `uv run python -m embodiq demo --conveyor-scenario overheat`.
2. Open the printed "Conveyor overheat board:" URL in the browser. The healthy reports last 5 s, so open it at once.
3. Narrate each "Moment N of 4" line only after the terminal prints it: the terminal waits for the dashboard API to show the moment, and prints its times from that API. With the defaults (seed 0): Motor current up (machine min 5 since the run began), Temperature rising (6), Fault code reported (22), Conveyor Stopped (23), about 23 s after the board URL. The terminal never names or times the injected fault; the demo judges each report against earlier reports only.
4. Say what each line shows: an observation and its source time, collector receive time and gap. Do not say the overload or the temperature caused the stop (ADR 0001).
5. After "The fault code opened a fault incident", open that link to show the incident.
6. Press Ctrl-C to stop the demo. Its evidence stays in the printed folder.

Options:

- `--seed N`: the sensor-noise seed (default 0).
- `--overload-multiple`, `--overload-start`: the injected fault (defaults 1.5 × rated load, machine min 5). Seed 0 measured: 1.3 trips on report 46 (inside 60 s); 1.25 trips only on report 102; 1.2 does not trip in 600 reports. If a moment does not show within 60 s of the previous one (the first: of the story start), the demo stops with 'The dashboard API did not show "…" within 60 s'.

"Motor current up" is the first current report above every earlier current report plus 0.03 A (3 × the 0.01 A sensor sd). "Temperature rising" is the first temperature report above every temperature report received before the current-up report plus 0.9 °C (3 × the 0.3 °C sensor sd). Measured over seeds 0-999 (defaults): current up on report 5 for 979 seeds; on 21 seeds healthy current noise alone shows it earlier (report 1-4). Temperature rising on report 6 for 998 seeds. Seed 0 shows neither case.
