"""
Financial Market Intelligence Platform: Streamlit dashboard (Phase 5).

Run from the project root, with the virtual environment active:

    streamlit run app.py

Streamlit re-runs this whole script from top to bottom every time you change a
widget. That is why the data loaders are cached (dashboard/data.py) and why
the shared sidebar settings are stored in st.session_state.

This file only sets up the app: page config, the shared sidebar, and the list
of pages. Each page lives in pages/.
"""

import streamlit as st

from dashboard.ui import sidebar_settings

st.set_page_config(
    page_title="Market Intelligence",
    page_icon=":material/monitoring:",
    layout="wide",
)

pages = [
    st.Page("pages/home.py", title="Home", icon=":material/home:", default=True),
    st.Page("pages/stock_analysis.py", title="Stock analysis",
            icon=":material/candlestick_chart:"),
    st.Page("pages/risk_returns.py", title="Risk and returns", icon=":material/show_chart:"),
    st.Page("pages/compare.py", title="Compare stocks", icon=":material/compare_arrows:"),
    st.Page("pages/strategy_lab.py", title="Strategy lab", icon=":material/science:"),
]

navigation = st.navigation(pages)
sidebar_settings()
navigation.run()
