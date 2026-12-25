"""KDP Ads AI - Dashboard di Supporto alle Decisioni: PANORAMICA OPERATIVA ("cosa devo fare oggi su Amazon Ads?"). SOLA LETTURA.
Caricata da app.py tramite st.navigation (voce di menu "Panoramica"). Le sezioni e i KPI derivano dalle stesse collezioni
(data_access.overview.build_overview); le altre pagine restano disponibili per il dettaglio."""
import bootstrap  # noqa: F401  (percorsi)
import streamlit as st

import formatting as F
import ui_labels as U
from components import cards, export_ui, growth_ui, overview_ui, sidebar
from data_access import overview as O
from data_access.view import ALL_ACCOUNTS, account_names, build_view
from kdp_ads import growth as G


def main():
    ctx = cards.page_setup(st, U.APP_TITLE, lambda: sidebar.select_context(st))
    st.caption(U.APP_SUBTITLE)
    b, run, an = ctx.book, ctx.run, ctx.analysis
    n_new = ctx.repo.global_counts().get("UNASSIGNED", 0) if hasattr(ctx.repo, "global_counts") else 0
    if n_new:                                              # problema di configurazione dei dati, NON un'azione Ads: card separata dalle decisioni
        with st.container(border=True):
            st.markdown(f"⚠ **{n_new} {U.ASSOC_CARD}**")
            try:
                st.page_link("pages/14_Campagne_da_associare.py", label="ASSOCIA ORA")
            except Exception:
                st.caption("Apri «Campagne da associare» dal menu.")

    st.markdown(f"#### {b.get('title') or '(senza titolo)'} · `{b['book_id']}`")
    st.markdown(f"**Marketplace: {ctx.marketplace or F.ND} · {b.get('currency') or F.ND}**")
    st.caption(U.OV_INTRO + " Tutti i valori si riferiscono solo a questo marketplace.")
    c = st.columns(4)
    c[0].metric("ACOS obiettivo", F.pct(b.get("target_acos")))
    c[1].metric("ACOS di pareggio", F.pct(b.get("break_even_acos")))
    c[2].metric("Royalty per copia", F.money(b.get("royalty_per_copy")))
    c[3].metric("Prezzo libro", F.money(b.get("price")))
    c = st.columns(3)
    latest_run = ctx.runs[0]
    c[0].metric("Run di analisi (del run decisionale selezionato)", f"#{run.get('analysis_run_id')}" if an else F.ND,
                help=f"Run di analisi più recente del libro: #{ctx.latest_analysis['run_id']}" if ctx.latest_analysis else None)
    c[1].metric("Run decisionale", f"#{run['run_id']}" + (" (più recente)" if run["run_id"] == latest_run["run_id"] else " (storico)"))
    c[2].metric("Ultimo aggiornamento", U.label_datetime(run.get("generated_at")))
    if run["run_id"] != latest_run["run_id"]:
        st.warning(f"Stai guardando un run storico (#{run['run_id']}); l'ultimo è #{latest_run['run_id']}.")

    decisions = ctx.decisions
    names = account_names(decisions)
    present = {d.get("amazon_account_id") for d in decisions}
    pick = ALL_ACCOUNTS
    if len(present) >= 2 and any(present):                 # piu' account (o account + campagne legacy senza account): filtro esplicito, mai mescolati in silenzio
        st.divider()
        pick = st.selectbox(U.ACCOUNT_FILTER, [ALL_ACCOUNTS] + sorted((a for a in present if a), key=str) + ([None] if None in present else []), key=f"ov_account_{b['book_id']}_{ctx.marketplace}",
                            format_func=lambda a: U.ACCOUNT_ALL if a == ALL_ACCOUNTS else (U.ACCOUNT_UNKNOWN if a is None else f"{names.get(a) or 'Account senza nome'} · {a}"))
    view = build_view(ctx.repo, ctx.book, ctx.marketplace, decisions, ctx.warnings, ctx.summary, pick)
    ov, decisions, opp, warnings, executed = view["ov"], view["decisions"], view["opp"], view["warnings"], view["executed"]
    export_ui.panel(st, ctx, pick)
    growth = O.filter_growth(G.build_growth(decisions, (opp or {}).get("records", []), b, G.config(ctx.repo.rules()), warnings), b, executed)

    st.divider()
    st.header(U.OV_KPI_TITLE)
    overview_ui.kpis(st, ov)

    st.divider()
    overview_ui.today(st, ov, b)
    overview_ui.done_section(st, ov)
    st.divider()
    overview_ui.exact_section(st, ov)
    st.divider()
    overview_ui.negative_section(st, ov)
    overview_ui.conflicts_section(st, ov)
    overview_ui.promoted_section(st, ov)
    overview_ui.products_section(st, ov)
    st.divider()
    overview_ui.delivery_section(st, ov, b)
    st.divider()
    overview_ui.paused_section(st, ov)
    st.divider()
    overview_ui.monitor_section(st, ov)
    st.divider()
    overview_ui.good_section(st, ov)
    st.divider()
    growth_ui.guarda_anche(st, G.summary_lines(growth), growth["total"])
    st.divider()
    overview_ui.warnings_section(st, ov)
    st.divider()
    overview_ui.others_section(st, ov)
    overview_ui.rules_section(st, ov)
    st.caption("Per approfondire: Tutte le decisioni · Target in pausa · Campagne · Erogazione · Confronto tra campagne · Opportunità Search Term (menu a sinistra).")


main()
