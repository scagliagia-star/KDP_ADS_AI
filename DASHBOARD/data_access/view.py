"""Collezioni della PANORAMICA per UN libro, UN marketplace e UN run decisionale. Unica composizione usata sia dalla pagina sia dall'esportazione Excel, così il file
non può divergere da ciò che si vede. SOLA LETTURA: nessun ricalcolo delle decisioni, nessuna scrittura."""
from kdp_ads import manual_actions as MA
from kdp_ads.metrics import sym

from . import overview as O
from .repository import RepoError, parse_delivery_detail

ALL_ACCOUNTS = "ALL"


def account_names(decisions) -> dict:
    return {d["amazon_account_id"]: d.get("amazon_account_name") for d in decisions if d.get("amazon_account_id") and d.get("amazon_account_name")}


def with_operational_state(decisions, executed, symbol="$") -> list:
    """Copie delle decisioni con `operational_state` (vedi overview.operational_state) e `operationally_actionable` = c'e' ancora qualcosa da fare.
    Solo per la visualizzazione: il DB e le decisioni di partenza non cambiano."""
    out = []
    for d in decisions:
        state = O.operational_state(d, executed, symbol)["state"]
        out.append({**d, "operational_state": state, "operationally_actionable": int(state in (O.OP_TODO, O.OP_NEW_AFTER))})
    return out


def build_view(repo, book, marketplace, decisions, warnings, summary, account=ALL_ACCOUNTS) -> dict:
    """`account`: ALL = tutti; None = campagne senza account; altrimenti l'ID dell'account Amazon Ads.
    Ritorna {ov, decisions, opp, warnings, executed, names}."""
    try:                                                   # opportunità Search Term: calcolate al volo, SOLA LETTURA
        opp = repo.search_term_opportunities(book, marketplace)
    except RepoError:
        opp = None
    names = account_names(decisions)
    if account != ALL_ACCOUNTS:
        decisions = [d for d in decisions if d.get("amazon_account_id") == account]
        if opp:
            opp = {**opp, "records": [r for r in opp["records"] if r.get("amazon_account_id") == account]}
    warnings = list(warnings)
    for w in (opp or {}).get("data_warnings", []):             # righe Search Term impossibili rilevate al volo (se il run non le aveva segnalate)
        body = w.replace("DATA_WARNING ", "", 1)
        if not any(body[:60] in (x.get("text") or "") for x in warnings):
            warnings.append({"origin": "opportunità Search Term", "campaign": None, "text": w, "kind": "DATA_WARNING", "severity": "n/d"})
    executed = repo.manual_actions(book["book_id"], marketplace) if hasattr(repo, "manual_actions") else []     # registro azioni manuali (sola lettura)
    for a in MA.long_phrase_negatives(executed):               # segnalazione: il registro storico resta com'e'
        if account != ALL_ACCOUNTS and (a.get("account_id") or None) != account:
            continue
        term = str(a.get("search_term"))
        warnings.append({"origin": "registro azioni manuali", "campaign": a.get("campaign_id"), "kind": "NEGATIVE_PHRASE_LIMIT", "severity": "n/d",
                         "text": f"Negativa a frase registrata il {str(a.get('executed_at') or '')[:10]} con {len(term.split())} parole «{term}»: Amazon ne accetta al massimo "
                                 f"{MA.NEG_PHRASE_MAX_WORDS}. Verifica in Amazon Ads che esista davvero; il registro non viene modificato."})
    ov = O.build_overview(decisions, book, summary, warnings, opp, parse_delivery_detail, sym(), names, executed)
    return {"ov": ov, "decisions": decisions, "opp": opp, "warnings": warnings, "executed": executed, "names": names}
