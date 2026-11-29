"""Tableau de bord des décès par département, alimenté par Gold."""
import os

import pandas as pd
import plotly.express as px
import streamlit as st
from sqlalchemy import URL, create_engine
from sqlalchemy.exc import SQLAlchemyError

st.set_page_config(page_title="Évolution des décès par département", layout="wide")

PERIODE_REFERENCE = "2015–2019"
PERIODE_COMPAREE = "2020–2022"
NOMS = {
    "13": "Bouches-du-Rhône", "59": "Nord", "69": "Rhône", "83": "Var",
    "77": "Seine-et-Marne", "38": "Isère", "57": "Moselle", "34": "Hérault",
    "33": "Gironde", "75": "Paris",
}


@st.cache_data(ttl=60)
def charger():
    moteur = create_engine(URL.create(
        "postgresql+psycopg2",
        username=os.getenv("PG_USER", "projet"),
        password=os.getenv("PG_PASSWORD", "projet"),
        host=os.getenv("PG_HOST", "postgres"),
        database=os.getenv("PG_DB", "deces"),
    ), connect_args={"connect_timeout": 5})
    try:
        with moteur.connect() as connexion:
            comparaison = pd.read_sql("""
                SELECT departement, deces_2015_2019, deces_2020_2022,
                       ecart_annuel, variation_pct
                FROM gold_deces_comparaison
            """, connexion)
            annuels = pd.read_sql("""
                SELECT departement, annee_deces, nb_deces
                FROM gold_deces_annuels
            """, connexion)
    finally:
        moteur.dispose()
    return comparaison, annuels


def nombre(valeur, decimales=1):
    return f"{valeur:,.{decimales}f}".replace(",", " ").replace(".", ",")


def signe(valeur, decimales=1):
    prefixe = "+" if valeur > 0 else ""
    return prefixe + nombre(valeur, decimales)


def libelle(code):
    return f"{code} · {NOMS[code]}" if code in NOMS else f"Département {code}"


st.title("Où les décès ont-ils le plus augmenté ?")
st.caption(f"Lieu de décès · Moyennes annuelles en {PERIODE_COMPAREE} et {PERIODE_REFERENCE}")

try:
    comparaison, annuels = charger()
except SQLAlchemyError:
    st.error("Les données Gold sont indisponibles. Vérifiez que PostgreSQL est démarré et que le notebook Gold a exporté ses tables.")
    st.stop()

if comparaison.empty or annuels.empty:
    st.info("Exécutez le notebook Gold pour remplir les tables du tableau de bord.")
    st.stop()

choix = st.sidebar.multiselect(
    "Départements",
    sorted(comparaison["departement"].unique()),
    format_func=libelle,
    placeholder="Tous les départements",
    help="Sans sélection, tous les départements du périmètre Gold sont inclus.",
)
if choix:
    comparaison = comparaison[comparaison["departement"].isin(choix)]
    annuels = annuels[annuels["departement"].isin(choix)]

st.header("1. Contexte — Évolution des décès")
st.caption(f"{len(comparaison)} département(s) dans la sélection · Décès rattachés à un département dans Gold")

moyenne_ref = comparaison["deces_2015_2019"].sum() / 5
moyenne_cmp = comparaison["deces_2020_2022"].sum() / 3
ecart = moyenne_cmp - moyenne_ref
variation = f"{signe(100 * ecart / moyenne_ref)} %" if moyenne_ref > 0 else "—"
for colonne, (titre, valeur) in zip(st.columns(4), [
    (f"Moyenne {PERIODE_REFERENCE}", nombre(moyenne_ref)),
    (f"Moyenne {PERIODE_COMPAREE}", nombre(moyenne_cmp)),
    ("Écart annuel", signe(ecart)),
    ("Variation", variation),
]):
    colonne.metric(titre, valeur)

with st.expander("Fiches des indicateurs"):
    st.table(pd.DataFrame([
        [f"Moyenne {PERIODE_REFERENCE}", "Décès par an avant 2020.", "Total 2015–2019 ÷ 5.", "Donne un point de référence au journaliste."],
        [f"Moyenne {PERIODE_COMPAREE}", "Décès par an sur la période étudiée.", "Total 2020–2022 ÷ 3.", "Rend comparables des périodes de durées différentes."],
        ["Écart annuel", "Différence en décès par an.", "Moyenne 2020–2022 moins moyenne 2015–2019.", "Mesure le nombre de décès supplémentaires ou en moins."],
        ["Variation", "Écart relatif à la moyenne de référence.", "Écart annuel ÷ moyenne 2015–2019 × 100. Valeur affichée si la référence est positive.", "Situe l’ampleur de la variation par rapport au niveau de départ."],
    ], columns=["Indicateur", "Définition", "Calcul", "Intérêt pour le journaliste"]))

tendance = (annuels.groupby("annee_deces")["nb_deces"].sum()
            .reindex(range(2015, 2023), fill_value=0).rename_axis("annee_deces").reset_index())
fig = px.line(tendance, x="annee_deces", y="nb_deces", markers=True,
              labels={"annee_deces": "Année", "nb_deces": "Nombre de décès"})
fig.add_vrect(x0=2019.5, x1=2022.25, fillcolor="#27859D", opacity=0.12, line_width=0,
              annotation_text=PERIODE_COMPAREE, annotation_position="top left")
fig.update_xaxes(tickmode="linear", dtick=1)
fig.update_traces(line_color="#17647a")
st.plotly_chart(fig, key="tendance")

st.header("2. Constat — Les plus fortes hausses")
hausses = (comparaison[comparaison["ecart_annuel"] > 0]
           .sort_values(["ecart_annuel", "departement"], ascending=[False, True]).head(10))
if not hausses.empty:
    hausses = hausses.assign(territoire=hausses["departement"].map(libelle))
    fig = px.bar(hausses, x="ecart_annuel", y="territoire", orientation="h",
                 labels={"ecart_annuel": "Décès supplémentaires par an", "territoire": "Département"},
                 color_discrete_sequence=["#17647a"])
    fig.update_yaxes(autorange="reversed")
    fig.update_xaxes(rangemode="tozero")
    fig.update_layout(height=max(300, len(hausses) * 33 + 100))
    st.plotly_chart(fig, key="classement")
else:
    st.info("Aucun département de la sélection n’affiche une hausse.")

st.header("3. Recommandation — Où enquêter en priorité ?")
if not hausses.empty:
    premier = hausses.iloc[0]
    st.markdown(f"Commencer par **{premier['territoire']}**, qui enregistre "
                f"**{nombre(premier['ecart_annuel'])} décès supplémentaires par an** en moyenne. "
                "Pour préparer l’article, examiner si la hausse se concentre sur une année ou se retrouve sur plusieurs années.")
    detail = annuels[annuels["departement"] == premier["departement"]].sort_values("annee_deces")
    fig = px.line(detail, x="annee_deces", y="nb_deces", markers=True,
                  labels={"annee_deces": "Année", "nb_deces": "Nombre de décès"},
                  title=f"Évolution annuelle · {premier['territoire']}")
    fig.update_xaxes(tickmode="linear", dtick=1)
    fig.update_traces(line_color="#17647a")
    st.plotly_chart(fig, key="priorite")
else:
    st.markdown("Élargir la sélection pour repérer les territoires où les décès ont augmenté.")
