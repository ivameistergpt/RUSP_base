from datetime import date
from pathlib import Path
import ssl
import sys
import unittest
from unittest.mock import patch, MagicMock
from urllib.error import URLError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills" / "rusp-base" / "scripts"))
import client
import fund
from register import day, Registry, EXPECTED
from research import research
from topic import search

CODE = "СП 999.987654.2020"
PARENT = "/sp/details/" + "a" * 36
EVENT = "/sp/changesdetails/" + "b" * 36


def field(k, v):
    return '<span class="tracking-wider">' + k + '</span><p>' + v + '</p>'


def serial(s):
    return (date.fromisoformat(s) - date(1899, 12, 30)).days


def stubrow(rid=11, status=40, published="2025-03-10", ended=None, content="5.1.14 Учебный пример"):
    return dict(id=rid, status=status, publicationDate=serial(published),
                effectiveDate=serial("2024-01-01"), suspensionDate=serial(ended) if ended else None,
                content=content, version=1, document=dict(id=19, number="999.987654.2020",
                title="Учебный документ", kind=dict(title="Свод правил")))


class Source:
    requests = 0
    trust = "system"
    fail = False
    mismatch = False
    stale = False
    tampered = False
    partial = False
    repeated = False
    ambiguous = False

    def __init__(self):
        self.rows = [stubrow()]
        self.old = []
        self.visits = []

    def html(self, path):
        if self.fail:
            raise TimeoutError
        self.visits.append(path)
        if path.startswith("/sp?"):
            row = ('<tr><td><a href="' + PARENT + '">' + CODE +
                   '</a></td><td>Учебная карточка</td><td>0</td><td>Действует</td></tr>')
            if self.ambiguous:
                row += row.replace("a" * 36, "c" * 36)
            return "Стр. 1 из 1 • Всего: " + str(1 + self.ambiguous) + "<tbody>" + row + "</tbody>"
        header = 'data-tab-panel="bibliography"' + field("Обозначение", CODE)
        if path == PARENT:
            card = (header + field("Дата введения в действие", "2024-01-01") +
                    field("Номер приказа", "01") + field("Обозначение заменяющего в части",
                    "условное обозначение" if self.partial else "-") +
                    'animate-pulse"></span>Действует</span>data-tab-panel="changes"')
            return card if self.stale else card + 'href="' + EVENT + '"'
        if path != EVENT:
            raise AssertionError(path)
        return (header + 'href="' + (PARENT if not self.tampered else "other") + '"' +
                field("Номер изменения", "1") + field("Вид изменения", "текстовое") +
                field("Сведения о регистрации изменения", "01") +
                field("Дата введения изменения в действие", "10.03.2025"))

    def api(self, path, body=None):
        self.visits.append((path, body))
        if self.fail:
            raise URLError(ssl.SSLCertVerificationError())
        if path.startswith("GetSearchParams"):
            return dict(statuses=[dict(id=k, title=v) for k, v in EXPECTED.items()],
                        documents=[dict(number="999.987654.2020", id=19)])
        if path.startswith("Search?"):
            rows = self.rows if "documentid" in body else self.rows + self.old
            if self.repeated:
                rows = rows + rows
            return dict(total=len(rows), data=rows)
        rid = int(path.split("/")[-1])
        x = next(i for i in self.rows + self.old if i["id"] == rid)
        fields = dict(ID=rid, Status=dict(code=x["status"], label=EXPECTED[x["status"]]),
                      Content="ошибка" if self.mismatch else x["content"], Version=1,
                      PublicationDate=x["publicationDate"], SuspensionDate=x["suspensionDate"])
        return dict(tabs=[dict(fields=[dict(fieldPath=k, value=v) for k, v in fields.items()])])


class Sources(unittest.TestCase):
    def setUp(self):
        self.c = Source()

    def ask(self, on="2025-03-10", term="5.1.14"):
        return research(CODE, [term], on, client=self.c)

    def test_exact_live_shape(self):
        x = self.ask()
        self.assertEqual(x["gaps"], [])
        self.assertEqual(x["registry"][0]["candidate"], 11)
        self.assertNotIn("Учебный пример", str(x))
        self.assertEqual(x["applicability"], "unverified")
        self.assertEqual(x["fund"]["events"][0]["phase"], "by_date")

    def test_before_boundary_after(self):
        self.c.old = [stubrow(5, 50, "2024-10-12", "2025-03-09")]
        x = self.ask("2025-03-08")
        self.assertEqual(x["fund"]["events"][0]["phase"], "later")
        self.assertEqual(x["registry"][0]["candidate"], 5)
        self.assertIsNone(self.ask("2025-03-09")["registry"][0]["candidate"])
        self.assertEqual(self.ask()["registry"][0]["candidate"], 11)

    def test_archived_without_end(self):
        self.c.rows = [stubrow(status=50)]
        self.assertIsNone(self.ask()["registry"][0]["candidate"])

    def test_different_documents_and_indirect_mentions(self):
        self.c.rows[0]["document"]["kind"]["title"] = "ГОСТ"
        self.assertFalse(self.ask()["registry"][0]["entries"])
        self.c.rows = [stubrow(content="6.1.2 См. п. 5.1.14"), stubrow(12, content="5.1.140 Другое")]
        self.assertIsNone(self.ask()["registry"][0]["candidate"])

    def test_distinct_table(self):
        self.c.rows = [stubrow(content="Таблица 5.1 Пример")]
        self.assertIsNone(self.ask(term="5.1")["registry"][0]["candidate"])
        self.assertEqual(self.ask(term="табл. 5.1")["registry"][0]["candidate"], 11)

    def test_ambiguity(self):
        self.c.rows.append(stubrow(16))
        self.assertIsNone(self.ask()["registry"][0]["candidate"])
        self.c.ambiguous = True
        self.assertNotIn("card", self.ask()["fund"])

    def test_duplicates(self):
        self.c.repeated = True
        self.assertIsNone(self.ask()["registry"][0]["candidate"])

    def test_api_disagreement(self):
        self.c.mismatch = True
        self.assertIsNone(self.ask()["registry"][0]["candidate"])

    def test_partial_and_unlinked_change(self):
        self.c.partial = True
        x = self.ask()
        self.assertTrue(x["fund"]["card"]["relations"])
        self.assertTrue(x["gaps"])
        self.c.tampered = True
        self.assertFalse(self.ask()["fund"]["events"])

    def test_no_links_and_network_failure(self):
        self.c.stale = True
        self.assertTrue(self.ask()["gaps"])
        self.c.fail = True
        r = self.ask()
        self.assertTrue(r["fund"]["gaps"])
        self.assertTrue(r["registry"][0]["gaps"])
        self.assertIsNone(r["registry"][0]["candidate"])

    def test_topic_and_privacy(self):
        result = search("снеговая нагрузка", self.c)
        self.assertEqual(result["hints"][0]["rule"], "snow")
        self.assertEqual(len(result["queries"]), 2)
        self.assertEqual(search("пандус", self.c)["hints"][0]["rule"], "ramp")
        with self.assertRaises(ValueError):
            search("адрес 123, телефон +7", self.c)
        self.assertTrue(search("пандус", Source())["hits"])

    def test_strict_input(self):
        for s in ["ГОСТ", "ГОСТиницы", "СП 12?url=a", "ГОСТ 99-21/./"]:
            with self.assertRaises(ValueError):
                research(s, client=self.c)
        self.assertEqual(fund.designation("гостр 21.101–2020"), ("ГОСТ Р", "21.101-2020"))
        with self.assertRaises(ValueError):
            self.ask(term="5.1.14 и 5.2")
        with self.assertRaises(ValueError):
            self.ask("2025-13-01")
        self.assertEqual(self.c.visits, [])

    def test_no_future_or_unknown_dates(self):
        self.assertIsNone(self.ask("9999-12-31")["registry"][0]["candidate"])
        for n in (-1, 0, False, "2026", 100000):
            with self.assertRaises(ValueError):
                day(n)

    def test_no_redirect_or_foreign_targets(self):
        with self.assertRaises(ValueError):
            client.NoRedirect().redirect_request()
        for url in ("http://protect.gost.ru", "https://protect.gost.ru.example/test"):
            with self.assertRaises(ValueError):
                client.Client()._raw(None, url)

    def test_no_trust_downgrade(self):
        c = client.Client(system_only=True)
        with patch.object(c, "_raw", side_effect=URLError(ssl.SSLCertVerificationError())) as raw:
            with self.assertRaises(URLError):
                c.api("GetSearchParams")
            self.assertEqual(raw.call_count, 1)
        with self.assertRaises(ValueError):
            client.registry_context(ssl.DER_cert_to_PEM_cert(b"test"))

    def test_size_bound(self):
        op = MagicMock()
        url = client.FUND + "/sp"
        r = op.open.return_value.__enter__.return_value
        r.status = 200
        r.geturl.return_value = url
        r.read.return_value = b"too much"
        with self.assertRaises(ValueError):
            client.Client()._raw(op, url, limit=3)

    def test_registry_date_mismatch_and_document_id(self):
        real = self.c.api
        for field in ("EffectiveDate", "PlannedSuspensionDate", "Document.ID"):
            def api(path, body=None):
                out = real(path, body)
                if path.startswith("GetCardById"):
                    out["tabs"][0]["fields"].append(dict(fieldPath=field, value=serial("2025-03-15")))
                return out
            with patch.object(self.c, "api", side_effect=api):
                self.assertIsNone(self.ask()["registry"][0]["candidate"])
        self.c.rows[0]["document"]["id"] = 77
        self.assertIsNone(self.ask()["registry"][0]["candidate"])

    def test_history_without_listed_document(self):
        self.c.rows = []
        self.c.old = [stubrow(5, 50, "2024-10-12", "2025-03-09")]
        with patch.object(Registry, "ids", return_value=[]):
            x = Registry(self.c).lookup(CODE, "5.1.14", "2025-03-08", history=True)
        self.assertTrue(x["archive_search"])
        self.assertEqual(x["entries"][0]["id"], 5)
        self.assertTrue(x["gaps"])

    def test_prepublication_is_not_a_substitute_for_effective_date(self):
        self.c.old = [stubrow(5, 50, "2024-10-12", "2025-03-09")]
        self.c.rows[0].update(publicationDate=serial("2025-03-01"), effectiveDate=serial("2025-03-10"))
        self.assertEqual(self.ask("2025-03-08")["registry"][0]["candidate"], 5)

    def test_amendment_flags(self):
        page = self.c.html(EVENT).replace("текстовое", "Поправка") + field("Дата утверждения изменения", "2026-02-01")
        e = fund.event(page, EVENT, CODE, PARENT, "2025-03-10")
        self.assertIn("correction", e["flags"])
        self.assertIn("date_conflict", e["flags"])
        self.assertTrue(fund.LINK.search('href="/sp/changesdetails/' + "A" * 36 + '"'))
        e = fund.event(self.c.html(EVENT) + field("Содержание изменения к НД", "Отменён в части п. 5.1.14"),
                       EVENT, CODE, PARENT, "2025-03-10")
        self.assertIn("partial", e["flags"])

    def test_unexpected_partial_page_and_topic_variant(self):
        with patch.object(self.c, "api", return_value={"total": 5, "data": [stubrow()]}):
            r = search("воронки кровли", self.c)
        self.assertTrue(r["gaps"])
        self.assertIn("водосточные воронки", [x["text"] for x in r["queries"]])

    def test_published_after_start(self):
        page = self.c.html(EVENT) + field("Дата официального опубликования", "2025-03-20")
        for day, expected in (("2025-03-09", False), ("2025-03-10", True), ("2025-03-19", True),
                              ("2025-03-20", False)):
            ev = fund.event(page, EVENT, CODE, PARENT, day)
            self.assertTrue(ev["published_after_start"])
            self.assertEqual("publication_window" in ev["flags"], expected)
