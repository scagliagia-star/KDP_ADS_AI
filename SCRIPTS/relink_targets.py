"""Collega al target le righe Search Term 90D gia' smistate senza colonna «Targeting», usando l'«ID target», poi ricalcola i libri coinvolti.

  python SCRIPTS/relink_targets.py --root <cartella progetto>            PIANO: DB aperto in sola lettura, nessuna scrittura
  python SCRIPTS/relink_targets.py --root <cartella progetto> --apply    backup del DB, collegamento, ricalcolo

Solo dati locali: nessuna rete, nessuna azione su Amazon Ads."""
import argparse
import sqlite3
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / "DASHBOARD"), str(HERE)]

from kdp_ads import targetlink as TL  # noqa: E402
from kdp_ads.db import connect  # noqa: E402
from ops import global_import as GI, workspace  # noqa: E402
from ops.backup import backup_db  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", required=True, help="cartella con DATABASE/ e CONFIG/")
    ap.add_argument("--apply", action="store_true", help="scrive (dopo un backup); senza, mostra solo il piano")
    a = ap.parse_args(argv)
    ws = workspace.from_root(a.root)
    if not ws.db_path.is_file():
        print(f"DB non trovato: {ws.db_path}")
        return 2
    if a.apply:
        print(f"Backup: {backup_db(ws, 'collega_target_90d')}")
        conn = connect(ws.db_path)
    else:
        conn = sqlite3.connect(f"{ws.db_path.resolve().as_uri()}?mode=ro", uri=True)
    try:
        rep = TL.relink(conn, apply=a.apply)
    finally:
        conn.close()
    print(f"DB: {ws.db_path}\nRighe Search Term 90D senza target: {rep['rows']}")
    print(f"  collegabili: {rep[TL.RESOLVED]} · ambigue: {rep[TL.AMBIGUOUS]} · target non disponibile: {rep[TL.NOT_FOUND]} · senza ID target: {rep[TL.NO_ID]}")
    for u in rep["unresolved"][:20]:
        print(f"  NON COLLEGATA riga {u['row_id']}: {u['state']} libro {u['book_id']} {u['marketplace']} campagna {u['campaign_id']} ID target {u['target_id']}")
    print("Libri da ricalcolare: " + (", ".join(f"{b} {m}" for b, m in sorted(rep["affected"])) or "nessuno"))
    if not a.apply:
        print("PIANO soltanto: nessuna modifica. Per applicare aggiungi --apply.")
        return 0
    results = GI.recalculate(ws, rep["affected"]) if rep["affected"] else []
    for r in results:
        print(f"  ricalcolo {r['book_id']} {r['marketplace']}: {r['message']}")
    return 0 if all(r["ok"] for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
