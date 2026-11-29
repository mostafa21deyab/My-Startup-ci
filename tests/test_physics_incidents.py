"""Likely causes and case memory learn from the physics cell's own generated incidents when it is the selected
simulator (spec #62 review S3, stories 7-9): known causes A-E only, played as physical faults until fault 104;
the unlisted faults (U1, U2, U5) never enter a training or calibration set (owner Q12). The legacy cell's path is
unchanged. Short counts keep the fast tests short; the full train and calibrate run is slow-marked."""

import inspect
import random

import pytest

from embodiq import case_memory, likely_causes, physics_cell, physics_incidents
from embodiq.known_causes import KNOWN_CAUSES
from embodiq.physics_faults import UNLISTED


def spy_plays(monkeypatch, in_process=True):
    """Every physics run played in this process, with its fault kinds and the modules on the stack when it started,
    and every generated incident's scenario (built here, played here or in a worker process)."""
    plays, drawn = [], []
    original, draw = physics_cell._Run.__init__, physics_incidents.scenario

    def spy(self, scenario, *args, **kwargs):
        callers = {frame.frame.f_globals.get("__name__") for frame in inspect.stack()}
        plays.append(({f["kind"] for f in scenario["faults"]}, callers))
        original(self, scenario, *args, **kwargs)

    def drawn_spy(*args, **kwargs):
        made = draw(*args, **kwargs)
        drawn.append({f["kind"] for f in made["faults"]})
        return made

    monkeypatch.setattr(physics_cell._Run, "__init__", spy)
    monkeypatch.setattr(physics_incidents, "scenario", drawn_spy)
    if in_process:
        monkeypatch.setenv("EMBODIQ_INCIDENT_WORKERS", "1")  # so the play spy sees every generated run too
    else:  # worker processes even on a 2-CPU runner, where the default (CPU count less one) is 1 (P81)
        monkeypatch.setenv("EMBODIQ_INCIDENT_WORKERS", "2")
    return plays, drawn


def test_a_generated_physics_incident_holds_one_known_cause_and_an_unlisted_fault_is_refused():
    rng = random.Random(4)
    for cause in KNOWN_CAUSES:
        for index in range(20):
            played = physics_incidents.scenario(rng, index, cause)
            assert played["format"] == "physics"
            assert [f["kind"] for f in played["faults"]] == [cause]
    for unlisted in UNLISTED:
        with pytest.raises(physics_incidents.UnlistedFault):
            physics_incidents.scenario(rng, 0, unlisted)
    with pytest.raises(physics_incidents.UnlistedFault):
        next(iter(physics_incidents.Played(1, ("A", "U5"))))


def test_physics_likely_causes_incidents_are_played_on_the_physics_cell_with_known_causes_only(monkeypatch):
    plays, drawn = spy_plays(monkeypatch)
    rows = likely_causes.generate(2, seed=5, simulator="physics")
    assert len(rows) == 2 and {row[1] for row in rows} <= set(likely_causes.CAUSES)
    assert all(len(row[0]) == len(likely_causes.FEATURES) for row in rows)
    # Faulted runs: one known cause each, A-D (training); the healthy runs fit the physics cell's bands.
    generated = [kinds for kinds, callers in plays if kinds and "embodiq.physics_incidents" in callers]
    assert generated and all(len(kinds) == 1 and kinds <= set(likely_causes.CAUSES) for kinds in generated)
    assert all(not kinds for kinds, callers in plays if "embodiq.physics_incidents" not in callers)
    assert generated == drawn[:len(generated)]
    assert not any(set(UNLISTED) & kinds for kinds, _ in plays)


@pytest.mark.slow
def test_physics_likely_causes_and_case_memory_train_and_calibrate_on_physics_runs_of_a_to_e_only(
        tmp_path, monkeypatch):
    plays, drawn = spy_plays(monkeypatch, in_process=False)  # generated runs play in worker processes here
    card = likely_causes.train(60, seed=6, out=tmp_path / "model", simulator="physics")
    assert card["simulator"] == "physics"
    assert set(card["counts"]) == set(likely_causes.CAUSES)  # E is never trained
    assert card["generated"]["kept"] >= 30 and card["generated"]["played"] >= card["generated"]["kept"]
    # The physics card's healthy reference is the physics cell's own bands, not the legacy cell's.
    assert card["reference"] == likely_causes.reference("physics") != likely_causes.reference()
    model = likely_causes.LikelyCauses(tmp_path / "model", simulator="physics")
    assert model.held_out()["incidents"] > 0
    with pytest.raises(likely_causes.ModelMissing, match="physics"):
        likely_causes.LikelyCauses(tmp_path / "model", simulator="legacy")
    memory = case_memory.remember(case_memory.FeatureBackend(simulator="physics"), incidents=30, seed=7,
                                  simulator="physics", cache_dir=tmp_path / "cache")
    assert memory.card["simulator"] == "physics" and memory.card["causes_measured"] == list(KNOWN_CAUSES)
    # Played in this process: healthy runs only (the bands); every generated run was drawn with one known cause.
    assert all(not kinds for kinds, _ in plays)
    played = drawn
    assert played and all(len(kinds) == 1 and kinds <= set(KNOWN_CAUSES) for kinds in played)
    assert "E" in set().union(*played)  # the unfamiliar known cause is played, only to measure
    assert not any(set(UNLISTED) & kinds for kinds in played)
    # A second start reads the calibration from its cache: no run is played again.
    before = len(drawn)
    again = case_memory.remember(case_memory.FeatureBackend(simulator="physics"), incidents=30, seed=7,
                                 simulator="physics", cache_dir=tmp_path / "cache")
    assert len(drawn) == before and again.threshold == memory.threshold and again.card["measured"] == \
        memory.card["measured"]
