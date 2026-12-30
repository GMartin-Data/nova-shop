"""The SLA page: uv run streamlit run dashboard/app.py, from the repository root.

Shows each indicator with its target and its state, then the last runs and the failures.
Reads data/etl_log.csv and the names in data/backups/ at each page load, nothing else;
NOVASHOP_DATA_DIR changes the folder. Good when: six indicators, no red error box.
"""

from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo

import streamlit as st
from sli import Etat, Indicator, failures, indicators, read_journal, runs

# State -> icon and color of its badge: never the color alone.
BADGES: dict[Etat, tuple[str, Literal["green", "red", "gray"]]] = {
    "tenu": (":material/check_circle:", "green"),
    "pas tenu": (":material/error:", "red"),
    "pas de donnée": (":material/help:", "gray"),
}
DATE_FORMAT = "DD/MM/YYYY HH:mm"


def format_value(value: float | None, unite: str) -> str:
    """Write a measure in French: 3 h 05, 1 min 07 s, 98,5 %."""
    if value is None:
        return "—"
    if unite == "%":
        return f"{value:.1f} %".replace(".", ",")
    small = round(value * 60)
    if unite == "h":
        return f"{small // 60} h {small % 60:02d}"
    return f"{small // 60} min {small % 60:02d} s"


def show_indicator(indicator: Indicator) -> None:
    """Show one tile: the measure, its state, its target."""
    icon, color = BADGES[indicator.etat]
    sign = "≤" if indicator.sens == "max" else "≥"
    with st.container(border=True):
        st.metric(
            indicator.nom, format_value(indicator.valeur, indicator.unite), help=indicator.aide
        )
        st.badge(indicator.etat, icon=icon, color=color)
        st.caption(f"Cible : {sign} {indicator.cible:g} {indicator.unite}")


st.set_page_config(page_title="NovaShop — niveau de service", layout="wide")

data = Path(os.environ.get("NOVASHOP_DATA_DIR", Path(__file__).parents[1] / "data"))
# The clock of the journal, whatever that of the computer.
now = datetime.now(ZoneInfo("Europe/Paris")).replace(tzinfo=None)
journal = read_journal(data / "etl_log.csv")
measured = indicators(journal, data / "backups", now)

st.title("NovaShop — niveau de service")
met = sum(indicator.etat == "tenu" for indicator in measured)
st.markdown(f"**{met} cibles tenues sur {len(measured)}**, mesurées le {now:%d/%m/%Y à %H:%M}.")

for start in range(0, len(measured), 3):
    for column, indicator in zip(st.columns(3), measured[start : start + 3], strict=True):
        with column:
            show_indicator(indicator)

st.subheader("Dernières exécutions")
last_runs = runs(journal).iloc[::-1].head(10)
st.dataframe(
    last_runs.assign(duree_min=[format_value(value, "min") for value in last_runs["duree_min"]]),
    hide_index=True,
    column_config={
        "debut": st.column_config.DatetimeColumn("Début", format=DATE_FORMAT),
        "duree_min": "Durée",
        "lignes_lues": "Lignes lues",
        "lignes_rejetees": "Lignes rejetées",
        "etat": "État",
    },
)

st.subheader("Échecs des 7 derniers jours")
errors = failures(journal, now)
if errors.empty:
    st.write("Aucun échec au journal.")
else:
    st.dataframe(
        errors,
        hide_index=True,
        column_config={
            "heure_debut": st.column_config.DatetimeColumn("Début", format=DATE_FORMAT),
            "etape": "Étape",
            "cible": "Table visée",
        },
    )
    st.caption("Le détail de chaque erreur est dans data/etl_log.csv et dans les logs d'Airflow.")
