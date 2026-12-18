"""Read the public standard card and its linked changes without storing source pages."""
import html
import re
from urllib.parse import quote

from client import FUND, FAILURES, reason
from project_date import parsed_date

CODE = re.compile(r"(СП|ГОСТ Р|ГОСТ) ([0-9]{1,8}(?:\.[0-9]{1,8}){0,6}(?:-[0-9]{2,4})?)")
LINK = re.compile(r'href="(/(?:sp|gost)/changesdetails/[a-fA-F0-9-]{36})"')
LABEL = re.compile(r'^(?:(?:таблица|табл\.)\s+)?(?:[А-Я]\.)?[0-9]+(?:\.[0-9]+)*(?=\.?\s|$)', re.I)
FIELD = re.compile(r'<span[^>]*tracking-wider[^>]*>([^<]*)</span>\s*<p[^>]*>(.*?)</p>', re.S)
RELATIONS = ("Обозначение заменяемого(ых)", "Обозначение заменяющего",
             "Обозначение заменяемого в части", "Обозначение заменяющего в части",
             "Отменен в части", "На территории РФ пользоваться", "Дата введения в действие(примечание)")


def plain(s):
    s = html.unescape(re.sub(r"<[^>]*>", " ", s)).replace("\ufeff", "")
    return " ".join(re.sub(r"[\x00-\x08\x0b-\x1f\x7f\u202a-\u202e\u2066-\u2069]", "", s).split())


def normalize(s):
    s = " ".join(s.upper().split())
    s = re.sub(r"[‐‑–—−]", "-", s)
    return re.sub(r"^(СП|ГОСТ ?Р|ГОСТ) *(?=[0-9])", lambda m: m[1].replace("ГОСТР", "ГОСТ Р") + " ", s)


def designation(s):
    m = CODE.fullmatch(normalize(s))
    if not m:
        raise ValueError("Укажите обозначение, например СП 59.13330.2020 или ГОСТ Р 21.101-2020")
    return m.groups()


def label(text):
    m = LABEL.match(plain(text))
    if m:
        return re.sub(r"^ТАБЛ(?:ИЦА|\.)\s+", "таблица ", m[0].upper())


def clause(s):
    s = " ".join(s.split())
    if not LABEL.fullmatch(s) or len(s) > 40:
        raise ValueError("Укажите один номер пункта или таблицы")
    return label(s)


def iso(s):
    if s and re.fullmatch(r"[0-9]{2}\.[0-9]{2}\.[0-9]{4}", s):
        s = "-".join(reversed(s.split(".")))
    return parsed_date(s)


def fields(page, code):
    part = page.partition('data-tab-panel="bibliography"')[2].partition('data-tab-panel="viewer"')[0]
    result = {}
    for key, raw in FIELD.findall(part):
        value = plain(raw)
        value = None if value in ("", "-", "—") else value
        if key in result and result[key] != value:
            raise ValueError("Противоречивые поля карточки")
        result[key] = value
    if normalize(result.get("Обозначение") or "") != code:
        raise ValueError("Обозначение карточки не совпало")
    return result


def search_page(page, section, n):
    clean = re.sub(r"<!--.*?-->", "", page, flags=re.S)
    meta = re.search(r"Стр\.\s*(\d+)\s+из\s+(\d+)\s*•\s*Всего:\s*([\d \xa0]+)", clean)
    tables = re.findall(r"<tbody\b[^>]*>(.*?)</tbody>", clean, re.I | re.S)
    if not meta or int(meta[1]) != n or len(tables) != 1:
        raise ValueError("Не подтверждена выдача Росстандарта. Повторите поиск на сайте")
    rows = []
    for row in re.findall(r"<tr\b[^>]*>(.*?)</tr>", tables[0], re.S | re.I):
        cells = re.findall(r"<td\b[^>]*>(.*?)</td>", row, re.S | re.I)
        if len(cells) != 4:
            raise ValueError("Изменился формат поиска")
        links = re.findall(r'href="(/' + section + r'/details/[0-9a-fA-F-]{36})"', cells[0])
        code, title, _, raw = map(plain, cells)
        if len(links) != 1 or not title:
            raise ValueError("Невозможно однозначно выбрать карточку")
        rows.append(dict(code=normalize(code), title=title[:350], url=FUND + links[0],
                         status=re.sub(r"^[^А-Яа-яЁё]+", "", raw).replace("ё", "е")))
    return int(meta[2]), int("".join(meta[3].split())), rows


def event(page, url, code, parent, on):
    f = fields(page, code)
    if ('href="' + parent + '"' not in page or "Номер изменения" not in f
            or "Дата введения изменения в действие" not in f):
        raise ValueError("Не подтверждена связь изменения с документом")
    kind = f.get("Вид изменения") or "не указан"
    text = f.get("Содержание изменения к НД") or ""
    since = iso(f.get("Дата введения изменения в действие"))
    flags = [tag for tag, pattern in (
        ("partial", r"в части|частичн"), ("withdrawal", r"утрат|отмен|прекра"),
        ("resumed", r"восстан|возобнов"), ("shift", r"перено|продл|отсроч"),
        ("replacement", r"взамен|замен[аёеы]н|действует ГОСТ"))
             if re.search(pattern, kind + " " + text, re.I)]
    approved = iso(f.get("Дата утверждения изменения"))
    published = iso(f.get("Дата официального опубликования"))
    if since and approved and approved > since:
        flags.append("date_conflict")
    # A later publication is recorded separately. During the intervening
    # period only the underlying legal act can resolve applicability.
    delayed = bool(published and since and published > since)
    if delayed and since <= on < published:
        flags.append("publication_window")
    if (f.get("Дата утверждения изменения") and not approved or
            f.get("Дата официального опубликования") and not published):
        flags.append("invalid_date")
    if re.search(r"поправк|исправлен", kind, re.I):
        flags.append("correction")
    return dict(url=url, kind=kind, number=f.get("Номер изменения"), flags=flags,
                order=f.get("Сведения о регистрации изменения"), issue=f.get("Опубликован в"),
                approved=approved, published=published, published_after_start=delayed,
                mentioned_acts=sorted(set(re.findall(r"№\s*(\d+(?:-ст|/пр|-[а-я]+))\b", text, re.I))),
                since=since, phase=("unknown" if not since else "by_date" if since <= on else "later"))


def lookup(client, code, on):
    kind, number = designation(code)
    code = kind + " " + number
    section = "sp" if kind == "СП" else "gost"
    path = "/" + section + "?year=0&month=0&search=" + quote(number, safe="")
    gaps, choices, changes = [], [], []
    out = dict(search=FUND + path, candidates=choices, events=changes, gaps=gaps, notes=[])
    try:
        pages, total, rows = search_page(client.html(path), section, 1)
        if not 1 <= pages <= 3:
            raise ValueError("Слишком много совпадений. Уточните обозначение и год")
        for i in range(2, pages + 1):
            count, found, extra = search_page(client.html(path + "&page=" + str(i)), section, i)
            if (pages, total) != (count, found):
                raise ValueError("Выдача изменилась в ходе запроса")
            rows += extra
        if total != len(rows) or len({c["url"] for c in rows}) != total:
            raise ValueError("Неполная или неоднозначная выдача")
        choices.extend(c for c in rows if re.match(re.escape(code) + r"(?:[.-]|$)", c["code"]))
        exact = [x for x in choices if x["code"] == code]
        if len(exact) != 1:
            raise ValueError("Нет единственной точной редакции. Уточните обозначение и год")
        row = exact[0]
        parent = row["url"][len(FUND):]
        page = client.html(parent)
        f = fields(page, code)
        status = re.search(r'animate-pulse"></span>\s*([^<>]+)</span>', page)
        if not status or plain(status[1]).replace("ё", "е") != row["status"]:
            gaps.append("Статус на странице и в поиске требует сверки")
        since = iso(f.get("Дата введения в действие"))
        until = iso(f.get("Дата ограничения срока действия"))
        relations = {k: f[k] for k in RELATIONS if f.get(k)}
        out["card"] = dict(**row, since=since, until=until, relations=relations,
                           order=f.get("Номер приказа") or f.get("Приказ об утверждении"),
                           approved=iso(f.get("Дата приказа") or f.get("Дата утверждения") or f.get("Дата утверждении")))
        approved = out["card"]["approved"]
        if approved and since and approved > since:
            gaps.append("Утверждение после введения. Сверьте акт")
        if not since or since > on or (until and until <= on) or row["status"] != "Действует":
            gaps.append("Подтвердите период действия и историческую редакцию")
        if f.get("Дата ограничения срока действия") and not until:
            gaps.append("Не распознана дата ограничения")
        if any(k != RELATIONS[0] for k in relations):
            gaps.append("Проверьте границы замены, ограничения и примечания карточки")
        if not out["card"]["order"]:
            gaps.append("Найдите акт об утверждении")
        tab = page.partition('data-tab-panel="changes"')[2].partition('data-tab-panel="viewer"')[0]
        if not tab or "Обозначение заменяющего в части" not in f:
            raise ValueError("Раздел изменений или замен не подтверждён")
        links = list(dict.fromkeys(LINK.findall(tab)))
        raw_links = re.findall(r"""href\s*=\s*["']([^"']*changesdetails[^"']*)["']""", tab, re.I)
        if set(raw_links) != set(links):
            gaps.append("Не все ссылки изменений распознаны")
        if not links:
            gaps.append("В карточке не найдено ссылок. Наличие поправок требует отдельной сверки")
        if len(links) > 12 or any(not p.startswith("/" + section + "/") for p in links):
            gaps.append("Неполный обход ссылок на изменения")
        for p in links[:12]:
            try:
                ev = event(client.html(p), FUND + p, code, parent, on)
                changes.append(ev)
                if ev["published_after_start"]:
                    out["notes"].append("Опубликовано " + ev["published"] + ", в карточке начало " +
                                        ev["since"] + ". Сверьте акт " + ev["url"])
                if ev["flags"] or not ev["since"] or not ev["order"]:
                    gaps.append("Сверить содержание, основание и срок изменения " + ev["url"])
            except FAILURES as exc:
                gaps.append(FUND + p + " — " + reason(exc))
    except FAILURES as exc:
        gaps.append(reason(exc))
    return out
