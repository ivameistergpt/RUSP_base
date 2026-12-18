"""Cross-check SP MCP replies in memory. No calls, cache access or project data."""
import argparse
from datetime import date, datetime
import json
import re
import sys
from urllib.parse import urlsplit


def obj(v):
    return v if isinstance(v, dict) else {}


def dated(record):
    value = record.get("checked_at")
    if not isinstance(value, str):
        return False
    try:
        stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return stamp.tzinfo is not None and stamp <= datetime.now(stamp.tzinfo)
    except (ValueError, OverflowError):
        return False


def publisher_dates(pub):
    amendments = pub.get("amendments")
    if not isinstance(amendments, list):
        return False
    for event in amendments:
        files = obj(event).get("files")
        if not isinstance(files, list):
            return False
        for file in files:
            if any(obj(file).get(k) is not False for k in
                   ("effective_date_disagreement", "approval_date_disagreement")):
                return False
    return True


def review(code, on, number, answers, table=None):
    """Match an open document, dated status, numbered reading and optional HTML table."""
    a = obj(answers)
    doc, status, clause, grid = (obj(a.get(k)) for k in ("document", "status", "clause", "table"))
    issues = []

    def require(condition, reason):
        if not condition:
            issues.append(reason)

    try:
        valid_date = date.fromisoformat(on).isoformat() == on and on <= date.today().isoformat()
    except (ValueError, TypeError):
        valid_date = False
    require(valid_date and status.get("as_of") == on, "date")
    require(bool(code) and code == doc.get("code") == status.get("code") and
            status.get("territory") == "RU" and doc.get("change_number") is None, "designation")
    snapshot = doc.get("snapshot_id")
    require(bool(snapshot) and snapshot == status.get("snapshot_id"), "snapshot")
    p = obj(doc.get("provenance"))
    require(dated(p) and dated(status), "checked_at")
    try:
        uri = urlsplit(p.get("source_url") or "")
        valid_url = uri.scheme == "https" and uri.netloc in ("api.faufcc.ru", "meganorm.ru")
    except (ValueError, TypeError, AttributeError):
        valid_url = False
    require(valid_url and all(re.fullmatch("[a-f0-9]{64}", str(p.get(k))) for k in
                              ("sha256", "extraction_sha256")), "provenance")

    def same_source(item):
        other = obj(item.get("provenance"))
        keys = ("source_url", "sha256", "extraction_sha256")
        return all(p.get(k) and p[k] == other.get(k) for k in keys)

    kind = doc.get("text_status")
    require(kind == "extracted_html" or
            (kind == "extracted_pdf" and doc.get("identity_verified_from_cover") is True), "text")
    require(status.get("document_status") == "active" and
            status.get("verification") == "confirmed", "catalogue")
    require(status.get("text_revision_status") == "amendments_accounted_for", "edition")
    for key in ("missing_changes", "unknown_changes", "undated_changes", "other_changes",
                "conflicts", "unresolved", "source_errors"):
        require(status.get(key) == [], key)
    coverage = obj(status.get("source_coverage"))
    require(all(obj(coverage.get(k)).get("complete") is True for k in ("rosstandard", "gostinfo")),
            "coverage")
    require(isinstance(status.get("required_changes"), list), "changes")
    if str(code).startswith("СП "):
        pub = obj(status.get("publisher"))
        require(pub.get("complete") is True and pub.get("errors") == [] and
                pub.get("unmatched_files") == [], "publisher")
        require(publisher_dates(pub), "publisher_dates")
    found = clause.get("occurrences")
    require(same_source(clause) and bool(number) and clause.get("number") == number and
            clause.get("status") == "found" and isinstance(found, list) and len(found) == 1 and
            isinstance(obj(found[0]).get("text"), str) and found[0]["text"].strip(), "clause")
    visual = any("[изображение:" in str(obj(x).get("text", "")).casefold()
                 for x in found) if isinstance(found, list) else False
    if table is not None:
        rows = grid.get("rows")
        require(kind == "extracted_html" and same_source(grid) and bool(table) and
                grid.get("caption") == table and isinstance(rows, list) and bool(rows) and
                grid.get("row_offset") == 0 and grid.get("next_row_offset") is None and
                len(rows) == grid.get("total_rows"), "table")
        if isinstance(rows, list):
            cells = [cell for row in rows if isinstance(row, list) for cell in row]
            require(bool(cells) and all(isinstance(row, list) and row for row in rows)
                    and all(isinstance(obj(cell).get("text"), str) for cell in cells), "cells")
            visual = visual or any("[изображение:" in str(obj(cell).get("text")).casefold()
                                   for cell in cells)
    require(not visual, "visual_check")
    return dict(result="review" if issues else "candidate", issues=issues,
                applicability="unverified", compliance="not_established",
                scope="Сопоставление ответов SP MCP. Отдельно сверьте первоисточник, акты и реестр.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("code")
    parser.add_argument("--on", required=True)
    parser.add_argument("--clause", required=True)
    parser.add_argument("--table")
    args = parser.parse_args()
    try:
        answers = json.load(sys.stdin)
    except (ValueError, RecursionError):
        parser.error("Нужны ответы SP MCP в формате JSON")
    result = review(args.code, args.on, args.clause, answers, args.table)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
