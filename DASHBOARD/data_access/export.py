"""ESPORTAZIONE EXCEL dell'analisi. SOLA LETTURA: riproduce le decisioni SALVATE del run mostrato nella Panoramica (stessa composizione di data_access.view);
non ricalcola decisioni, non registra azioni, non importa nulla. Account, marketplace e valuta sono su ogni riga; gli importi non vengono mai sommati né convertiti.
Le opportunità Search Term (EXACT / negative / conflitti / prodotti) sono, come nella pagina, calcolate al volo dai dati attuali e sono marcate come tali."""
import re
from datetime import date

import ui_labels as U
from kdp_ads import manual_actions as MA
from kdp_ads import metrics
from kdp_ads.metrics import set_currency, sym
from kdp_ads.snapshots import days_inclusive, is_medium_context_days

from . import overview as O
from . import xlsx
from .context import load_context
from .view import ALL_ACCOUNTS, build_view

SCOPE_BOOK, SCOPE_ALL = "BOOK", "ALL"
MODE_TODO, MODE_FULL = "TODO", "FULL"
ON_THE_FLY = "calcolata al volo dai dati attuali (non legata a un run)"
SHEET_TODAY, SHEET_MANUAL, SHEET_DATA, SHEET_ISSUES = "COSA FARE OGGI", "AZIONI MANUALI", "DATI E TENDENZE", "ANOMALIE"

_ID = [("Account", 26), ("ID account", 40), ("Marketplace", 12), ("Valuta", 8), ("Libro", 34), ("ASIN / ID libro", 14), ("Campagna", 34), ("Campaign ID Amazon", 20),
       ("Campagna (ID interno)", 22)]
TODAY_COLUMNS = [("Sezione", 24), ("Stato della raccomandazione", 30), *_ID, ("Tipo target", 18), ("Keyword / ASIN", 34), ("Azione consigliata", 26), ("Priorità", 10),
                 ("Affidabilità", 13), ("Bid attuale", 11), ("Bid suggerito", 11), ("Variazione %", 11), ("Motivazione", 60), ("Motivazione completa", 90),
                 ("Clic", 8), ("Acquisti", 9), ("Spesa", 10), ("Vendite", 10), ("ACOS %", 9), ("ID decisione", 26), ("ID run decisionale", 18)]
MANUAL_COLUMNS = [("Azione effettuata", 30), ("Data esecuzione", 20), ("Offerta prima", 12), ("Offerta dopo", 12), *_ID, ("Keyword / ASIN / termine", 34),
                  ("Stato registrazione", 18), ("Conferma dal report", 60), ("Raccomandazione originaria", 30), ("Motivazione originaria", 60),
                  ("ID decisione originaria", 26), ("ID run originario", 16), ("Note", 30)]
_M = ("Clic", "Acquisti", "Spesa", "Vendite", "ACOS %")


def _metric_cols(prefix):
    return [(f"{m} {prefix}", 11) for m in _M]


DATA_COLUMNS = [*_ID, ("Tipo target", 18), ("Keyword / ASIN", 34), ("Azione consigliata", 26), ("Stato operativo", 34),
                *_metric_cols("7D"), ("Periodo 7D", 24), *_metric_cols("30D"), ("Periodo 30D", 24),
                ("Contesto usato", 24), *_metric_cols("contesto"), ("Periodo contesto", 24), ("Disponibilità contesto", 60),
                *_metric_cols("Lifetime"), ("Lifetime disponibile", 14), ("ACOS obiettivo %", 11), ("ACOS di pareggio %", 11),
                ("Stato della tendenza", 34), ("Evidenza 7D", 12), ("Motivazione della classificazione", 70), ("Regola", 30), ("ID decisione", 26), ("ID run decisionale", 18)]
ISSUE_COLUMNS = [("Categoria", 34), ("Marketplace", 12), ("Libro", 34), ("ASIN / ID libro", 14), ("Account", 40), ("Campagna", 28), ("Keyword / ASIN", 30), ("Dettaglio", 100)]


def _num(v):
    return None if v is None else float(v)


def _txt(text):
    return O.plain_text(U.label_reason(text)) if text else None


def _metrics(d, prefix):
    if d.get(f"{prefix}_clicks") is None:
        return [None] * 5
    return [_num(d.get(f"{prefix}_{k}")) for k in ("clicks", "orders", "spend", "sales", "acos")]


class _Book:
    """Contesto di un libro + marketplace + run da esportare."""

    def __init__(self, repo, ctx, view):
        self.repo, self.ctx, self.view = repo, ctx, view
        self.book, self.mp, self.run = ctx.book, ctx.marketplace, ctx.run
        self.title, self.book_id, self.currency = self.book.get("title") or "(senza titolo)", self.book["book_id"], self.book.get("currency")
        self.coverage = repo.snapshot_coverage(self.book_id, self.mp)
        self.by_campaign = {}
        for d in ctx.decisions:
            self.by_campaign.setdefault(d.get("campaign_id"), d)

    def identity(self, src: dict) -> list:
        """Colonne di identità da una decisione o da un record di opportunità (mai valori inventati)."""
        camp = self.by_campaign.get(src.get("campaign_id")) or {}
        acc = src.get("amazon_account_id") or src.get("account_id")
        return [self.view["names"].get(acc) or ("Account senza nome" if acc else U.ACCOUNT_UNKNOWN), acc, self.mp, self.currency, self.title, self.book_id,
                src.get("campaign_name") or camp.get("campaign_name"), src.get("amazon_campaign_id") or camp.get("amazon_campaign_id"), src.get("campaign_id")]


# ------------------------------------------------------------------ foglio 1
def _decision_row(b: _Book, section, state, card, d):
    bid = O.bid_info(d)
    action = card.get("headline") if card else None
    reason = (card or {}).get("reason") or O.short_reason(d, b.book)
    tm = (card or {}).get("target_manual")
    if tm:
        state = f"{state} · {tm['confirmation_text']}"
    return [section, state, *b.identity(d), U.label_target_type(d.get("target_type")), O.target_name(d), action or O.simple_action(d)["headline"], d.get("priority"),
            U.label_confidence(d.get("confidence")) if d.get("confidence") else None,
            _num(bid["current"]) if bid else _num(d.get("current_bid")), _num(bid["suggested"]) if bid else None, _num(bid["change_pct"]) if bid else None,
            reason, _txt(U.trend_wording(d, d.get("reason"))), *_metrics(d, "tactical"), d.get("decision_id"), b.run["run_id"]]


def _opp_row(b: _Book, section, state, item, action):
    r = item.get("record") or {}
    return [section, state, *b.identity(r), "ASIN" if item.get("kind") == "PRODUCT" else "Termine di ricerca", item.get("term") or item.get("asin"), action, None,
            U.label_confidence(item.get("confidence")) if item.get("confidence") else None, None, None, None, item.get("reason"),
            " ".join(x for x in (item.get("text"), item.get("hint")) if x) or item.get("reason"),
            _num(item.get("clicks")), _num(item.get("orders")), _num(item.get("spend")), _num(item.get("sales")), _num(item.get("acos")), None, ON_THE_FLY]


def today_rows(b: _Book, mode) -> tuple:
    """(righe, id delle decisioni esportate). FULL: ogni decisione del run compare una e una sola volta."""
    ov, rows, ids = b.view["ov"], [], set()
    by_id = {(d.get("decision_id") or d.get("pk")): d for d in b.view["decisions"]}

    def add(section, state, card, d=None):
        d = d if d is not None else card["decision"]
        ids.add(d.get("decision_id") or d.get("pk"))
        rows.append(_decision_row(b, section, state, card, d))

    for c in ov["actions_todo"]:
        add("COSA FARE OGGI", "DA FARE", c)
    for c in ov["actions_new_after"]:
        add("COSA FARE OGGI", O.NEW_AFTER_BADGE, c)
    for key, section, state, action in (("exact", "KEYWORD DA METTERE IN EXACT", "DA FARE", "METTI IN EXACT"),
                                        ("negatives", "NEGATIVE DA VALUTARE", "DA VALUTARE", None),
                                        ("conflicts", "CONFLITTI DA VERIFICARE", "DA VERIFICARE", "VERIFICA NEGATIVA")):
        for i in ov.get(key) or []:
            rows.append(_opp_row(b, section, state, i, action or i["badge"]))
    for i in ov["delivery"]:
        adv = i.get("advice")
        add("EROGAZIONE DA VERIFICARE", "DA VERIFICARE", {"headline": i["badge"], "reason": i["reason"] + (f" {adv['text']}" if adv else ""),
                                                           "target_manual": i.get("target_manual")}, i["decision"])
    if mode == MODE_TODO:
        return rows, ids
    for key, section, state in (("monitor", "DA MONITORARE", "MONITORA"), ("paused", "TARGET IN PAUSA", "GIÀ IN PAUSA"), ("good", "STA ANDANDO BENE", "NON TOCCARE")):
        for c in ov[key]:
            add(section, state, {"headline": c["badge"], "reason": c["reason"], "target_manual": c.get("target_manual")}, c["decision"])
    for i in ov["done"]:
        item = i["item"]
        if i["source"] == "DECISION":
            add("GIÀ ESEGUITO", O.DONE_BADGE, {**item, "reason": f"{item['reason']} · Eseguita: {i['executed_text']}"})
        else:
            rows.append(_opp_row(b, "GIÀ ESEGUITO", O.DONE_BADGE, item, item.get("badge")))
    for o in ov["others"]:
        add("ALTRE DECISIONI", "NESSUNA AZIONE RICHIESTA", None, o["decision"])
    for i in ov.get("promoted") or []:
        rows.append(_opp_row(b, "GIÀ PROMOSSE IN EXACT", "INFORMAZIONE", i, i["badge"]))
    for i in ov.get("products") or []:
        rows.append(_opp_row(b, "TARGET PRODOTTO DA VALUTARE", "INFORMAZIONE", i, i["badge"]))
    assert not (set(by_id) - ids), "decisioni del run assenti dall'esportazione"
    return rows, ids


# ------------------------------------------------------------------ foglio 2
def _matching_decision(b: _Book, a: dict):
    for d in b.ctx.decisions:
        if MA.matching([{**a, "status": "EXECUTED"}], account_id=d.get("amazon_account_id"), marketplace=b.mp, book_id=b.book_id, campaign_id=d.get("campaign_id"),
                       amazon_campaign_id=d.get("amazon_campaign_id"), target=d.get("target"), search_term=d.get("search_term")):
            return d
    return None


def superseded(a: dict, actions: list) -> bool:
    """Per offerta e stato conta solo l'ULTIMA modifica registrata sullo stesso soggetto (stessa regola del registro): le precedenti non vanno confrontate col report."""
    for family in (MA.BID_FAMILY, MA.STATE_FAMILY):
        if a.get("status") == "EXECUTED" and a["action_type"] in family:
            same = MA.matching(actions, account_id=a.get("account_id"), marketplace=a.get("marketplace"), book_id=a.get("book_id"), campaign_id=a.get("campaign_id"),
                               amazon_campaign_id=a.get("amazon_campaign_id"), target=a.get("target_identity"), family=family)
            return bool(same) and same[-1]["action_id"] != a["action_id"]
    return False


def confirmation(b: _Book, a: dict, d: dict | None) -> tuple:
    """(testo, è una differenza da segnalare). Nessuna conferma inventata: senza un dato del report si dichiara non verificabile."""
    if a.get("status") != "EXECUTED":
        return "registrazione annullata: non conta", False
    if a["action_type"] in MA.STATE_FAMILY:
        tm = O.target_manual_status(d, [a]) if d else None
        if not tm:
            return "non verificabile: target assente dal run esportato", False
        return f"{tm['confirmation_text']} ({tm['report_text']})", tm["state"] != "CONFIRMED"
    if a["action_type"] in MA.BID_FAMILY:
        if not d or d.get("current_bid") is None:
            return "non verificabile: offerta del target assente dal run esportato", False
        rdate = O.report_date(d)
        now = f"{sym()}{float(d['current_bid']):.2f}" + (f" (report al {rdate})" if rdate else "")
        if a.get("value_after") is not None and abs(float(d["current_bid"]) - float(a["value_after"])) < MA.BID_TOL:
            return f"l'offerta del report coincide: {now}", False
        if not rdate or rdate <= str(a.get("executed_at"))[:10]:
            return f"in attesa di un report successivo alla modifica; offerta nel run: {now}", True
        return f"l'offerta del report è diversa da quella registrata: {now}", True
    return "non verificabile automaticamente dai report", False


def _in_account(row, account):
    return account == ALL_ACCOUNTS or (row.get("account_id") or None) == account


def manual_rows(b: _Book, account) -> tuple:
    rows, diffs = [], []
    actions = b.repo.manual_actions(b.book_id, b.mp, status=None)
    for a in actions:
        if not _in_account(a, account):
            continue
        d = _matching_decision(b, a)
        src = b.repo.decision_by_id(a.get("source_decision_id"))
        text, differs = ("superata da una modifica successiva dello stesso tipo sullo stesso target", False) if superseded(a, actions) else confirmation(b, a, d)
        subject = (d or {}).get("target") or a.get("search_term") or a.get("target_identity")
        ident = b.identity({**(d or {}), "campaign_id": a.get("campaign_id"), "amazon_campaign_id": a.get("amazon_campaign_id"), "amazon_account_id": a.get("account_id") or None})
        rows.append([MA.ACTION_WORDS.get(a["action_type"], a["action_type"]), U.label_datetime(a.get("executed_at")), _num(a.get("value_before")), _num(a.get("value_after")),
                     *ident, subject, {"EXECUTED": "ESEGUITA", "UNDONE": "ANNULLATA", "INVALIDATED": "NON VALIDA"}.get(a.get("status"), a.get("status")), text,
                     O.simple_action(src)["headline"] if src else None, _txt(src.get("reason")) if src else None, a.get("source_decision_id"), a.get("source_run_id"), a.get("note")])
        if differs:
            diffs.append((a.get("campaign_id"), subject, f"{MA.describe(a, sym())}: {text}"))
    return rows, diffs


# ------------------------------------------------------------------ foglio 3
def _unlinked(b: _Book, campaign_id=None) -> list:
    """Snapshot di contesto (90D / 65D) con righe Search Term senza il target padre: importate ma non collegabili alle decisioni."""
    return [s for s in b.coverage if s["report_type"] == "SEARCH_TERM" and s["no_target"] and s["kind"] == "CONTEXT" and (campaign_id is None or s["campaign_id"] == campaign_id)]


def context_availability(b: _Book, d: dict) -> str:
    """Distingue: 90D disponibile, 90D mancante, righe 90D importate ma non collegate a un target."""
    if d.get("recent_clicks") is not None:
        if d.get("recent_window") and not is_medium_context_days(O.window_days(d.get("recent_window")) or 0):
            return "finestra di ripiego (non è il 90D): " + U.label_window(d.get("recent_window"))
        return "90D disponibile"
    mine = [s for s in b.coverage if s["report_type"] == "SEARCH_TERM" and s["campaign_id"] == d.get("campaign_id")
            and is_medium_context_days(days_inclusive(s["date_from"], s["date_to"]))]
    if not mine:
        return "90D mancante: nessun Search Term 90D importato per questa campagna"
    last = max(mine, key=lambda s: s["date_to"])
    period = f"{last['date_from']} → {last['date_to']}"
    if last["no_target"] == last["rows"]:
        return f"NON COLLEGATO: il 90D {period} è importato ({last['rows']} righe) ma nessuna riga è collegata a un target"
    extra = f"; {last['no_target']} righe della campagna non sono collegate a un target" if last["no_target"] else ""
    return f"90D importato ({period}): nessuna riga usata per questo target{extra}"


def data_rows(b: _Book, ids: set | None) -> list:
    rows = []
    for d in b.view["decisions"]:
        if ids is not None and (d.get("decision_id") or d.get("pk")) not in ids:
            continue
        trend = d.get("trend_state")
        m7 = [None] * 5 if d.get("trend_clicks") is None else [_num(d.get(f"trend_{k}")) for k in ("clicks", "orders", "spend", "sales", "acos")]
        rows.append([*b.identity(d), U.label_target_type(d.get("target_type")), O.target_name(d), O.simple_action(d)["headline"],
                     U.label_operational_state(O.operational_state(d, b.view["executed"], sym())["state"]),
                     *m7, d.get("trend_period"), *_metrics(d, "tactical"), d.get("tactical_period"),
                     U.label_window(d.get("recent_window")) if d.get("recent_window") else None, *_metrics(d, "recent"), d.get("recent_period"), context_availability(b, d),
                     *_metrics(d, "lifetime"), "sì" if d.get("lifetime_clicks") is not None else "no", _num(b.book.get("target_acos")), _num(b.book.get("break_even_acos")),
                     U.label_trend(trend, d.get("trend_evidence"), d) if trend else "nessun report 7D", U.TREND_EVIDENCE.get(d.get("trend_evidence")),
                     _txt(U.trend_wording(d, d.get("trend_note"))), d.get("decision_rule"), d.get("decision_id"), b.run["run_id"]])
    return rows


# ------------------------------------------------------------------ foglio 4
def _issue(b: _Book, category, detail, campaign=None, target=None, account=None):
    return [category, b.mp, b.title, b.book_id, account, campaign, target, detail]


def issue_rows(b: _Book, diffs: list) -> list:
    out = []
    newest_import = max((s["imported_at"] or "" for s in b.coverage), default="")
    if newest_import > str(b.run.get("generated_at") or ""):
        out.append(_issue(b, "Run non aggiornato", f"Ci sono import del {U.label_datetime(newest_import)}, successivi al run #{b.run['run_id']} del {U.label_datetime(b.run.get('generated_at'))}."))
    latest = {}
    for s in b.coverage:
        latest[s["kind"]] = max(latest.get(s["kind"], ""), s["date_to"] or "")
    newest = max(latest.values(), default="")
    for kind, name in (("SHORT", "7D"), ("TACTICAL", "30D"), ("CONTEXT", "90D / contesto")):
        if kind not in latest:
            out.append(_issue(b, "Snapshot mancante", f"Nessuno snapshot {name} importato."))
        elif latest[kind] < newest:
            out.append(_issue(b, "Snapshot non aggiornato", f"Ultimo {name} fino al {latest[kind]}, mentre altri report arrivano al {newest}."))
    if "LIFETIME" not in latest:
        out.append(_issue(b, "Snapshot mancante", "Nessuno snapshot Lifetime importato: colonne Lifetime vuote."))
    for cid in sorted({d.get("campaign_id") for d in b.view["decisions"]}, key=str):
        mine = max((s["date_to"] for s in b.coverage if s["campaign_id"] == cid and s["kind"] == "TACTICAL"), default=None)
        if latest.get("TACTICAL") and (mine or "") < latest["TACTICAL"]:
            out.append(_issue(b, "Snapshot non aggiornato", f"30D della campagna: {mine or 'assente'}; il libro arriva al {latest['TACTICAL']}.", campaign=cid))
    newest_bad = {}
    for s in _unlinked(b):
        if s["campaign_id"] not in newest_bad or s["date_to"] > newest_bad[s["campaign_id"]]["date_to"]:
            newest_bad[s["campaign_id"]] = s
    for cid, s in sorted(newest_bad.items(), key=lambda x: str(x[0])):
        out.append(_issue(b, "Contesto 90D non collegato", f"Search Term {s['window']} {s['date_from']} → {s['date_to']}: {s['no_target']} righe su {s['rows']} senza un target identificato. "
                          "I dati esistono ma non sono usati nelle decisioni.", campaign=cid))
    for w in b.view["warnings"]:
        category = "Negativa a frase oltre il limite Amazon" if w.get("kind") == "NEGATIVE_PHRASE_LIMIT" else "Dati incompleti / avviso"
        out.append(_issue(b, category, O.plain_text(w.get("text")), campaign=w.get("campaign")))
    for d in b.view["decisions"]:
        t = d.get("target")
        if t in (None, "", "None", "nan"):
            out.append(_issue(b, "Decisione senza target", f"{O.simple_action(d)['headline']}: riga del run senza keyword/ASIN (righe di report senza target).",
                              campaign=d.get("campaign_id"), account=d.get("amazon_account_id")))
        if d.get("final_action") in O.BID_ACTIONS and d.get("current_bid") is None:
            out.append(_issue(b, "Incongruenza", "Azione sull'offerta senza offerta attuale nota.", campaign=d.get("campaign_id"), target=O.target_name(d)))
    directions = {}
    for d in b.view["decisions"]:
        at = MA.DECISION_ACTION.get(d.get("final_action"))
        if at in ("BID_UP", "BID_DOWN", "PAUSE") and d.get("operationally_actionable") and d.get("target"):
            directions.setdefault(str(d["target"]).strip().lower(), {})[d.get("campaign_id")] = at
    for target, camps in sorted(directions.items()):
        if "BID_UP" in camps.values() and len(set(camps.values())) > 1:
            out.append(_issue(b, "Incongruenza", "Direzioni opposte fra campagne: " + ", ".join(f"{c}: {MA.ACTION_CHOICES[a]}" for c, a in sorted(camps.items(), key=str)), target=target))
    for cid, subject, text in diffs:
        out.append(_issue(b, "Report diverso dall'azione manuale", text, campaign=cid, target=subject))
    return out


def association_rows(repo) -> list:
    out = []
    for m in repo.association_problems():
        kind = "Campagna non associata" if m.get("status") == "UNASSIGNED" else "Conflitto di marketplace"
        detail = "Campagna dei report globali senza libro: non entra in nessuna decisione." if m.get("status") == "UNASSIGNED" else str(m.get("marketplace_conflict"))
        out.append([kind, m.get("marketplace"), None, m.get("book_id"), m.get("account_id"), f"{m.get('campaign_name_last_seen') or ''} · {m.get('amazon_campaign_id')}", None, detail])
    return out


# ------------------------------------------------------------------ composizione
def targets(repo, scope, current=None) -> tuple:
    """(contesti da esportare, [(libro, marketplace)] senza run). `current` = (book_id, marketplace, run_id) per il libro corrente."""
    if scope == SCOPE_BOOK:
        book_id, mp, run_id = current
        ctx = load_context(repo, book_id, run_id, mp)
        return ([ctx] if ctx.ok else []), ([] if ctx.ok else [(ctx.book, mp)])
    found, missing = [], []
    for book in repo.list_books():
        codes = [m["marketplace"] for m in repo.marketplaces(book["book_id"])] or [None]
        for mp in codes:
            if not repo.decision_runs(book["book_id"], mp):
                missing.append((book, mp))
                continue
            found.append(load_context(repo, book["book_id"], None, mp))
    return found, missing


def file_name(repo, scope, mode, current=None, today=None) -> str:
    """Data, ambito, tipo di analisi e versione del run."""
    today = today or date.today()
    if scope == SCOPE_BOOK:
        book_id, mp, run_id = current
        where, version = f"{book_id}_{mp or 'nd'}", f"run{run_id}"
    else:
        runs = [r["run_id"] for b in repo.list_books() for m in (repo.marketplaces(b["book_id"]) or [{"marketplace": None}])
                for r in repo.decision_runs(b["book_id"], m["marketplace"])[:1]]
        where, version = "tutti-i-libri", (f"run{min(runs)}-{max(runs)}" if runs else "run-nd")
    name = f"KDP_analisi_{today.isoformat()}_{where}_{'solo-azioni' if mode == MODE_TODO else 'completa'}_{version}"
    return re.sub(r"[^A-Za-z0-9._-]+", "-", name) + ".xlsx"


def build_sheets(repo, scope, mode, current=None, account=ALL_ACCOUNTS) -> list:
    """[(nome foglio, colonne, righe)]. `account` vale solo per il libro corrente (il filtro della Panoramica)."""
    today, manual, data, issues = [], [], [], []
    account = account if scope == SCOPE_BOOK else ALL_ACCOUNTS
    contexts, missing = targets(repo, scope, current)
    token = metrics._SYM.set(sym())
    try:
        for ctx in contexts:
            set_currency(ctx.book.get("currency"))                       # simbolo della valuta del marketplace, come nella pagina
            view = build_view(repo, ctx.book, ctx.marketplace, ctx.decisions, ctx.warnings, ctx.summary, account)
            b = _Book(repo, ctx, view)
            rows, ids = today_rows(b, mode)
            today += rows
            m_rows, diffs = manual_rows(b, account)
            manual += m_rows
            data += data_rows(b, ids if mode == MODE_TODO else None)
            issues += issue_rows(b, diffs)
            if view["opp"] is None:
                issues.append(_issue(b, "Dati incompleti / avviso", "Opportunità Search Term non calcolabili (dati o economia incompleti)."))
    finally:
        metrics._SYM.reset(token)
    for book, mp in missing:
        issues.append(["Nessun run decisionale", mp, (book or {}).get("title"), (book or {}).get("book_id"), None, None, None, "Libro non esportato: non esiste un run decisionale."])
    issues += association_rows(repo)
    return [(SHEET_TODAY, TODAY_COLUMNS, today), (SHEET_MANUAL, MANUAL_COLUMNS, manual), (SHEET_DATA, DATA_COLUMNS, data), (SHEET_ISSUES, ISSUE_COLUMNS, issues)]


def build_xlsx(repo, scope, mode, current=None, account=ALL_ACCOUNTS) -> bytes:
    return xlsx.workbook(build_sheets(repo, scope, mode, current, account))
