"""Glossary guard: the words docs/GLOSSARY.md says to avoid do not appear in embodiq/ code identifiers or UI strings
(Python names and string literals other than docstrings; JS, HTML and JSON outside comments).

A term is matched as whole words, after splitting identifiers (`rootCause`, `root_cause`, `root-cause` all read
"root cause"), so a word inside a larger word never counts. Two rules come from the glossary itself:
- an Avoid term that is, or is a word of, a defined term ("Likely causes", "fault" of "Injected fault") is
  skipped: it is avoided only as a name for another concept, and it is the right word for its own;
- defined terms are blanked out before matching, so "unknown fault scenario" is the term "Fault scenario",
  not "Unknown fault".
The rest is in ALLOWED below: legitimate senses a word match cannot tell apart from the avoided one.
"""

import ast
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GLOSSARY = ROOT / "docs" / "GLOSSARY.md"  # the glossary itself is never scanned

# Term -> regexes for its legitimate uses, matched against the split, lower-case text. A matching phrase is
# blanked out before the term is looked for. ".*" means every use is the legitimate sense.
ALLOWED = {
    # Coverage is about collection (the glossary's own qualifier); avoided only for the confidence level.
    "coverage": [r"(observation|collection|missing|robot|complete|continuous) coverage",
                 r"coverage (interrupt\w*|is unknown|unknown|resumed|starts|claim|was lost|remains)",
                 r"^coverage ?$", r"'coverage'|\bcoverage:"],  # the collection-gap incident kind
    # OPC UA defines a source timestamp; every use is that field.
    "source timestamp": [r".*"],
    # Network offline (rehearsal, Hugging Face offline mode) and Sparkplug's own STATE offline, not a machine state.
    "offline": [r"^offline$", r"offline (rehearsal|replays|mode)", r"(hf hub|transformers) offline", r"state offline",
                r"announces embodiq offline", r"while it is offline"],
    # A UI or field label; avoided only as a name for a confirmed cause.
    "label": [r".*"],
    # The robot simulator's script name and the CSS keyword, not a healthy baseline.
    "normal": [r"^normal$", r"white space:\s*normal"],
    # The checker and the model prompts name these words to reject them.
    "diagnosis": [r"\"diagnosis\""],
    "root cause": [r"\"root cause\"", r"\|root cause\|"],
    # The investigator is told machine control is not available: the right sense of the words.
    "machine control": [r"machine control, messages"],
    # A browser key name.
    "down": [r"arrow down", r"leak down"],  # the glossary's "Leak-down test" (#70)
    # SKAB's own names (#68): the benchmark's title, its anomaly-free file and its point-label column.
    "anomaly": [r"skoltech anomaly benchmark", r"anomaly free", r"^anomaly$"],
}


def terms():
    """(avoided terms to check, defined term names) from the glossary."""
    text = GLOSSARY.read_text()
    defined = {re.sub(r"\s*\(.*?\)", "", name).lower() for name in re.findall(r"^\*\*(.+?)\*\*:", text, re.M)}
    avoided = set()
    for line in re.findall(r"^_Avoid(?: \(German\))?_:\s*(.+)$", text, re.M):  # German too (#96)
        avoided |= {re.sub(r"\(.*?\)", "", t).strip().lower() for t in line.split(",")}
    words = {w for name in defined for w in name.split()} | defined
    return {t for t in avoided if t and t not in words}, defined


def split(text):
    """Lower-case words of an identifier or string: camelCase, snake_case and kebab-case split apart."""
    return re.sub(r"[_\-]+", " ", re.sub(r"([a-z])([A-Z])", r"\1 \2", text)).lower()


def python_texts(path):
    tree = ast.parse(path.read_text())
    docstrings = {id(node.body[0].value) for node in ast.walk(tree)
                  if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
                  and node.body and isinstance(node.body[0], ast.Expr)
                  and isinstance(node.body[0].value, ast.Constant) and isinstance(node.body[0].value.value, str)}
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstrings:
            yield node.lineno, node.value
        elif isinstance(node, ast.Name):
            yield node.lineno, node.id
        elif isinstance(node, ast.Attribute):
            yield node.lineno, node.attr
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            yield node.lineno, node.name
        elif isinstance(node, ast.arg):
            yield node.lineno, node.arg


def page_texts(path):
    """JS, HTML and CSS lines with comments blanked (line numbers kept)."""
    source = re.sub(r"/\*.*?\*/|<!--.*?-->", lambda m: "\n" * m.group().count("\n"), path.read_text(), flags=re.S)
    source = re.sub(r"(?<![:\\'\"])//.*", "", source)  # not the // of a URL or inside a quoted string
    return enumerate(source.splitlines(), 1)


def json_texts(path):
    def walk(value):
        if isinstance(value, dict):
            for key, item in value.items():
                yield key
                yield from walk(item)
        elif isinstance(value, list):
            for item in value:
                yield from walk(item)
        elif isinstance(value, str):
            yield value
    return ((0, text) for text in walk(json.loads(path.read_text())))


def texts():
    for path in sorted((ROOT / "embodiq").rglob("*")):
        if path.suffix == ".py" and not path.name.endswith("_pb2.py"):  # _pb2: generated by protoc
            found = python_texts(path)
        elif path.suffix in (".js", ".html", ".css"):
            found = page_texts(path)
        elif path.suffix == ".json":
            found = json_texts(path)
        else:
            continue
        for line, text in found:
            yield f"{path.relative_to(ROOT)}:{line}", text


def plural(term):
    """A regex for the term and its plural ("alarm", "alarms"; "anomaly", "anomalies"), as whole words."""
    word = re.escape(term)
    if term.endswith("y"):
        return rf"\b(?:{word}|{re.escape(term[:-1])}ies)\b"
    return rf"\b{word}(?:s|es)?\b"


def hits():
    avoided, defined = terms()
    blank = re.compile(r"\b(" + "|".join(re.escape(d) for d in sorted(defined, key=len, reverse=True)) + r")\b")
    for where, text in texts():
        words = split(text)
        for term in avoided:
            if not re.search(plural(term), words):
                continue
            rest = words
            for allowed in ALLOWED.get(term, ()):
                rest = re.sub(allowed, " ", rest)
            left = re.search(rf".{{0,40}}{plural(term)}.{{0,40}}", blank.sub(" ", rest))
            if left:
                yield f"{where}: {term!r} in {left.group()!r}"


def test_the_glossary_gives_terms_to_avoid():
    avoided, defined = terms()
    assert {"diagnosis", "root cause", "backfill", "coverage"} <= avoided
    assert {"likely causes", "fault", "silent"}.isdisjoint(avoided)  # the right words for their own terms
    assert {"incident episode", "fault scenario"} <= defined


def test_no_avoided_glossary_term_in_code_identifiers_or_ui_strings():
    found = list(hits())
    assert not found, "\n".join(found)


def test_the_guard_covers_the_german_terms_to_avoid():
    """#96: the server writes German too; the glossary's German words to avoid are guarded like the English ones."""
    avoided, _ = terms()
    assert {"anomalie", "kaputt", "defekt", "unbekannter fehler"} <= avoided
    assert re.search(plural("anomalie"), split("Abweichung · Anomalie erkannt").lower())


def test_the_guard_catches_an_avoided_term_in_an_identifier():
    avoided, _ = terms()
    assert "root cause" in avoided and re.search(r"\broot cause\b", split("rootCause_score"))
    assert not re.search(r"\bdown\b", split("downstream"))  # a word inside a larger word never counts


def test_the_guard_catches_an_avoided_term_in_its_plural():
    # Review T3: "false alarms" reached the report while the guard matched only "alarm".
    assert re.search(plural("alarm"), split("false_alarms_per_hour")) and re.search(plural("anomaly"), "anomalies")
    assert not re.search(plural("alarm"), "alarmist")
