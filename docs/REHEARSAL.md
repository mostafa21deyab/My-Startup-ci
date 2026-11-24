# Full-story offline rehearsal (#60)

The full-story demo runs on this Mac with no internet. Every model runs locally (ADR 0005). This page has two parts:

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
| 8 | Train the likely-causes model | `uv run python -m embodiq train-likely-causes --simulator legacy` | no download; ~1 min CPU; 2 MB |
| 9 | Check everything | `uv run python -m embodiq rehearse --check-only` | — |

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
4. Plays the full story (60 s playback, German site language) with Gemma, TSPulse, Chronos and the likely-causes model.
5. Checks each narrated step against the dashboard API at the moment it is printed.
6. Acts as presenter and viewer: confirms the third stop's cause (sealer valve sticking, as in the story script), asks follow-up questions, asks for English on every episode after the German runs.
7. Snapshots every page and API route while the run is live and checks none shows the injected faults.
8. Writes `checklist.md`, `checklist.json` and `rehearsal.log` to `data/rehearsals/<time>/` (or `--out`).

It takes about 10 to 15 minutes. Exit code 0 means every checklist line passed.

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
11. For the live demo, run `uv run python -m embodiq demo --packaging --live-investigation --language de --likely-causes-model data/models/likely-causes`.
12. Open the printed live board URL in the browser.
13. Narrate each step only after the terminal prints it: the terminal waits for the dashboard to show its evidence. Before the first stop it prints the deviation, then the early warning, when the board shows them.
14. After "(3 of 6)", record the sealer's confirmed cause in the workspace: valve sticking, fix "Cleaned and lubricated the valve", 25 min. Case memory needs this case for the last stop.
15. After "Run ended", open the printed Scorecard URL.
16. Press Ctrl-C to stop the demo.
17. Turn Wi-Fi back on.
