"""Stato operativo COERENTE fra Panoramica, «Tutte le decisioni» ed Excel: una modifica EXECUTED non torna come nuova azione; una raccomandazione diversa resta da fare.
DB temporanei: mai il DB reale, mai books.json."""
import hashlib
import os
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "DASHBOARD"))
sys.path.insert(0, str(ROOT / "SCRIPTS"))
sys.path.insert(0, str(HERE))

import test_export as tx  # noqa: E402
from data_access import export as E  # noqa: E402
from data_access.context import load_context  # noqa: E402
from data_access.repository import Repo  # noqa: E402
from data_access.view import build_view, with_operational_state  # noqa: E402
from kdp_ads import manual_actions as MA  # noqa: E402
from kdp_ads.db import connect  # noqa: E402

try:
    from streamlit.testing.v1 import AppTest
except ImportError:
    AppTest = None

BOOK, A1 = tx.BOOK, tx.A1
NEG, NEG_OTHER = "pen for metal and glass work", "free pen"

# target (o termine) -> stato atteso ovunque
EXPECTED = {"offerta gia abbassata": "DONE", "offerta abbassata diversa": "NEW_AFTER", "offerta gia alzata": "DONE", "poi messa in pausa": "DONE",
            "pausa gia fatta": "DONE", "pausa smentita dal report": "TODO", "riattivato": "DONE", NEG: "DONE", NEG_OTHER: "TODO",
            "mai toccato": "TODO", "solo da guardare": "NOT_ACTIONABLE"}
LABEL = {"TODO": "DA FARE", "NEW_AFTER": "NUOVA AZIONE DOPO MODIFICA PRECEDENTE", "DONE": "GIÀ ESEGUITA", "NOT_ACTIONABLE": "NON AZIONABILE ORA"}


def make_db(folder: Path) -> Path:
    db = folder / "kdp.db"
    conn = connect(db)
    tx._insert(conn, "books", book_id=BOOK, title="Libro di prova", marketplace="US", currency="USD", price=15.0, royalty_per_copy=5.0, break_even_acos=33.0, target_acos=35.0)
    tx._insert(conn, "book_marketplaces", book_id=BOOK, marketplace="US", currency="USD", price=15.0, royalty_per_copy=5.0, break_even_acos=33.0, target_acos=35.0)
    tx._insert(conn, "decision_runs", run_id=1, book_id=BOOK, marketplace="US", generated_at="2026-12-24T09:00:00", warnings_json="[]")

    def action(final, **over):
        return dict(final_action=final, operationally_actionable=1, priority="P2", confidence="HIGH", **over)

    down, up, pause = action("BID_DOWN_5_CANDIDATE", bid_change_pct=-5.0), action("BID_UP_5_CANDIDATE", bid_change_pct=5.0), action("PAUSE_CANDIDATE")
    specs = [("offerta gia abbassata", down), ("offerta abbassata diversa", down), ("offerta gia alzata", up), ("poi messa in pausa", down), ("pausa gia fatta", pause),
             ("pausa smentita dal report", pause), ("riattivato", action("REACTIVATE_CANDIDATE", target_status="PAUSED")), ("mai toccato", down), ("solo da guardare", {})]
    for i, (target, over) in enumerate(specs, 1):
        tx._decision(conn, 1, i, "US", A1, "FRASE", target, **over)
    for i, term in ((20, NEG), (21, NEG_OTHER)):
        tx._decision(conn, 1, i, "US", A1, "FRASE", "pen", search_term=term, **action("NEGATIVE_CANDIDATE"))

    def done(kind, target=None, term=None, value_after=None, when="2026-12-25T10:00:00", campaign="FRASE"):
        MA.record(conn, book_id=BOOK, marketplace="US", action_type=kind, account_id=A1, campaign_id=campaign, amazon_campaign_id=f"amz-{campaign}", target=target,
                  search_term=term, value_before=1.0 if value_after is not None else None, value_after=value_after, executed_at=when)

    done("BID_DOWN", "offerta gia abbassata", value_after=0.95)
    done("BID_DOWN", "offerta abbassata diversa", value_after=0.80)          # oggi il suggerimento e' 0,95: e' una nuova azione legittima
    done("BID_UP", "offerta gia alzata", value_after=1.05)
    done("PAUSE", "poi messa in pausa")
    done("PAUSE", "pausa gia fatta")
    done("PAUSE", "pausa smentita dal report", when="2026-12-01T10:00:00")     # il report al 23/12 la mostra ancora attiva: torna da fare
    done("REACTIVATE", "riattivato")
    done("ADD_NEGATIVE_PHRASE", term=NEG)
    done("ADD_NEGATIVE_EXACT", term=NEG_OTHER, campaign="ALTRA")               # altra campagna: non copre questa raccomandazione
    conn.commit()
    conn.close()
    return db


def subject(d: dict) -> str:
    return d.get("search_term") or d["target"]


class OperationalStateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.db = make_db(Path(cls.tmp.name))
        cls.repo = Repo(cls.db, root=ROOT)
        cls.before = hashlib.sha256(cls.db.read_bytes()).hexdigest()
        cls.ctx = load_context(cls.repo, BOOK, 1, "US")
        cls.executed = cls.repo.manual_actions(BOOK, "US")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def tearDown(self):
        self.assertEqual(hashlib.sha256(self.db.read_bytes()).hexdigest(), self.before)      # nessuna vista scrive: registro e decisioni intatti

    def test_shared_rule_and_panoramica_agree(self):
        states = {subject(d): d["operational_state"] for d in with_operational_state(self.ctx.decisions, self.executed)}
        self.assertEqual(states, EXPECTED)
        ov = build_view(self.repo, self.ctx.book, "US", self.ctx.decisions, self.ctx.warnings, self.ctx.summary)["ov"]
        by_state = lambda cards: {subject(c["decision"]) for c in cards}                                      # noqa: E731
        self.assertEqual(by_state(ov["actions_todo"]), {k for k, v in EXPECTED.items() if v == "TODO"})
        self.assertEqual(by_state(ov["actions_new_after"]), {k for k, v in EXPECTED.items() if v == "NEW_AFTER"})
        done = {subject(x["item"]["decision"]) for x in ov["done"] if x["source"] == "DECISION"}
        self.assertEqual(done, {k for k, v in EXPECTED.items() if v == "DONE"})

    def test_excel_shows_the_same_state_as_the_dashboard(self):
        sheets = tx.read_xlsx(E.build_xlsx(self.repo, E.SCOPE_BOOK, E.MODE_FULL, (BOOK, "US", 1), "ALL"))
        ids = {d["decision_id"]: subject(d) for d in self.ctx.decisions}
        data = {ids[r["ID decisione"]]: r["Stato operativo"] for r in sheets[E.SHEET_DATA]}
        self.assertEqual(data, {k: LABEL[v] for k, v in EXPECTED.items()})
        today = {ids[r["ID decisione"]]: r["Sezione"] for r in sheets[E.SHEET_TODAY] if r["ID decisione"]}
        for name, state in EXPECTED.items():
            self.assertEqual(today[name] == "COSA FARE OGGI", state in ("TODO", "NEW_AFTER"), (name, today[name]))
            self.assertEqual(today[name] == "GIÀ ESEGUITO", state == "DONE", (name, today[name]))

    @unittest.skipIf(AppTest is None, "streamlit non disponibile")
    def test_all_decisions_page_shows_the_same_state_and_filter(self):
        old = os.environ.get("KDP_ADS_DB")
        os.environ["KDP_ADS_DB"] = str(self.db)
        try:
            at = AppTest.from_file(str(ROOT / "DASHBOARD" / "pages" / "2_Tutte_le_decisioni.py"), default_timeout=120).run()
            self.assertEqual(list(at.exception), [])
            table = at.dataframe[0].value
            self.assertEqual(sorted(table["Stato operativo"]), sorted(LABEL[v] for v in EXPECTED.values()))
            open_count = sum(v in ("TODO", "NEW_AFTER") for v in EXPECTED.values())
            self.assertEqual(list(table["Azionabile ora"]).count("SÌ"), open_count)
            html = " ".join(str(m.value) for m in at.markdown)
            self.assertEqual(html.count(">AZIONABILE ORA<"), sum(v == "TODO" for v in EXPECTED.values()))
            self.assertEqual(html.count(">GIÀ ESEGUITA<"), sum(v == "DONE" for v in EXPECTED.values()))
            next(s for s in at.selectbox if s.label == "Azionabile ora").set_value("true").run()
            self.assertEqual(len(at.dataframe[0].value), open_count)
        finally:
            if old is None:
                os.environ.pop("KDP_ADS_DB", None)
            else:
                os.environ["KDP_ADS_DB"] = old


if __name__ == "__main__":
    unittest.main()
