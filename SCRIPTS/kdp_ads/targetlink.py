"""Collegamento delle righe Search Term SENZA colonna «Targeting» (export Amazon 90D / 65D) al loro target, tramite «ID target».

L'identita' cercata e' (account, marketplace, ID campagna Amazon, ID gruppo annunci, ID target) + tipo di corrispondenza. Il testo del target si prende dalle
righe globali ORIGINALI dei report che hanno la colonna «Targeting» (Targeting 7D/30D/Lifetime, Search Term 7D/30D), anche di versioni sostituite: l'ID target di
Amazon non cambia significato. Se i testi trovati sono diversi la riga e' AMBIGUA e NON viene attribuita. Nessuna riga originale viene modificata."""
import json
from collections import defaultdict

from . import amazon as amz
from . import globalreport as G
from .snapshots import MEDIUM_CONTEXT_MAX_DAYS, MEDIUM_CONTEXT_MIN_DAYS

RESOLVED, AMBIGUOUS, NOT_FOUND, NO_ID = "RESOLVED", "AMBIGUOUS", "NOT_FOUND", "NO_TARGET_ID"
REPAIR_KIND = "TARGET_RELINK"


def match_label(match_type_raw) -> str:
    """Stessa etichetta che lo smistamento scrive nella colonna match_type delle righe del motore."""
    return G.MATCH_IT.get((match_type_raw or "").upper(), match_type_raw) or ""


class TargetIndex:
    """Testi di targeting noti per (account, marketplace, campagna, ID target); caricati una sola volta per campagna."""

    def __init__(self, conn):
        self.conn, self._cache = conn, {}

    def _campaign(self, account_id, marketplace, campaign_id) -> dict:
        key = (account_id or "", str(marketplace or "").upper(), str(campaign_id))
        if key not in self._cache:
            out = defaultdict(list)
            for ad_group, target_id, match_raw, targeting in self.conn.execute(
                    "SELECT DISTINCT r.ad_group_id, r.target_id, r.match_type_raw, r.targeting FROM global_report_rows r JOIN global_report_imports g ON g.gimport_id=r.gimport_id "
                    "WHERE r.amazon_campaign_id=? AND COALESCE(g.account_id,'')=? AND UPPER(g.marketplace)=? AND COALESCE(r.targeting,'')<>'' AND COALESCE(r.target_id,'')<>''",
                    (key[2], key[0], key[1])):
                out[target_id].append((ad_group or "", match_label(match_raw), targeting))
            self._cache[key] = out
        return self._cache[key]

    def resolve(self, account_id, marketplace, campaign_id, ad_group_id, target_id, match_type) -> tuple:
        """(esito, testo del target | None). `match_type` e' l'etichetta di match_label()."""
        if not target_id:
            return NO_ID, None
        cands = [c for c in self._campaign(account_id, marketplace, campaign_id).get(str(target_id), [])
                 if (not ad_group_id or not c[0] or c[0] == str(ad_group_id)) and c[1] == (match_type or "")]
        if not cands:
            return NOT_FOUND, None
        by_identity = {}
        for _ad_group, _match, targeting in cands:
            by_identity.setdefault(amz.target_identity(targeting), targeting)
        if len(by_identity) > 1:
            return AMBIGUOUS, None
        return RESOLVED, next(iter(by_identity.values()))


def relink(conn, apply: bool = False, now: str | None = None) -> dict:
    """Ripara le righe Search Term 90D GIA' smistate senza target (colonna `target` vuota); il 65D legacy non viene toccato. apply=False calcola soltanto il piano. Cambia SOLO `search_term_rows.target`
    (nessuna riga aggiunta o cancellata; report originali, import, decisioni, mapping e manual_actions non sono toccati). Idempotente. Dopo serve un ricalcolo."""
    from .globalstore import now_iso
    idx = TargetIndex(conn)
    rep = {"rows": 0, RESOLVED: 0, AMBIGUOUS: 0, NOT_FOUND: 0, NO_ID: 0, "affected": set(), "unresolved": [], "applied": bool(apply)}
    updates = []
    rows = conn.execute("SELECT id, book_id, marketplace, campaign_id, amazon_account_id, amazon_campaign_id, amazon_ad_group_id, amazon_target_id, match_type, period_id "
                        "FROM search_term_rows WHERE COALESCE(target,'')='' AND amazon_campaign_id IS NOT NULL "
                        "AND julianday(date_to) - julianday(date_from) + 1 BETWEEN ? AND ? ORDER BY id",
                        (MEDIUM_CONTEXT_MIN_DAYS, MEDIUM_CONTEXT_MAX_DAYS)).fetchall()
    for rid, book_id, mp, campaign, account, amz_cid, ad_group, target_id, match_type, period in rows:
        rep["rows"] += 1
        state, targeting = idx.resolve(account, mp, amz_cid, ad_group, target_id, match_type)
        rep[state] += 1
        if state == RESOLVED:
            updates.append((targeting, rid))
            rep["affected"].add((book_id, mp))
        else:
            rep["unresolved"].append({"row_id": rid, "state": state, "book_id": book_id, "marketplace": mp, "campaign_id": campaign, "target_id": target_id, "period_id": period})
    if apply and updates:
        with conn:
            conn.executemany("UPDATE search_term_rows SET target=? WHERE id=?", updates)
            conn.execute("INSERT INTO global_report_repairs (repaired_at, kind, details_json) VALUES (?,?,?)",
                         (now or now_iso(), REPAIR_KIND, json.dumps({"rows": len(updates), "row_ids": [r for _t, r in updates],
                                                                      "books": sorted(rep["affected"])}, ensure_ascii=False)))
    return rep
