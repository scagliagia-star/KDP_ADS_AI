"""Pannello di esportazione Excel della Panoramica (download nativo Streamlit). Il file viene generato solo al clic. Sola lettura."""
import ui_labels as U
from data_access import export as E
from data_access import xlsx


def panel(st, ctx, account):
    with st.expander(U.EXPORT_BUTTON, expanded=True):
        c = st.columns(2)
        scope = c[0].radio(U.EXPORT_SCOPE, list(U.EXPORT_SCOPES), format_func=U.EXPORT_SCOPES.get, key="export_scope", horizontal=True)
        mode = c[1].radio(U.EXPORT_MODE, list(U.EXPORT_MODES), format_func=U.EXPORT_MODES.get, key="export_mode", horizontal=True)
        repo, current = ctx.repo, (ctx.book["book_id"], ctx.marketplace, ctx.run["run_id"])
        st.download_button(U.EXPORT_BUTTON, data=lambda: E.build_xlsx(repo, scope, mode, current, account), file_name=E.file_name(repo, scope, mode, current),
                           mime=xlsx.MIME, on_click="ignore", key="export_download", type="primary")
        st.caption(U.EXPORT_NOTE)
