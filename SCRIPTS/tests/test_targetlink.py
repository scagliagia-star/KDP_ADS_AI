"""Collegamento del Search Term 90D SENZA colonna «Targeting» tramite «ID target», contesto 90D per target, riparazione dei dati gia' importati, etichetta di tendenza
e valuta UK. Workspace temporanei: mai il DB reale, mai books.json reale."""
import json
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "DASHBOARD"))
sys.path.insert(0, str(ROOT / "SCRIPTS"))
sys.path.insert(0, str(HERE))

import relink_targets
import test_global_reports as tg
import test_recent_escalation as tre
import ui_labels as U
from data_access import overview as O
from kdp_ads import targetlink as TL
from kdp_ads.db import connect
from kdp_ads.metrics import set_currency
from ops import global_import as GI

HEAD_90 = [h for h in tg.ST_HEAD if h != "Targeting"]            # export Amazon reale: c'e' «ID target», non «Targeting»
C_AUTO = tg.camp("888000111222333", "AUTO TWENTY WOMEN", "333", "twenty women")
AUTO_GROUP, T_ONLY90 = "close-match", "solo novanta giorni"


def files():
    out = tre.files(False, False)
    r30, r90 = tre.RANGE30, tre.RANGE90
    t30 = [tre.tgr(tre.C_TW, tre.T_TW1, "PHRASE", "3001", 40, 4, 36.0, 64.0, r30), tre.tgr(tre.C_TW, tre.T_TW2, "PHRASE", "3002", 40, 4, 36.0, 64.0, r30),
           tre.tgr(C_AUTO, AUTO_GROUP, "TARGETING_EXPRESSION_PREDEFINED", "4001", 20, 1, 10.0, 19.99, r30)]
    # il solo-90D compare nel Targeting 7D (l'ID e' noto) ma non ha nessuna finestra decisionale
    t7 = [tre.tgr(tre.C_TW, T_ONLY90, "PHRASE", "3999", 0, 0, 0.0, 0.0, tre.RANGE7)]
    s30 = [tre.strow(tre.C_TW, tre.T_TW1, tre.T_TW1, "PHRASE", "3001", 40, 4, 36.0, 64.0, r30), tre.strow(C_AUTO, "a query", AUTO_GROUP, "TARGETING_EXPRESSION_PREDEFINED", "4001", 20, 1, 10.0, 19.99, r30)]
    row = tre.strow
    s90 = [row(tre.C_TW, tre.T_TW1, "", "PHRASE", "3001", 100, 8, 80.0, 400.0, r90), row(tre.C_TW, "un altro termine", "", "PHRASE", "3001", 25, 1, 20.0, 19.99, r90),
           row(C_AUTO, "a query", "", "TARGETING_EXPRESSION_PREDEFINED", "4001", 30, 2, 15.0, 39.98, r90), row(C_AUTO, "b query", "", "TARGETING_EXPRESSION_PREDEFINED", "4001", 12, 0, 6.0, 0.0, r90),
           row(tre.C_TW, "termine nuovo", "", "PHRASE", "3999", 50, 0, 40.0, 0.0, r90),
           row(tre.C_TW, "target sconosciuto", "", "PHRASE", "9999", 7, 0, 5.0, 0.0, r90)]
    out.update({"TARGETING_30D": ("t30.csv", tre.targeting(r30, t30)), "TARGETING_7D": ("t7.csv", tre.targeting(tre.RANGE7, t7)),
                "SEARCH_TERM_30D": ("s30.csv", tg.csv_text(tg.ST_HEAD, s30)), "SEARCH_TERM_90D": ("s90.csv", tg.csv_text(HEAD_90, s90))})
    return out


class LinkedWorkspace(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = tg.WsBase()
        cls.base.setUp()
        cls.ws, cls.root = cls.base.ws, cls.base.root
        (cls.root / "CONFIG" / "books.json").write_text(json.dumps(tre.BOOKS), encoding="utf-8")
        cls.imp = GI.run_import(cls.ws, files(), None, recalc=False)
        assert cls.imp.ok, cls.imp.errors
        for cid in ("777000111222333", "888000111222333"):
            assert GI.associate(cls.ws, cid, tre.BOOK_TW, recalc=False).ok
        assert all(x["ok"] for x in GI.recalculate(cls.ws, {(tre.BOOK_TW, "US")}))

    @classmethod
    def tearDownClass(cls):
        cls.base.tearDown()

    def q(self, sql, *p):
        return self.base.q(sql, *p)

    def decisions(self, target):
        return self.q("SELECT * FROM decisions WHERE target=? AND run_id=(SELECT MAX(run_id) FROM decision_runs) AND final_action<>'NEGATIVE_CANDIDATE'", target)


class LinkTests(LinkedWorkspace):
    def test_rows_without_targeting_column_are_linked_by_target_id_and_originals_are_untouched(self):
        rows = self.q("SELECT search_term, target FROM search_term_rows WHERE date_from='2026-07-16' ORDER BY id")
        linked = {r["search_term"]: r["target"] for r in rows}
        self.assertEqual(linked, {tre.T_TW1: tre.T_TW1, "un altro termine": tre.T_TW1, "a query": AUTO_GROUP, "b query": AUTO_GROUP, "termine nuovo": T_ONLY90,
                                  "target sconosciuto": None})
        self.assertEqual(self.q("SELECT COUNT(*) n FROM global_report_rows WHERE row_date_from='2026-07-16' AND targeting IS NOT NULL")[0]["n"], 0)

    def test_90d_context_is_the_total_of_the_target_and_is_never_summed_with_30d(self):
        kw, = self.decisions(tre.T_TW1)
        self.assertEqual((kw["recent_window"], kw["recent_clicks"], kw["recent_orders"]), ("RECENT_90D", 125.0, 9.0))
        self.assertEqual((kw["tactical_clicks"], kw["tactical_orders"]), (40.0, 4.0))
        auto, = self.decisions(AUTO_GROUP)
        self.assertEqual((auto["recent_window"], auto["recent_clicks"], auto["recent_orders"]), ("RECENT_90D", 42.0, 2.0))
        self.assertEqual(auto["tactical_clicks"], 20.0)

    def test_90d_evidence_text_uses_the_aggregated_totals_not_a_single_row(self):
        for target, clicks, orders, spend in ((tre.T_TW1, 125, 9, "100.00"), (AUTO_GROUP, 42, 2, "21.00")):
            d, = self.decisions(target)
            ev = json.loads(d["recent_evidence"])
            self.assertEqual((ev["clicks"], ev["orders"]), (clicks, orders))
            self.assertIn(f"{orders} orders, {clicks} clicks, spend ${spend}", ev["reason"])

    def test_no_decision_is_created_from_90d_alone_and_unresolved_rows_are_reported(self):
        self.assertEqual(self.decisions("termine nuovo"), [])
        only90 = self.decisions(T_ONLY90)
        self.assertTrue(all(d["recent_window"] is None and d["final_action"] == "NO_ACTION" for d in only90), only90)
        self.assertEqual(self.q("SELECT COUNT(*) n FROM decisions WHERE COALESCE(target,'')=''")[0]["n"], 0)
        warns = self.q("SELECT warnings_json w FROM decision_runs ORDER BY run_id DESC LIMIT 1")[0]["w"]
        self.assertIn("TARGET_NON_COLLEGATO: 1 righe", warns)

    def test_identity_is_isolated_by_account_marketplace_campaign_ad_group_and_match_type(self):
        acct, campaign, ag = "amzn1.ads-account.g.x", "777000111222333", "7770001112223339"
        conn = connect(self.ws.db_path)
        try:
            idx = TL.TargetIndex(conn)
            self.assertEqual(idx.resolve(acct, "US", campaign, ag, "3001", "A frase"), (TL.RESOLVED, tre.T_TW1))
            for args in (("altro-account", "US", campaign, ag, "3001", "A frase"), (acct, "UK", campaign, ag, "3001", "A frase"), (acct, "US", "888000111222333", ag, "3001", "A frase"),
                         (acct, "US", campaign, "1", "3001", "A frase"), (acct, "US", campaign, ag, "3001", "Esatta")):
                self.assertEqual(idx.resolve(*args), (TL.NOT_FOUND, None), args)
            self.assertEqual(idx.resolve(acct, "US", campaign, ag, None, "A frase"), (TL.NO_ID, None))
        finally:
            conn.close()

    def test_two_different_texts_for_the_same_id_are_ambiguous_and_not_attributed(self):
        conn = connect(self.ws.db_path)
        try:
            conn.execute("UPDATE global_report_rows SET targeting='testo diverso' WHERE id=(SELECT MIN(id) FROM global_report_rows WHERE target_id='3001' AND targeting IS NOT NULL)")
            got = TL.TargetIndex(conn).resolve("amzn1.ads-account.g.x", "US", "777000111222333", "7770001112223339", "3001", "A frase")
            conn.rollback()
        finally:
            conn.close()
        self.assertEqual(got, (TL.AMBIGUOUS, None))


class RepairTests(LinkedWorkspace):
    """Stato «vecchio»: righe 90D smistate senza target (come nel DB importato prima della correzione)."""

    def test_dry_run_writes_nothing_apply_only_fills_target_and_is_idempotent(self):
        conn = connect(self.ws.db_path)
        with conn:
            conn.execute("UPDATE search_term_rows SET target=NULL WHERE date_from='2026-07-16'")
        conn.close()
        keep = ("global_report_rows", "global_report_imports", "imports", "target_rows", "campaign_book_mapping", "decisions", "manual_actions")
        snapshot = lambda: {t: self.q(f"SELECT * FROM {t}") for t in keep}                        # noqa: E731
        before, st_before = snapshot(), self.q("SELECT * FROM search_term_rows ORDER BY id")
        raw = self.ws.db_path.read_bytes()
        self.assertEqual(relink_targets.main(["--root", str(self.root)]), 0)
        self.assertEqual(self.ws.db_path.read_bytes(), raw)

        conn = connect(self.ws.db_path)
        rep = TL.relink(conn, apply=True)
        again = TL.relink(conn, apply=True)
        conn.close()
        self.assertEqual((rep["rows"], rep[TL.RESOLVED], rep[TL.NOT_FOUND], rep[TL.AMBIGUOUS]), (6, 5, 1, 0))
        self.assertEqual(again[TL.RESOLVED], 0)
        self.assertEqual(snapshot(), before)                                                      # nulla di storico cambia
        after = self.q("SELECT * FROM search_term_rows ORDER BY id")
        self.assertEqual(len(after), len(st_before))
        self.assertEqual({k for a, b in zip(st_before, after) for k in a if a[k] != b[k]}, {"target"})


class LabelAndCurrencyTests(unittest.TestCase):
    D = {"trend_state": "CONFIRMED_DECLINE", "trend_acos": 36.8, "tactical_acos": 46.8}

    def test_improving_7d_still_above_target_is_not_called_a_worsening(self):
        self.assertEqual(U.label_trend("CONFIRMED_DECLINE", "STRONG", self.D), "INEFFICIENZA ANCORA PRESENTE · TREND IN MIGLIORAMENTO")
        worse = {**self.D, "trend_acos": 60.0}
        self.assertEqual(U.label_trend("CONFIRMED_DECLINE", "STRONG", worse), "PEGGIORAMENTO CONFERMATO")
        self.assertEqual(U.label_trend("CONFIRMED_DECLINE", "STRONG", {**self.D, "trend_acos": None}), "PEGGIORAMENTO CONFERMATO")
        self.assertNotIn("PEGGIORAMENTO", U.trend_wording(self.D, "PEGGIORAMENTO CONFERMATO: 30D sopra l'obiettivo"))

    def test_money_in_sentences_uses_the_marketplace_currency_without_conversion(self):
        try:
            set_currency("GBP")
            self.assertEqual(O.it_money(12.5), "£12,50")
            set_currency("USD")
            self.assertEqual(O.it_money(12.5), "$12,50")
        finally:
            set_currency(None)


if __name__ == "__main__":
    unittest.main()
