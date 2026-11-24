"""Public datasets as sources (spec #62, Track 2): the data contract, where the files live and the one-time setup.

## The data contract

Every source (the simulated packaging cell, a public dataset, later a pilot plant) gives two things, always apart:

1. **Observations**: timestamped signal values, in time order, as `Sample(time, values)`: every value one source
   reported at one moment of its own clock. They go into the evidence store exactly as the collector writes them
   (`multi_seed.record_source`: change-only reports, the source's clock as source timestamp). Fault codes and events
   are observations too (a signal such as `FaultCode` or `CycleCount`).
2. **Recorded faults**: what the source states really went wrong, kept in the truth store (`truth.TruthStore.
   record_fault`), never in evidence (ADR 0001) and read only after the run ended (`truth.read_run`). Each is a dict:
   - required: `id`, `kind` (what went wrong, such as "valve switching lag"), `where` (the component),
     `began_at` (ISO time on the source clock: the first moment it held);
   - optional (None when the source does not say): `out_of_spec_at` (crossed a stated limit), `stop_at` (stopped
     the machine), `repaired_at` (first moment it no longer held), `params` (the source's own details, such as
     severity grades).

**Signal mapping rule.** A dataset column takes one of our signal names only where the physics matches (a cycle
counter is `CycleCount`); every other column keeps the dataset's own name (`PS2`, not `InletPressure`). Each
`Channel` states the dataset column, unit, the rate the dataset states, how it reaches evidence (`replay`) and
whether it was mapped. Every result names the channel it used.

**An adapter** (one per source, registered in `DATASETS`) offers: `name`, `title`, `licence`, `citation`,
`channels` ({name: Channel}), `assumed` (lines: what the replay assumes that the source does not state),
`split(train_share)` (by time, never random rows), `samples(part, channels)` and `recorded_faults(part)` for one
part of the split ("train" or "held-out"), and `scored` (the recorded-fault kind the benchmark scores, its analogue
in our cell and the channels chosen for it, with why). A dataset whose files are separate sessions of its rig (SKAB)
instead offers `runs()`: one such adapter per session, each split, fitted and replayed on its own; and optionally
`summarise(results, methods)`, its own views of the finished runs (SKAB: per onset profile, its leaderboard).
Optional (#67, MetroPT-3): `system` (what the source is, in the report's labels), `methods` (the benchmark's methods
on it, `multi_seed.METHODS`), `measured_rate()` (the sample rate measured from the files, beside the documented
one), `method_channels` ({method: channels it uses}), `rules()` (rule baselines fitted on the training split),
`series()` (what the early warning forecasts, `early_warning.Series`), `gap_seconds` / `period_seconds` (a silence
longer than this is a collection gap, not healthy time) and `early_hours` (deviations or warnings this long before out of spec are
also counted on their own line).

## Files

Downloaded once by `python -m embodiq setup-dataset NAME` (owner approved, 2026-11-23) into `data/datasets/NAME/`
of the main checkout (worktrees share it; `EMBODIQ_DATASETS_DIR` moves the parent folder), with a `manifest.json`
that records the URL, size, sha256 and licence. Never committed; CI uses small fixtures in each dataset's real
format under `tests/fixtures/`. Nothing here opens a network connection except `setup_dataset` (ADR 0005).
"""

from dataclasses import dataclass, asdict
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
from urllib.request import urlopen
import zipfile

from .model_files import _main_checkout


class DatasetMissing(Exception):
    """A dataset's files are not on this machine; the message names the setup command."""


@dataclass(frozen=True)
class Channel:
    """One dataset column as it reaches evidence (see the signal mapping rule)."""
    name: str
    column: str
    unit: str
    rate_hz: float
    replay: str
    mapped: bool = False
    kind: str = "Double"  # OPC UA variant type name

    def describe(self):
        return asdict(self)


@dataclass(frozen=True)
class Sample:
    """What one source reported at one moment of its own clock (an aware datetime)."""
    time: datetime
    values: dict


@dataclass(frozen=True)
class Download:
    """A dataset's pinned archive: where it comes from, its size and sha256, and the files it must hold."""
    url: str
    file: str
    size: int
    sha256: str
    members: tuple
    licence: str
    licence_url: str
    strip: str = ""  # a folder prefix every member has in the archive, left out when unpacked


class Adapter:
    """The data contract's adapter (module docstring), one base for every source, with every optional member's
    default stated here (review T10: callers ask the adapter, never guess with hasattr/getattr). Required of a
    subclass: `name`, `title`, `licence`, `citation`, `channels`, `assumed`, `scored`, `split`, `samples`,
    `recorded_faults`, and `system` (what the source is, in the report's labels; checked when the class is made)."""

    system = None
    condition = "line_speed"  # the healthy baseline's operating condition (UCI: "cycle_second")
    gate = None  # None: the source reports no running state; every report is judged
    methods = ("healthy-bands", "tspulse")  # the non-fair benchmark's methods on it (`multi_seed.METHODS`)
    bands_title = "Healthy bands · median ± 3·MAD per operating condition"
    gap_seconds = None  # None: the source has no collection gaps
    period_seconds = 1  # how long one sample covers
    early_hours = None  # None: no "before out of spec" line

    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__(**kwargs)
        if not cls.system:
            raise TypeError(f"Dataset adapter {cls.__name__} must state its system (what the source is)")

    @property
    def run_label(self):
        return self.name

    @property
    def slug(self):
        return self.name

    @property
    def method_channels(self):
        """{method: the channels it uses}; empty: every method uses the scored channels."""
        return {}

    def runs(self):
        """The independent runs: one for a continuous recording; one per session for a dataset of several (SKAB)."""
        return [self]

    def series(self):
        """What the early warning forecasts on this source (`early_warning.Series`), or None: no forecast series."""
        return None

    def measured_rate(self):
        """The sample rate measured from the files, beside the documented one; None: not measured."""
        return None

    def rules(self):
        """Rule baselines fitted on the training split ({method: bands-like model}); none by default."""
        return {}

    def summarise(self, results, methods):
        """The dataset's own views of the finished runs (merged into its report section); none by default."""
        return {}


def datasets():
    """name -> (adapter class, Download)."""
    from . import metropt3, skab, uci_hydraulic
    return {uci_hydraulic.NAME: (uci_hydraulic.UCIHydraulic, uci_hydraulic.DOWNLOAD),
            metropt3.NAME: (metropt3.MetroPT3, metropt3.DOWNLOAD),
            skab.NAME: (skab.SKAB, skab.DOWNLOAD)}


def data_dir(name):
    """Where a dataset's files live: EMBODIQ_DATASETS_DIR/NAME when set, else data/datasets/NAME in the main
    checkout (so every worktree shares one download), else data/datasets/NAME here."""
    if os.environ.get("EMBODIQ_DATASETS_DIR"):
        return Path(os.environ["EMBODIQ_DATASETS_DIR"]) / name
    main = _main_checkout()
    return (main if main is not None else Path(".")) / "data" / "datasets" / name


def setup_command(name):
    return f"uv run python -m embodiq setup-dataset {name}"


def load(name, directory=None):
    """The adapter of a registered dataset over its files (raises DatasetMissing)."""
    known = datasets()
    if name not in known:
        raise ValueError(f"Unknown dataset {name!r}; known: {', '.join(known)}")
    adapter, _ = known[name]
    directory = Path(directory) if directory else data_dir(name) / "raw"
    return adapter(directory)


def fetch(url, target, size, sha256, out=print, label=None):
    """Download `url` to `target` once, checking its size and sha256; a failed check discards the file. Returns
    True when `target` now holds the checked file. Setup only (datasets here, model files in `setup_model`):
    Embodiq opens no other internet connection (ADR 0005)."""
    part = target.with_name(target.name + ".part")
    digest, got, shown = hashlib.sha256(), 0, 0
    shown_size = f"{size / 1e9:.2f} GB" if size >= 1e8 else f"{size / 1e6:.1f} MB"
    out(f"Downloading {label or url} ({shown_size}) ...")
    try:
        with urlopen(url, timeout=60) as response, part.open("wb") as file:
            while chunk := response.read(1 << 20):
                file.write(chunk)
                digest.update(chunk)
                got += len(chunk)
                if got > size:
                    break
                if got * 10 // size > shown:
                    shown = got * 10 // size
                    out(f"  {shown * 10}%")
    except OSError as error:
        part.unlink(missing_ok=True)
        out(f"❌ Download failed: {error}. Check the internet connection for this one-time setup and retry.")
        return False
    if got != size or digest.hexdigest() != sha256:
        part.unlink(missing_ok=True)
        out("❌ Downloaded file failed its size or checksum check; it was discarded. Retry the setup command.")
        return False
    part.replace(target)
    out(f"✅ Downloaded {target}")
    return True


def _checked(path, size, sha256):
    if not path.is_file() or path.stat().st_size != size:
        return False
    digest = hashlib.sha256()
    with path.open("rb") as file:
        while chunk := file.read(1 << 20):
            digest.update(chunk)
    return digest.hexdigest() == sha256


def setup_dataset(name, directory=None, download=None, out=print):
    """Download a dataset once, check it, unpack its expected files into `raw/` and write `manifest.json` (URL,
    size, sha256, licence). Returns 0 when the dataset is ready, else 1; every problem is reported."""
    known = datasets()
    if name not in known:
        out(f"❌ Unknown dataset {name!r}; known: {', '.join(known)}")
        return 1
    adapter, pinned = known[name]
    spec = download or pinned
    directory = Path(directory) if directory else data_dir(name)
    directory.mkdir(parents=True, exist_ok=True)
    archive = directory / spec.file
    out(f"{adapter.title} ({spec.licence}, {spec.licence_url})")
    if _checked(archive, spec.size, spec.sha256):
        out(f"✅ Already downloaded and checked: {archive}")
    elif not fetch(spec.url, archive, spec.size, spec.sha256, out):
        return 1
    raw = directory / "raw"
    raw.mkdir(exist_ok=True)
    with zipfile.ZipFile(archive) as bundle:
        names = set(bundle.namelist())
        missing = [member for member in spec.members if member not in names]
        if missing:
            out(f"❌ The archive lacks {', '.join(missing)}; it was not unpacked.")
            return 1
        for member in spec.members:  # only the pinned names (no ".."): nothing can land outside raw/
            target = raw / member.removeprefix(spec.strip)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(bundle.read(member))
    manifest = {"dataset": name, "title": adapter.title, "url": spec.url, "file": spec.file, "size": spec.size,
                "sha256": spec.sha256, "licence": spec.licence, "licence_url": spec.licence_url,
                "citation": adapter.citation, "files": list(spec.members),
                "set_up_at": datetime.now(timezone.utc).isoformat()}
    (directory / "manifest.json").write_text(json.dumps(manifest, indent=1))
    out(f"✅ {adapter.title} ready in {raw}; licence and checksum recorded in {directory / 'manifest.json'}")
    return 0
