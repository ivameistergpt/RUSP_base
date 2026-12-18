"""Read live evidence for any supported numeric designation. Does not certify a project."""
import argparse
from datetime import date
import json

from client import Client
from fund import clause, designation, lookup
from project_date import parsed_date
from register import Registry


def research(code, terms=(), on=None, *, preview=False, history=False, client=None, registry=None):
    today = date.today().isoformat()
    if on is None:
        on = today
    if not parsed_date(on):
        raise ValueError("Проверьте дату ГГГГ-ММ-ДД")
    code = " ".join(designation(code))
    terms = list(dict.fromkeys(clause(s) for s in terms))
    if len(terms) > 8:
        raise ValueError("Не более восьми пунктов в одном запросе")
    client = client or Client()
    registry = registry or Registry(client)
    fund = lookup(client, code, on)
    rows = [registry.lookup(code, t, on, preview, history) for t in terms]
    gaps = list(fund["gaps"])
    gaps.extend(r["clause"] + " — " + note for r in rows for note in r["gaps"])
    if on > today:
        gaps.append("Будущая дата. Нельзя подтвердить действие на неё")
        for r in rows:
            r["candidate"] = None
    if on < "2024-09-01":
        gaps.append("Сверить исторический режим и переходные положения")
    return dict(code=code, on=on, checked=today, fund=fund, registry=rows, gaps=gaps,
                trust=client.trust, requests_total=client.requests, applicability="unverified",
                scope="Поиск реквизитов. Отдельно прочитайте текст, акты, таблицы и исключения. "
                      "Поиск по номеру не подтверждает полноту изменений или архива.")


def show(r):
    print(r["code"], "· дата проекта", r["on"], "· проверено", r["checked"])
    print(r["scope"])
    f = r["fund"]
    print(f["search"])
    for row in f["candidates"]:
        print(row["code"], row["status"], row["title"], row["url"])
    if f.get("card"):
        c = f["card"]
        print("Приказ", c["order"], "от", c["approved"], "· введение", c["since"], "· ограничение", c["until"])
        for k, v in c["relations"].items():
            print(k, v)
    for note in f["notes"]:
        print("Даты ·", note)
    for e in f["events"]:
        print(e["kind"], e["number"], "·", e["order"] or e["issue"] or "уточнить акт",
              "· введение", e["since"], e["phase"], e["url"])
    for p in r["registry"]:
        print(p["clause"], "· реестр", p["index"], "· кандидат на дату", p["candidate"] or "не выбран")
        for e in p["entries"]:
            print(e["id"], e["status_label"], "· публикация", e["published"], "· действие", e["effective"],
                  "· прекращение", e["ended"], e["phase"], e["url"])
            if "fragment_untrusted" in e:
                print("Фрагмент источника", repr(e["fragment_untrusted"]))
    for s in r["gaps"]:
        print("Уточнить ·", s)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("code", help="СП, ГОСТ или ГОСТ Р с годом")
    parser.add_argument("--clause", action="append", default=[], help="номер пункта либо таблица 5.1")
    parser.add_argument("--on", help="дата проекта ГГГГ-ММ-ДД, по умолчанию сегодня только для поиска")
    parser.add_argument("--history", action="store_true", help="дополнительно искать архивные записи")
    parser.add_argument("--preview", action="store_true", help="показать начало записи, до 230 знаков")
    parser.add_argument("--system-only", action="store_true", help="только системные доверенные сертификаты")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    try:
        r = research(args.code, args.clause, args.on, history=args.history, preview=args.preview,
                     client=Client(system_only=args.system_only))
    except ValueError as exc:
        parser.error(str(exc))
    if args.json:
        print(json.dumps(r, ensure_ascii=False, indent=2))
    else:
        show(r)
    return 3 if r["gaps"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
