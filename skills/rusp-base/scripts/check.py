"""Question-driven online evidence and deliberately separate preliminary calculations."""
import argparse
from datetime import date
from decimal import Decimal
import json
from pathlib import Path
import sys

from calculations import Inputs, checked_ramp, snow, scope, present
from client import Client
from project_date import choose
import provisions
import quality
from register import Registry
from research import research, show
from scenarios import RULES


def read_input(path):
    def pairs(items):
        result = {}
        for k, v in items:
            if any(0xD800 <= ord(c) <= 0xDFFF for c in k):
                raise ValueError("Некорректный символ в имени параметра")
            if k in result:
                raise ValueError("Повтор параметра " + k)
            result[k] = v
        return result

    def finite(s):
        x = Decimal(s)
        if not x.is_finite() or abs(x.adjusted()) > 80 or len(x.as_tuple().digits) > 24:
            raise ValueError("Проверьте точность и диапазон числа")
        return x

    if path == "-":
        raw = sys.stdin.buffer.read(65537)
    else:
        with Path(path).open("rb") as f:
            raw = f.read(65537)
    if len(raw) > 65536:
        raise ValueError("Ввод ограничен 64 КиБ")
    value = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=pairs, parse_float=finite, parse_constant=finite)
    try:
        json.dumps(value, ensure_ascii=False, default=str).encode("utf-8")
    except UnicodeEncodeError as exc:
        raise ValueError("Некорректный символ Unicode в исходных данных") from exc
    return value


def evidence(rule, on, client):
    groups = {rule["code"]: [rule["clause"]]}
    for code, term in rule["related"]:
        groups.setdefault(code, []).append(term)
    registry = Registry(client)
    return [research(code, terms, on, client=client, registry=registry) for code, terms in groups.items()]


def evaluate(data, *, offline=False, client=None):
    if not isinstance(data, dict) or not isinstance(data.get("rule"), str) or data["rule"] not in RULES:
        raise ValueError("Укажите поддерживаемый rule. Список доступен через --list")
    data = quality.standardize(data)
    name = data["rule"]
    rule = RULES[name]
    if data.get("code", rule["code"]) != rule["code"] or data.get("clause", rule["clause"]) != rule["clause"]:
        raise ValueError("Для этой редакции или пункта используйте отдельный поиск research.py")
    today = date.today().isoformat()
    dating = choose(data, today)
    on = dating["on"]
    if on:
        data["on"] = on
    primary = name in ("ramp", "snow")
    tech, needs = scope(data, name) if primary else provisions.scope(Inputs(data), rule)
    if name == "ramp" and tech != "outside":
        if not present(data.get("measurement")):
            needs.append("measurement — между какими точками стоит размер, по горизонтали или по наклону, без площадок")
        if data.get("total_m") is None:
            needs.append("total_mm — сумма наклонных длин без площадок. Для проверки уклона можно указать projection_mm")
        if type(data.get("uniform_slope")) is not bool:
            needs.append("uniform_slope — одинаковый ли уклон по всем маршам")
    gaps = list(dating["gaps"])
    if not present(data.get("project_basis")):
        gaps.append("Уточните применимое основание и требования задания")
    if rule["code"].startswith("СП 1.") and not present(data.get("fire_basis")):
        gaps.append("Уточните способ подтверждения пожарной безопасности и специальные условия")
    if not on:
        gaps.append("Укажите согласованную дату применения требований ГГГГ-ММ-ДД")
    elif on > today:
        gaps.append("Будущую редакцию пока подтвердить нельзя")
    elif on < rule["earliest"]:
        gaps.append("Нужна более ранняя редакция. Алгоритм на неё не рассчитан")
    warnings = quality.issues(data) if tech != "outside" else []
    if warnings:
        tech = "unknown"
        needs.extend(warnings)
    comparison = dict(state="not_assessed", missing=[])
    if tech == "unknown":
        comparison = dict(state="insufficient", missing=list(needs))
    elif tech == "within" and on and rule["earliest"] <= on <= today:
        if primary:
            comparison = (checked_ramp if name == "ramp" else snow)(data)
        else:
            comparison = provisions.compare(name, Inputs(data))
        if comparison["state"] == "outside":
            tech = "outside"
            needs.append(comparison["branch"])
    results = []
    if offline:
        gaps.append("Поиск выключен. Есть только ориентировочная арифметика")
    elif data.get("country") != "RU" or tech == "outside" or not on:
        gaps.append("Сначала уточните территорию, область и дату проверки")
    else:
        results = evidence(rule, on, client or Client())
        for r in results:
            gaps.extend(r["code"] + " · " + s for s in r["gaps"])
        # Missing or superseded evidence precludes an automatic comparison.
        # Always read the acts, even when the sequence of numbers matches.
        fund = results[0]["fund"]
        numbers = [e["number"] or "" for e in fund["events"]
                   if e["phase"] == "by_date" and "correction" not in e.get("flags", ())]
        active = sorted(int(n) for n in numbers if n.isascii() and n.isdigit() and len(n) < 5)
        expected = list(range(1, int(rule["edition"].split("–")[-1]) + 1))
        if (not fund.get("card") or active != expected or len(active) != len(numbers)
                or any(r["fund"].get("gaps") for r in results)
                or any(not r.get("registry") or not r["registry"][0]["candidate"] for r in results)):
            gaps.append("Редакция или основной пункт требуют сверки. Сравнение приостановлено")
            comparison = dict(state="not_assessed", missing=comparison["missing"])
    if dating["gaps"] and comparison["state"] not in ("not_assessed", "insufficient"):
        comparison = dict(state="not_assessed", missing=comparison["missing"])
    missing = list(dict.fromkeys(needs + comparison["missing"] + gaps))
    return dict(rule=name, assumptions=rule, assessed=today, on=on, date_context=dating,
                training=quality.demo(data) or data.get("training") is True,
                technical_scope=tech, applicability="unverified", object_compliance="not_assessed",
                missing=missing, arithmetic_preview=comparison,
                geometry=quality.geometry(data) if tech != "outside" else None,
                sources=results, source_gaps=gaps,
                required_review="Сверить редакцию и акты, содержание пункта, область, таблицы, "
                                "примечания и исключения по первоисточникам на дату проекта. "
                                "Предварительный расчёт сам по себе не подтверждает соответствие.")


def report(r):
    rule = r["assumptions"]
    print("Учебный пример" if r["training"] else "Предварительная проверка")
    print(rule["code"], "·", rule["clause"], "·", rule["section"], "· на", r["on"])
    print("Область алгоритма", {"within": "подходит", "unknown": "уточнить", "outside": "вне сценария"}[r["technical_scope"]])
    print("Применимость требования не подтверждена. Соответствие объекта не оценено.")
    print(rule["limit"])
    if r["geometry"]:
        print("Уклон по геометрии %.4f ‰" % r["geometry"]["slope_permille"])
    print("Ориентировочная арифметика")
    print(json.dumps(r["arithmetic_preview"], ensure_ascii=False, indent=2, default=str))
    for src in r["sources"]:
        show(src)
    for x in r["missing"]:
        print("Уточнить ·", x)
    print(r["required_review"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", nargs="?", help="путь к JSON или - для stdin")
    parser.add_argument("--list", action="store_true", help="показать расчётные сценарии")
    parser.add_argument("--offline", action="store_true", help="только предварительный расчёт")
    parser.add_argument("--system-only", action="store_true", help="только системная цепочка сертификатов")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    if args.list:
        if args.json:
            print(json.dumps(RULES, ensure_ascii=False, indent=2))
        else:
            for name, rule in RULES.items():
                print(name, "·", rule["code"], rule["clause"], "·", rule["section"])
        return 0
    if not args.input:
        parser.error("Укажите JSON или --list")
    try:
        r = evaluate(read_input(args.input), offline=args.offline,
                     client=None if args.offline else Client(system_only=args.system_only))
    except (ValueError, TypeError, OSError, ArithmeticError, RecursionError) as exc:
        parser.error(str(exc))
    if args.json:
        print(json.dumps(r, ensure_ascii=False, indent=2, default=str))
    else:
        report(r)
    return 3 if r["missing"] or r["arithmetic_preview"]["state"] in (
        "outside", "ambiguous", "manual", "not_assessed", "insufficient") else 0


if __name__ == "__main__":
    raise SystemExit(main())
