"""Find leads by generic public terms. Never supply project-specific text."""
import argparse
from datetime import date
import json
import re

from client import API, Client, FAILURES, reason
from fund import designation, label, normalize, plain
from scenarios import RULES


def search(term, client):
    term = " ".join(term.lower().split())
    if not re.fullmatch(r"[а-яё]{3,30}(?: [а-яё]{1,30}){0,4}", term):
        raise ValueError("Для поиска укажите до пяти общих русских слов без реквизитов проекта")
    variants = [term]
    leads = []
    if re.search(r"\bпандус", term):
        leads += ["ramp", "ramp_width", "landing"]
    if re.search(r"\bснег", term):
        leads.append("snow")
        if "снеговые нагрузки" not in variants:
            variants.append("снеговые нагрузки")
    if "воронк" in term and "водосточные воронки" not in variants:
        variants.append("водосточные воронки")
    hints = [dict(rule=n, code=RULES[n]["code"], clause=RULES[n]["clause"]) for n in leads]
    result = dict(checked=date.today().isoformat(), hints=hints, queries=[], hits=[], gaps=[],
                  scope="Подсказки расчётных сценариев и выборка совпадений по тексту. "
                        "Сверьте назначение, обозначение, редакцию и пункт отдельно.")
    seen = set()
    for word in variants:
        try:
            page = client.api("Search?take=20&skip=0", dict(content=word, isStrict=1, lastVersion=1,
                                                         sort={"title": "id", "order": "desc"}))
            batch = page["data"]
            if type(page["total"]) is not int or not isinstance(batch, list) or not (
                    0 <= len(batch) <= min(20, page["total"])):
                raise ValueError("Неполный ответ поиска")
            result["queries"].append(dict(text=word, total=page["total"], reviewed=len(batch)))
            if len(batch) < min(20, page["total"]):
                result["gaps"].append("Первая страница поиска неполна")
            for row in batch:
                doc = row["document"]
                kind = doc["kind"]["title"]
                if row["status"] != 40 or kind not in ("ГОСТ", "ГОСТ Р", "Свод правил"):
                    continue
                code = ("СП" if kind == "Свод правил" else kind) + " " + normalize(doc["number"])
                try:
                    designation(code)
                except ValueError:
                    continue
                rid = row["id"]
                if type(rid) is not int or rid <= 0 or rid in seen:
                    continue
                seen.add(rid)
                result["hits"].append(dict(code=code, title=plain(doc["title"])[:250],
                                           clause=label(row["content"]), url=API + "GetCardById/" + str(rid)))
        except FAILURES as exc:
            result["gaps"].append(reason(exc))
    if not result["hits"]:
        result["gaps"].append("Запись не подтверждена. Расширьте поиск через веб и сайты ведомств")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("term", help="только общедоступный термин, например пандус")
    parser.add_argument("--system-only", action="store_true")
    args = parser.parse_args()
    try:
        result = search(args.term, Client(system_only=args.system_only))
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 3 if result["gaps"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
