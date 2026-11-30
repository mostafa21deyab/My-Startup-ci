"""scripts/check-spec-provenance.sh (retro of #83): implement-spec starts only on a spec published by /to-spec whose
open tickets were all published by /to-tickets. The spec needs the `<!-- to-spec -->` marker and the to-spec
sections; each open sub-issue needs `<!-- to-tickets: spec #<spec> -->`.

Tested through the script, with a fake `gh` on PATH that serves tests/fixtures/spec_provenance.json and applies the
`--jq` filter with jq, as gh does. One test reads the real tracker: spec #83 and its tickets came before the gate,
so they carry no markers and must fail."""
import copy
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "check-spec-provenance.sh"
FIXTURE = json.loads((ROOT / "tests" / "fixtures" / "spec_provenance.json").read_text())
REPO = "mostafa21deyab/My-Startup"

FAKE_GH = '''import json, re, subprocess, sys
args = sys.argv[1:]
data = json.load(open(sys.argv[0] + ".json"))
query = args[args.index("--jq" if "--jq" in args else "-q") + 1]
if args[:2] == ["issue", "view"]:
    value = {"body": data["issues"][args[2]]["body"]}
elif args[0] == "api":
    value = data["sub_issues"][re.search(r"issues/(\\d+)/sub_issues$", [a for a in args if "sub_issues" in a][0])[1]]
else:
    sys.exit("fake gh: unexpected " + " ".join(args))
sys.stdout.write(subprocess.run(["jq", "-r", query], input=json.dumps(value), capture_output=True, text=True,
                                check=True).stdout)
'''


def check(tmp_path, spec, data):
    """Run the script for `spec` against `data` (the fixture's shape) served by a fake gh."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    gh = bin_dir / "gh"
    gh.write_text(f"#!{sys.executable}\n" + FAKE_GH)
    gh.chmod(0o755)
    (bin_dir / "gh.json").write_text(json.dumps(data))
    environment = os.environ | {"PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"}
    done = subprocess.run(["sh", str(SCRIPT), str(spec)], env=environment, capture_output=True, text=True, timeout=30)
    return done.returncode, done.stdout + done.stderr


def edited(change):
    data = copy.deepcopy(FIXTURE)
    change(data)
    return data


def test_a_spec_and_tickets_from_to_spec_and_to_tickets_pass(tmp_path):
    code, out = check(tmp_path, 500, FIXTURE)
    assert code == 0, out
    assert "passed (2 open tickets)" in out  # the closed hand-written ticket is not checked


def test_a_spec_without_the_to_spec_marker_fails(tmp_path):
    data = edited(lambda d: d["issues"]["500"].update(body=d["issues"]["500"]["body"].replace("<!-- to-spec -->", "")))
    code, out = check(tmp_path, 500, data)
    assert code == 1 and "spec #500 has no <!-- to-spec --> marker" in out


def test_a_spec_missing_a_to_spec_section_fails(tmp_path):
    data = edited(lambda d: d["issues"]["500"].update(
        body=d["issues"]["500"]["body"].replace("## Out of Scope", "## Not now")))
    code, out = check(tmp_path, 500, data)
    assert code == 1 and "no '## Out of Scope' section" in out and "Problem Statement" not in out


def test_an_open_ticket_without_the_marker_for_this_spec_fails(tmp_path):
    def change(d):
        d["sub_issues"]["500"][0]["body"] = "Hand-written ticket."
        d["sub_issues"]["500"][1]["body"] = d["sub_issues"]["500"][1]["body"].replace("spec #500", "spec #499")
    code, out = check(tmp_path, 500, edited(change))
    assert code == 1
    assert "ticket #501 has no <!-- to-tickets: spec #500 --> marker" in out
    assert "ticket #502 has no" in out and "#503" not in out


def test_a_spec_with_no_open_tickets_fails(tmp_path):
    data = edited(lambda d: d["sub_issues"].update({"500": d["sub_issues"]["500"][2:]}))
    code, out = check(tmp_path, 500, data)
    assert code == 1 and "spec #500 has no open sub-issues" in out


def test_a_missing_spec_number_is_a_usage_error(tmp_path):
    assert check(tmp_path, "", FIXTURE)[0] == 2 and check(tmp_path, "#83", FIXTURE)[0] == 2


def tracker_readable():
    try:
        return subprocess.run(["gh", "issue", "view", "83", "-R", REPO, "--json", "number"], capture_output=True,
                              timeout=30).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def test_spec_83_and_its_tickets_fail_because_they_carry_no_markers():
    if not tracker_readable():
        pytest.skip(f"gh cannot read {REPO} here (the public CI mirror has no access to the private tracker)")
    done = subprocess.run(["sh", str(SCRIPT), "83"], capture_output=True, text=True, timeout=60)
    assert done.returncode == 1, done.stdout + done.stderr
    assert "spec #83 has no <!-- to-spec --> marker" in done.stdout
    tickets = subprocess.run(["gh", "api", "--paginate", f"repos/{REPO}/issues/83/sub_issues", "--jq",
                              '.[] | select(.state == "open") | .number'], capture_output=True, text=True,
                             timeout=60, check=True).stdout.split()
    for number in tickets:  # #84-#104 while #83 is open
        assert f"ticket #{number} has no <!-- to-tickets: spec #83 --> marker" in done.stdout
    if not tickets:
        assert "spec #83 has no open sub-issues" in done.stdout
