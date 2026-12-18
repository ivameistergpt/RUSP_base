"""Read the public requirements register on demand. A matching record is evidence only."""
from datetime import date, timedelta
from hashlib import sha256
import re

from client import API, REGISTER, FAILURES, reason
from fund import designation, label, normalize, plain

EXPECTED = {40: "Включён", 50: "Архив недействующий", 60: "Недействующий исключен"}


def day(value):
    if value is None:
        return None
    if type(value) is not int or not 1 <= value < 80000:
        raise ValueError("Изменился формат даты в реестре")
    return (date(1899, 12, 30) + timedelta(days=value)).isoformat()


def phase(item, on):
    pub, start, stop, planned = (item[k] for k in ("published", "effective", "ended", "planned_end"))
    status = item["status"]
    if (not pub or not start or (stop and stop < max(start, pub)) or
            (status != 40 and not stop) or status not in EXPECTED):
        return "uncertain"
    if on < max(start, pub):
        return "before"
    if stop and on == stop:
        return "boundary"
    if stop and on > stop:
        return "ended"
    if planned and on >= planned:
        return "uncertain"
    return "candidate" if status == 40 else "historical_candidate"


def pages(client, term, doc_id=None):
    query = dict(content=term, isStrict=1, lastVersion=0, sort={"title": "id", "order": "desc"})
    if doc_id is not None:
        query["documentid"] = doc_id
    rows, seen, total = [], set(), None
    for _ in range(3):
        data = client.api(f"Search?take=50&skip={len(rows)}", query)
        if total is None:
            total = data["total"]
        batch = data["data"]
        if (type(total) is not int or total < 0 or data["total"] != total or
                not isinstance(batch, list) or len(batch) > 50 or len(rows) + len(batch) > total):
            raise ValueError("Не подтверждена структура выдачи реестра")
        for r in batch:
            if type(r["id"]) is not int or r["id"] <= 0 or r["id"] in seen:
                raise ValueError("Неоднозначные идентификаторы требований")
            seen.add(r["id"])
        rows.extend(batch)
        if len(rows) == total:
            return rows, True
        if not batch or total > 150:
            break
    return rows, False


def matching(rows, code, term):
    kind, number = designation(code)
    kind = "Свод правил" if kind == "СП" else kind
    return [r for r in rows if r["document"]["kind"]["title"] == kind
            and normalize(r["document"]["number"]) == number and label(r["content"]) == term]


def verify(client, row, on, preview):
    rid = row["id"]
    path = "GetCardById/" + str(rid)
    src = client.api(path)
    f = {}
    for tab in src["tabs"]:
        for attr in tab["fields"]:
            key, value = attr["fieldPath"], attr["value"]
            if key in f and value != f[key]:
                raise ValueError("Повтор поля в карточке требования")
            f[key] = value
    if any(f[k] != row[v] for k, v in (
            ("ID", "id"), ("Content", "content"), ("PublicationDate", "publicationDate"),
            ("SuspensionDate", "suspensionDate"), ("Version", "version"))) or (
            not row["version"] or f["Status"]["code"] != row["status"] or
            f["Status"]["label"] != EXPECTED[row["status"]]):
        raise ValueError("Выдача и карточка требования расходятся")
    for key, col in (("EffectiveDate", "effectiveDate"), ("PlannedSuspensionDate", "plannedSuspensionDate")):
        if key in f and f[key] != row.get(col):
            raise ValueError("Разные даты в выдаче и карточке требования")
    if "Document.ID" in f and f["Document.ID"] != row["document"]["id"]:
        raise ValueError("В карточке другой идентификатор документа")
    if "Document.Number" in f and normalize(f["Document.Number"]) != normalize(row["document"]["number"]):
        raise ValueError("В карточке другое обозначение документа")
    message = plain(row["content"])
    item = dict(id=rid, url=API + path, revision=row["version"], document_id=row["document"]["id"],
                document_title=plain(row["document"]["title"])[:350], status=row["status"],
                status_label=EXPECTED[row["status"]], published=day(row["publicationDate"]),
                effective=day(row["effectiveDate"]), ended=day(row["suspensionDate"]),
                planned_end=day(row.get("plannedSuspensionDate")),
                stages_count=len(f.get("LSCs") or []), object_types_count=len(f.get("TypeOKSes") or []),
                content_sha256=sha256(message.encode()).hexdigest())
    if preview:
        item["fragment_untrusted"] = message[:230] + ("…" if len(message) > 230 else "")
    item["phase"] = phase(item, on)
    return item


class Registry:
    def __init__(self, client):
        self.client = client
        self.numbers = None

    def ids(self, code):
        if self.numbers is None:
            params = self.client.api("GetSearchParams?isExtended=true")
            if {r["id"]: r["title"] for r in params["statuses"]} != EXPECTED:
                raise ValueError("Изменился словарь статусов реестра")
            found = {}
            for d in params["documents"]:
                key = d["id"]
                if type(key) is not int or key <= 0 or key in found:
                    raise ValueError("Неоднозначный документ в реестре")
                found[key] = normalize(d.get("number") or "")
            self.numbers = found
        return [i for i, n in self.numbers.items() if n == designation(code)[1]]

    def lookup(self, code, term, on, preview=False, history=False):
        items, gaps = [], []
        out = dict(index=REGISTER + "/ntdrequirement", clause=term, entries=items, gaps=gaps,
                   candidate=None, archive_search=False)
        try:
            docs = self.ids(code)
            if not docs:
                gaps.append("В списке реестра нет точного номера. Упоминание в другом СП не заменяет запись")
                if not history:
                    return out
            if len(docs) > 4:
                raise ValueError("Несколько документов с этим номером. Проверьте вид и год")
            found = {}
            for i in docs:
                rows, complete = pages(self.client, term, i)
                if not complete:
                    gaps.append("Выдача реестра ограничена. Уточните номер пункта")
                for row in matching(rows, code, term):
                    if row["document"]["id"] != i:
                        gaps.append("В выдаче другой идентификатор документа. Сопоставьте редакции")
                    if found.setdefault(row["id"], row) != row:
                        raise ValueError("Одна запись вернулась с разными реквизитами")
            # Some archived document IDs are not exposed by GetSearchParams.
            if history or (found and all(max(day(r["publicationDate"]) or "9999",
                                             day(r["effectiveDate"]) or "9999") > on
                                         for r in found.values())):
                out["archive_search"] = True
                try:
                    rows, complete = pages(self.client, term)
                    if not complete:
                        gaps.append("Поиск по архиву частичный. Проверьте историю вручную")
                    for row in matching(rows, code, term):
                        if found.setdefault(row["id"], row) != row:
                            raise ValueError("Сведения архива и текущего поиска расходятся")
                except FAILURES as exc:
                    gaps.append("Архив — " + reason(exc))
            if len(found) > 6:
                gaps.append("Более шести записей. Сопоставьте редакции вручную")
            for row in list(found.values())[:6]:
                try:
                    items.append(verify(self.client, row, on, preview))
                except FAILURES as exc:
                    gaps.append(API + "GetCardById/" + str(row["id"]) + " — " + reason(exc))
            available = [r for r in items if r["phase"] in ("candidate", "historical_candidate")]
            if not items:
                gaps.append("Собственная строка пункта или таблицы не подтверждена. Проверьте текст и приложения")
            elif any(r["phase"] in ("boundary", "uncertain") for r in items):
                gaps.append("Пограничная дата или неполный срок. Сверьте акт и историю записи")
            elif len(available) != 1:
                gaps.append("Нет единственной записи на выбранную дату")
            elif not gaps:
                out["candidate"] = available[0]["id"]
        except FAILURES as exc:
            gaps.append(reason(exc))
        return out
