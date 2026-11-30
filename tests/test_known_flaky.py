"""No test is dismissed as flaky (retro of #83). tests/KNOWN_FLAKY lists tests known to fail now and then, one per
line: `<pytest node id> #<issue>`, optionally followed by a note. Every entry names the issue that tracks its fix;
an entry without an issue number fails here. The file stays empty while no test is known flaky.
Stdlib only: scripts/quick-check.sh runs it."""
import re
from pathlib import Path

KNOWN_FLAKY = Path(__file__).resolve().parent / "KNOWN_FLAKY"
ENTRY = re.compile(r"^\S+\s+#\d+\b")


def unlinked(text):
    """The entries (non-blank lines) that name no issue number."""
    return [line for line in text.splitlines() if line.strip() and not ENTRY.match(line.strip())]


def test_every_known_flaky_test_names_its_issue():
    found = unlinked(KNOWN_FLAKY.read_text())
    assert not found, "tests/KNOWN_FLAKY entries without an issue number (`<test> #<issue>`):\n" + "\n".join(found)


def test_an_entry_without_an_issue_number_is_caught():
    assert unlinked("tests/test_a.py::test_b #106\n\ntests/test_c.py::test_d #7 fails under load\n") == []
    assert unlinked("tests/test_a.py::test_b\ntests/test_c.py::test_d flaky, see chat\ntests/test_e.py #\n") == [
        "tests/test_a.py::test_b", "tests/test_c.py::test_d flaky, see chat", "tests/test_e.py #"]
