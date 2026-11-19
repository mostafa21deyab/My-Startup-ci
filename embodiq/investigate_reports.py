"""Investigate's record view of one machine: late reports at their claimed time, and raw reports page by page.

Read-only over recorded evidence, reusing robot_store.late_reports. A late report is a robot report of held
(store-and-forward) metrics: its claimed time is the robot's unverified claim, so it is drawn at that claim on its
own lane and never fills or closes a gap (ADR 0002).
"""

from contextlib import closing
from pathlib import Path
from urllib.parse import urlencode

from .robot_store import late_reports
from .store import connect_readonly, has_table, instant

PAGE = 500  # raw reports per page; older ones are fetched with Load more
OPC_BASIS = "OPC UA source timestamp"
ROBOT_BASIS = "unverified publisher-asserted"
TABLES = {"opc_ua": "observations", "sparkplug": "sparkplug_reports"}


def raw_reports(path, machine, at, start, until, before=None):
    """One page of this machine's reports received in the window, newest first by receive time.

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
        where, args = ("source=? AND julianday(received_at) BETWEEN julianday(?) AND julianday(?)",
                       [machine["id"], start.isoformat(), until.isoformat()])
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
            late = {r["id"]: r["claimed_time"] for r in late_reports(path, limit=2000) if r["source"] == machine["id"]}
            page["reports"] = [_robot(db, row, late) for row in shown]
    if len(found) > PAGE:
        page["truncated"] = True
        page["more"] = "/api/investigate/reports?" + urlencode(
            {"machine": machine["id"], "at": at, "before": shown[-1]["id"]})
    return page


def _observation(row):
    code = row["status_code"]
    return {"id": row["id"], "source_kind": "opc_ua", "received_at": row["received_at"],
            "summary": f"{row['signal']} = {row['value_json']}", "claimed_time": row["source_timestamp"],
            "claimed_time_basis": OPC_BASIS,
            "quality": None if code is None else "Good" if code == 0 else f"0x{code:08X}",
            "late": False, "inspect": f"/api/observations/{row['id']}"}


def _robot(db, row, late):
    metrics = db.execute("SELECT name, alias, value_json FROM sparkplug_metrics WHERE report_id=? ORDER BY position",
                         (row["id"],)).fetchall()
    summary = ", ".join(f"{m['name'] if m['name'] is not None else '(alias %s)' % m['alias']} = {m['value_json']}"
                        for m in metrics)
    if not summary:
        summary = row["message_type"] or ("undecodable payload" if row["decode_status"] != "decoded" else "no metrics")
    return {"id": row["id"], "source_kind": "sparkplug", "received_at": row["received_at"], "summary": summary,
            "claimed_time": late.get(row["id"], row["publisher_asserted_time"]),
            "claimed_time_basis": ROBOT_BASIS, "quality": None, "late": row["id"] in late,
            "inspect": f"/api/robot-reports/{row['id']}"}


def late_lane(path, machine_id, start, until):
    """This machine's late reports whose claimed time falls in the window, by claimed time."""
    lane = []
    for report in late_reports(path, limit=2000):
        claimed = instant(report["claimed_time"])
        if report["source"] != machine_id or claimed is None or not start <= claimed <= until:
            continue
        lane.append({"id": report["id"], "claimed_time": report["claimed_time"],
                     "claimed_until": report["claimed_until"], "received_at": report["received_at"],
                     "label": "time not verified, arrived " + instant(report["received_at"]).strftime("%H:%M:%S"),
                     "inspect": report["inspect"]})
    return lane
