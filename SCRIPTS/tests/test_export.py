"""Esportazione Excel della Panoramica: quattro fogli, corrispondenza con la pagina, isolamento account/marketplace/valuta, azioni manuali intatte, nessuna scrittura.
DB temporanei costruiti qui: mai il DB reale, mai books.json."""
import hashlib
import io
import os
import sqlite3
import sys
import tempfile
import unittest
import zipfile
from datetime import date
from pathlib import Path
from xml.etree import ElementTree as ET

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "DASHBOARD"))
sys.path.insert(0, str(ROOT / "SCRIPTS"))

from data_access import export as E  # noqa: E402
from data_access import xlsx  # noqa: E402
from data_access.context import load_context  # noqa: E402
from data_access.repository import Repo  # noqa: E402
from data_access.view import build_view  # noqa: E402
from kdp_ads import manual_actions as MA  # noqa: E402
from kdp_ads.db import connect  # noqa: E402
from kdp_ads.metrics import set_currency, sym  # noqa: E402

try:
    from streamlit.testing.v1 import AppTest
except ImportError:
    AppTest = None

NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
BOOK, A1, A2 = "B0EXPORT01", "acct-uno", "acct-due"


def _insert(conn, table, **values):
    conn.execute(f"INSERT INTO {table} ({','.join(values)}) VALUES ({','.join('?' * len(values))})", list(values.values()))


def _decision(conn, run_id, i, mp, account, campaign, target, **over):
    d = dict(decision_id=f"D-{run_id}-{i}", run_id=run_id, book_id=BOOK, marketplace=mp, campaign_id=campaign, campaign_name=f"nome {campaign}", campaign_type="PHRASE",
             amazon_account_id=account, amazon_account_name=f"Nome {account}" if account else None, amazon_campaign_id=f"amz-{campaign}", target=target,
             target_type="KEYWORD_TARGET", target_status="ENABLED", final_action="NO_ACTION", priority="P4", confidence="LOW", operationally_actionable=0,
             current_bid=1.0, tactical_window="RECENT_30D", tactical_period="2026-11-24__2026-12-23", tactical_clicks=2.0, tactical_orders=0.0, tactical_spend=1.0,
             tactical_sales=0.0, tactical_impressions_per_day=100.0, decision_rule="C0_NO_DOWN", reason="FINAL NO_ACTION [rule C0_NO_DOWN]", status="PROPOSED",
             manual_approval_required=1)
    d.update(over)
    _insert(conn, "decisions", **d)


def make_db(folder: Path) -> Path:
    db = folder / "kdp.db"
    conn = connect(db)
    _insert(conn, "books", book_id=BOOK, title="Libro di prova", marketplace="US", currency="USD", price=15.0, royalty_per_copy=5.0, break_even_acos=33.0, target_acos=35.0)
    for mp, cur, run_id in (("US", "USD", 1), ("UK", "GBP", 2)):
        _insert(conn, "book_marketplaces", book_id=BOOK, marketplace=mp, currency=cur, price=15.0, royalty_per_copy=5.0, break_even_acos=33.0, target_acos=35.0)
        _insert(conn, "decision_runs", run_id=run_id, book_id=BOOK, marketplace=mp, generated_at="2026-12-24T09:00:00", warnings_json="[]")
    down = dict(final_action="BID_DOWN_5_CANDIDATE", bid_change_pct=-5.0, operationally_actionable=1, priority="P1", confidence="HIGH", tactical_clicks=65.0,
                tactical_orders=10.0, tactical_spend=70.09, tactical_sales=149.9, tactical_acos=46.76, trend_state="CONFIRMED_DECLINE", trend_evidence="STRONG",
                trend_clicks=11.0, trend_orders=2.0, trend_spend=11.02, trend_sales=29.98, trend_acos=36.76, trend_period="2026-12-17__2026-12-23")
    _decision(conn, 1, 1, "US", A1, "FRASE", "=mystery books", **down)
    _decision(conn, 1, 2, "US", A1, "FRASE", "kw ferma")
    _decision(conn, 1, 3, "US", A2, "AUTO", "kw altro account", **down)
    _decision(conn, 2, 1, "UK", A1, "FRASE_UK", "kw inglese", **down)
    for target, when in (("=mystery books", "2026-12-25T10:00:00"), ("kw ferma", "2026-12-01T10:00:00")):
        MA.record(conn, book_id=BOOK, marketplace="US", action_type="PAUSE", account_id=A1, campaign_id="FRASE", amazon_campaign_id="amz-FRASE", target=target,
                  executed_at=when, source_decision_id="D-1-2", source_run_id=1)
    MA.record(conn, book_id=BOOK, marketplace="UK", action_type="BID_DOWN", account_id=A1, campaign_id="FRASE_UK", amazon_campaign_id="amz-FRASE_UK", target="kw inglese",
              value_before=1.2, value_after=1.1, executed_at="2026-12-10T10:00:00")
    ctx = dict(book_id=BOOK, campaign_id="FRASE", marketplace="US", report_type="SEARCH_TERM", report_scope="DATE_RANGE", date_from="2026-09-25", date_to="2026-12-23",
               import_timestamp="2026-12-24T08:00:00", source_filename="90.csv", period_id="2026-09-25__2026-12-23")
    _insert(conn, "imports", import_id=1, snapshot_id="s1", file_path="90.csv", file_sha256="x", **ctx)
    _insert(conn, "search_term_rows", import_id=1, search_term="mystery books", target=None, clicks=10, orders=1, spend=5, sales=15, impressions=100, **ctx)
    conn.commit()
    conn.close()
    return db


def read_xlsx(data: bytes) -> dict:
    """{foglio: [ {colonna: valore} ]} leggendo l'XML prodotto."""
    z = zipfile.ZipFile(io.BytesIO(data))
    for name in z.namelist():
        ET.fromstring(z.read(name))                                   # tutto XML valido
    names = [s.get("name") for s in ET.fromstring(z.read("xl/workbook.xml")).find("m:sheets", NS)]
    out = {}
    for i, name in enumerate(names, 1):
        rows = []
        for row in ET.fromstring(z.read(f"xl/worksheets/sheet{i}.xml")).find("m:sheetData", NS):
            cells = {}
            for c in row:
                col = c.get("r").rstrip("0123456789")
                t = c.find("m:is/m:t", NS)
                cells[col] = t.text if t is not None else float(c.find("m:v", NS).text)
            rows.append(cells)
        head = rows[0]
        out[name] = [{title: r.get(col) for col, title in head.items()} for r in rows[1:]]
    return out


class XlsxTests(unittest.TestCase):
    def test_formulas_stay_text_illegal_characters_removed_and_long_text_truncated(self):
        data = xlsx.workbook([("Uno", [("A", 10), ("B", 10)], [["=1+1", 2.5], ["a\x00<b>&", "y" * 40000]])])
        sheet = read_xlsx(data)["Uno"]
        self.assertEqual((sheet[0]["A"], sheet[0]["B"], sheet[1]["A"]), ("=1+1", 2.5, "a<b>&"))
        self.assertLessEqual(len(sheet[1]["B"]), xlsx.MAX_CELL)
        self.assertNotIn(b"<f>", zipfile.ZipFile(io.BytesIO(data)).read("xl/worksheets/sheet1.xml"))
        self.assertEqual((xlsx.column_name(0), xlsx.column_name(25), xlsx.column_name(26)), ("A", "Z", "AA"))


class ExportTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = make_db(Path(self.tmp.name))
        self.repo = Repo(self.db, root=ROOT)
        self.books_hash = self._hash(ROOT / "CONFIG" / "books.json")

    def tearDown(self):
        self.tmp.cleanup()

    @staticmethod
    def _hash(p):
        return hashlib.sha256(p.read_bytes()).hexdigest()

    def export(self, scope=E.SCOPE_BOOK, mode=E.MODE_FULL, mp="US", account="ALL"):
        run = self.repo.decision_runs(BOOK, mp)[0]["run_id"]
        return read_xlsx(E.build_xlsx(self.repo, scope, mode, (BOOK, mp, run), account))

    def test_four_sheets_and_every_decision_of_the_run_exactly_once(self):
        x = self.export()
        self.assertEqual(list(x), [E.SHEET_TODAY, E.SHEET_MANUAL, E.SHEET_DATA, E.SHEET_ISSUES])
        ids = [r["ID decisione"] for r in x[E.SHEET_TODAY] if r["ID decisione"]]
        self.assertEqual(sorted(ids), ["D-1-1", "D-1-2", "D-1-3"])
        self.assertEqual(len(x[E.SHEET_DATA]), 3)

    def test_long_phrase_negative_is_reported_in_dashboard_warnings_and_anomalies(self):
        conn = connect(self.db)
        MA.record(conn, book_id=BOOK, marketplace="US", action_type="ADD_NEGATIVE_PHRASE", account_id=A1, campaign_id="FRASE", amazon_campaign_id="amz-FRASE",
                  search_term="engraving pen for all materials", executed_at="2026-11-26T15:00:00")
        conn.commit()
        conn.close()
        ctx = load_context(self.repo, BOOK, 1, "US")
        ov = build_view(self.repo, ctx.book, "US", ctx.decisions, ctx.warnings, ctx.summary)["ov"]
        self.assertEqual([w["kind"] for w in ov["warnings"]], ["NEGATIVE_PHRASE_LIMIT"])
        issues = [r for r in self.export()[E.SHEET_ISSUES] if r["Categoria"] == "Negativa a frase oltre il limite Amazon"]
        self.assertEqual(len(issues), 1)
        self.assertIn("engraving pen for all materials", issues[0]["Dettaglio"])

    def test_todo_rows_match_the_dashboard(self):
        ctx = load_context(self.repo, BOOK, 1, "US")
        set_currency(ctx.book.get("currency"))                 # come fa la pagina (page_setup)
        ov = build_view(self.repo, ctx.book, "US", ctx.decisions, ctx.warnings, ctx.summary)["ov"]
        x = self.export(mode=E.MODE_TODO)
        rows = [r for r in x[E.SHEET_TODAY] if r["Sezione"] == "COSA FARE OGGI"]
        self.assertEqual([(r["Keyword / ASIN"], r["Azione consigliata"], r["Motivazione"]) for r in rows],
                         [(c["target"], c["headline"], c["reason"]) for c in ov["actions"]])
        for r, c in zip(rows, ov["actions"]):
            self.assertEqual((r["Bid attuale"], r["Bid suggerito"]), (c["bid"]["current"], c["bid"]["suggested"]))
        self.assertNotIn("D-1-2", [r["ID decisione"] for r in x[E.SHEET_TODAY]])

    def test_accounts_marketplaces_and_currencies_stay_separate(self):
        one = self.export(account=A2)
        for sheet in (E.SHEET_TODAY, E.SHEET_DATA):
            self.assertEqual({r["ID account"] for r in one[sheet]}, {A2})
        self.assertEqual(one[E.SHEET_MANUAL], [])
        uk = self.export(mp="UK")
        self.assertEqual({(r["Marketplace"], r["Valuta"]) for r in uk[E.SHEET_TODAY]}, {("UK", "GBP")})
        self.assertIn("£", uk[E.SHEET_TODAY][0]["Motivazione"] + uk[E.SHEET_MANUAL][0]["Conferma dal report"])
        both = self.export(scope=E.SCOPE_ALL)
        self.assertEqual({(r["Marketplace"], r["Valuta"], r["ID run decisionale"]) for r in both[E.SHEET_TODAY]}, {("US", "USD", 1.0), ("UK", "GBP", 2.0)})
        self.assertEqual({r["Marketplace"] for r in both[E.SHEET_MANUAL]}, {"US", "UK"})

    def test_manual_actions_are_reported_with_confirmation_and_source(self):
        x = self.export()
        rows = {r["Keyword / ASIN / termine"]: r for r in x[E.SHEET_MANUAL]}
        self.assertIn("IN ATTESA", rows["=mystery books"]["Conferma dal report"])
        self.assertIn("IL REPORT PIÙ RECENTE", rows["kw ferma"]["Conferma dal report"])
        self.assertEqual(rows["kw ferma"]["ID decisione originaria"], "D-1-2")
        self.assertTrue(any(r["Categoria"] == "Report diverso dall'azione manuale" for r in x[E.SHEET_ISSUES]))

    def test_unlinked_90d_is_distinguished_from_missing_data_and_trend_label_is_explained(self):
        x = self.export()
        avail = {r["Keyword / ASIN"]: r["Disponibilità contesto"] for r in x[E.SHEET_DATA]}
        self.assertTrue(avail["=mystery books"].startswith("NON COLLEGATO"), avail)
        self.assertTrue(avail["kw altro account"].startswith("90D mancante"), avail)
        cats = [r["Categoria"] for r in x[E.SHEET_ISSUES]]
        self.assertIn("Contesto 90D non collegato", cats)
        states = {r["Keyword / ASIN"]: r["Stato della tendenza"] for r in x[E.SHEET_DATA]}
        self.assertEqual(states["=mystery books"], "INEFFICIENZA ANCORA PRESENTE · TREND IN MIGLIORAMENTO")

    def test_no_database_write_no_new_files_and_currency_symbol_restored(self):
        def manual():
            c = sqlite3.connect(self.db.resolve().as_uri() + "?mode=ro", uri=True)
            try:
                return list(c.execute("SELECT * FROM manual_actions ORDER BY action_id"))
            finally:
                c.close()
        before, actions, files = self._hash(self.db), manual(), sorted(p.name for p in Path(self.tmp.name).iterdir())
        set_currency("EUR")
        symbol = sym()
        for scope in (E.SCOPE_BOOK, E.SCOPE_ALL):
            for mode in (E.MODE_FULL, E.MODE_TODO):
                self.export(scope, mode)
        self.assertEqual(sym(), symbol)
        self.assertEqual((self._hash(self.db), manual(), sorted(p.name for p in Path(self.tmp.name).iterdir())), (before, actions, files))
        self.assertEqual(self._hash(ROOT / "CONFIG" / "books.json"), self.books_hash)

    def test_file_is_built_only_on_click_also_from_another_thread(self):
        import threading
        from unittest import mock
        from components import export_ui
        st = mock.MagicMock()
        col = mock.MagicMock()
        col.radio.side_effect = ["BOOK", "FULL"]
        st.columns.return_value = [col, col]
        ctx = load_context(self.repo, BOOK, 1, "US")
        with mock.patch.object(E, "build_xlsx", wraps=E.build_xlsx) as built:
            export_ui.panel(st, ctx, "ALL")
            built.assert_not_called()
            out = []
            t = threading.Thread(target=lambda: out.append(st.download_button.call_args.kwargs["data"]()))
            t.start()
            t.join(60)
        self.assertEqual(list(read_xlsx(out[0])), [E.SHEET_TODAY, E.SHEET_MANUAL, E.SHEET_DATA, E.SHEET_ISSUES])

    def test_file_name_has_date_scope_and_run(self):
        day = date(2026, 12, 24)
        self.assertEqual(E.file_name(self.repo, E.SCOPE_BOOK, E.MODE_TODO, (BOOK, "US", 1), day), f"KDP_analisi_2026-12-24_{BOOK}_US_solo-azioni_run1.xlsx")
        self.assertEqual(E.file_name(self.repo, E.SCOPE_ALL, E.MODE_FULL, None, day), "KDP_analisi_2026-12-24_tutti-i-libri_completa_run1-2.xlsx")

    @unittest.skipIf(AppTest is None, "streamlit non installato")
    def test_overview_shows_export_panel_without_errors(self):
        old = os.environ.get("KDP_ADS_DB")
        os.environ["KDP_ADS_DB"] = str(self.db)
        try:
            at = AppTest.from_file(str(ROOT / "DASHBOARD" / "panoramica.py"), default_timeout=120).run()
            self.assertEqual(list(at.exception), [])
            self.assertEqual(len(at.get("download_button")), 1)
            self.assertEqual(at.get("download_button")[0].proto.label, "SCARICA ANALISI COMPLETA — EXCEL")
            at.radio(key="export_scope").set_value("ALL").run()
            self.assertEqual(list(at.exception), [])
        finally:
            if old is None:
                os.environ.pop("KDP_ADS_DB", None)
            else:
                os.environ["KDP_ADS_DB"] = old


if __name__ == "__main__":
    unittest.main()
