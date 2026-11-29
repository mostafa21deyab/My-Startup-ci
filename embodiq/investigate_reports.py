"""Investigate's record view of one machine: late reports at their claimed time, and raw reports page by page.

Read-only over recorded evidence, reusing robot_store.late_reports. A late report is a robot report of held
(store-and-forward) metrics: its claimed time is the robot's unverified claim, so it is drawn at that claim on its
own lane and never fills or closes a gap (ADR 0002). Every late mark drawn has a raw row, even when the report
arrived after the window. Late reports and raw reports are both read a page at a time; a cut list is a truncation
flag with a notice, never a gap.
"""

from contextlib import closing
from pathlib import Path
from urllib.parse import urlencode

from .robot_store import late_reports
from .store import connect_readonly, has_table, instant

PAGE = 500  # raw reports per page, and late reports read per machine; older ones are not shown
OPC_BASIS = "OPC UA source timestamp"
ROBOT_BASIS = "unverified publisher-asserted"
# What the page shows beside a claimed time.
CLAIMED_NOTES = {"opc_ua": "source", "sparkplug": ROBOT_BASIS, "late": "time not verified"}
TABLES = {"opc_ua": "observations", "sparkplug": "sparkplug_reports"}


def machine_late_reports(path, machine):
    """(this machine's newest PAGE late reports, the late-reports truncation flag and its notice)."""
    if machine["source_kind"] != "sparkplug":
        return [], {"limit": PAGE, "truncated": False, "notice": None}
    reports = late_reports(path, limit=PAGE + 1, source=machine["id"])
    truncated = len(reports) > PAGE
    if truncated:  # drop the oldest by record order, the one beyond the page
        oldest = min(report["id"] for report in reports)
        reports = [report for report in reports if report["id"] != oldest]
    notice = f"Showing newest {PAGE} late reports. Older late reports not shown." if truncated else None
    return reports, {"limit": PAGE, "truncated": truncated, "notice": notice}


def late_lane(late, start, until):
    """Late reports whose claimed time falls in the window, by claimed time."""
    lane = []
    for report in late:
        claimed = instant(report["claimed_time"])
        if claimed is None or not start <= claimed <= until:
            continue
        lane.append({"id": report["id"], "claimed_time": report["claimed_time"],
                     "claimed_until": report["claimed_until"], "received_at": report["received_at"],
                     "label": "time not verified, arrived " + instant(report["received_at"]).strftime("%H:%M:%S"),
                     "inspect": report["inspect"]})
    return lane


def raw_reports(path, machine, at, start, until, late, lane, before=None):
    """One page of this machine's reports received in the window, plus every late report on its lane wherever it
    was received, newest first by receive time.

    Received time (Embodiq's clock) and the claimed or source time stay in separate fields; robot times are the
    robot's unverified claim. A page cut short sets truncated and gives the Load more link for the next, older
    page: truncation is a flag, never a gap.
    """
    page = {"limit": PAGE, "reports": [], "truncated": False, "more": None}
    kind = machine["source_kind"]
    if not Path(path).exists():
        return page
    table = TABLES[kind]
    with closing(connect_readonly(path)) as db:
        db.execute("BEGIN")
        if not has_table(db, table):
            return page
        marked = [report["id"] for report in lane]
        where = ("source=? AND (julianday(received_at) BETWEEN julianday(?) AND julianday(?)"
                 f" OR id IN ({','.join('?' * len(marked)) or 'NULL'}))")
        args = [machine["id"], start.isoformat(), until.isoformat(), *marked]
        if before is not None:
            # Keyset paging in the same order: older by receive time, or as old and earlier recorded.
            older = f"(SELECT julianday(received_at) FROM {table} WHERE id=?)"
            where += f" AND (julianday(received_at) < {older} OR (julianday(received_at) = {older} AND id < ?))"
            args += [before, before, before]
        columns = ("id, signal, value_json, status_code, source_timestamp, received_at" if kind == "opc_ua" else
                   "id, message_type, decode_status, publisher_asserted_time, received_at")
        found = db.execute(f"SELECT {columns} FROM {table} WHERE {where} ORDER BY julianday(received_at) DESC, "
                           "id DESC LIMIT ?", (*args, PAGE + 1)).fetchall()
        shown = found[:PAGE]
        if kind == "opc_ua":
            page["reports"] = [_observation(row) for row in shown]
        else:
            claimed = {report["id"]: report["claimed_time"] for report in late}
            page["reports"] = [_robot(db, row, claimed) for row in shown]
    if len(found) > PAGE:
        page["truncated"] = True
        page["more"] = "/api/investigate/reports?" + urlencode(
            {"machine": machine["id"], "at": at, "before": shown[-1]["id"]})
    return page


def _observation(row):
    code = row["status_code"]
    return {"id": row["id"], "source_kind": "opc_ua", "received_at": row["received_at"],
            "summary": f"{row['signal']} = {row['value_json']}", "claimed_time": row["source_timestamp"],
            "claimed_time_basis": OPC_BASIS, "claimed_time_note": CLAIMED_NOTES["opc_ua"],
            "quality": None if code is None else "Good" if code == 0 else f"0x{code:08X}",
            "late": False, "inspect": f"/api/observations/{row['id']}"}


def _robot(db, row, claimed):
    metrics = db.execute("SELECT name, alias, value_json FROM sparkplug_metrics WHERE report_id=? ORDER BY position",
                         (row["id"],)).fetchall()
    summary = ", ".join(f"{m['name'] if m['name'] is not None else '(alias %s)' % m['alias']} = {m['value_json']}"
                        for m in metrics)
    if not summary:
        summary = row["message_type"] or ("undecodable payload" if row["decode_status"] != "decoded" else "no metrics")
    late = row["id"] in claimed
    return {"id": row["id"], "source_kind": "sparkplug", "received_at": row["received_at"], "summary": summary,
            "claimed_time": claimed.get(row["id"], row["publisher_asserted_time"]),
            "claimed_time_basis": ROBOT_BASIS, "claimed_time_note": CLAIMED_NOTES["late" if late else "sparkplug"],
            "quality": None, "late": late, "inspect": f"/api/robot-reports/{row['id']}"}
