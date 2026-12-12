"""Streamlit entry point. The full interface (section 17) arrives in build step 9."""

import streamlit as st

st.set_page_config(page_title="Talent Market Scout", layout="centered")
st.title("Talent Market Scout")
st.caption("Hiring briefs built from real job postings.")
st.info('The web interface is not built yet. Run `python cli.py "Data Analyst, Bangalore"`.')
