"""
Étape 3.2 bis — Contrôles complémentaires sur un mois, suite à la première exploration.

Questions ouvertes après le script 02 :
  a) Que contiennent les lignes PRS_REM_TYP = 99 (« valeur inconnue », 40 % des lignes) ?
     Sont-elles comptées dans les indicateurs préfiltrés FLT_ ?
  b) Pourquoi SOI_ANN et SOI_MOI sont-ils lus comme du texte (VARCHAR) ?
  c) Que valent les colonnes inattendues ETB_DCS_MCO et column56 ?

Lancement :
    python src/ingestion/02b_controles_complementaires.py data/raw/A202506.csv.gz
"""

import sys

import duckdb

fichier = sys.argv[1]
con = duckdb.connect()
con.execute(
    f"CREATE VIEW damir AS SELECT * FROM read_csv('{fichier}', auto_detect = true, sample_size = 200000)"
)


def titre(t: str) -> None:
    print("=" * 70)
    print(t)
    print("=" * 70)


titre("a) Indicateurs préfiltrés selon le type de remboursement")
print(
    con.sql(
        """
        SELECT PRS_REM_TYP,
               COUNT(*)                          AS nb_lignes,
               ROUND(SUM(FLT_PAI_MNT) / 1e6, 1)  AS flt_depense_M,
               ROUND(SUM(FLT_REM_MNT) / 1e6, 1)  AS flt_rembourse_M,
               ROUND(SUM(FLT_ACT_QTE) / 1e6, 2)  AS flt_quantite_M
        FROM damir
        GROUP BY PRS_REM_TYP
        ORDER BY PRS_REM_TYP
        """
    )
)

titre("a bis) Lignes PRS_REM_TYP = 99 : de quelle enveloppe viennent-elles ?")
print(
    con.sql(
        """
        SELECT CPT_ENV_TYP,
               COUNT(*)                          AS nb_lignes,
               ROUND(SUM(PRS_PAI_MNT) / 1e6, 1)  AS depense_brute_M
        FROM damir
        WHERE PRS_REM_TYP = 99
        GROUP BY CPT_ENV_TYP
        ORDER BY nb_lignes DESC
        """
    )
)

titre("b) Valeurs de SOI_ANN qui ne sont pas des années valides")
print(
    con.sql(
        """
        SELECT SOI_ANN, COUNT(*) AS nb_lignes
        FROM damir
        WHERE TRY_CAST(SOI_ANN AS INTEGER) IS NULL
           OR TRY_CAST(SOI_ANN AS INTEGER) NOT BETWEEN 2000 AND 2030
        GROUP BY SOI_ANN
        ORDER BY nb_lignes DESC
        LIMIT 10
        """
    )
)

titre("c) Colonnes inattendues : ETB_DCS_MCO et column56")
print(
    con.sql(
        """
        SELECT
            COUNT(*) FILTER (WHERE ETB_DCS_MCO IS NOT NULL) AS etb_dcs_mco_renseigne,
            COUNT(*) FILTER (WHERE column56   IS NOT NULL) AS column56_renseigne
        FROM damir
        """
    )
)
print(
    con.sql(
        """
        SELECT ETB_DCS_MCO, COUNT(*) AS nb_lignes
        FROM damir
        WHERE ETB_DCS_MCO IS NOT NULL
        GROUP BY ETB_DCS_MCO
        ORDER BY nb_lignes DESC
        LIMIT 10
        """
    )
)

titre("d) Part des soins de ville et de l'hospitalisation (préfiltré)")
print(
    con.sql(
        """
        SELECT CPT_ENV_TYP,
               ROUND(SUM(FLT_PAI_MNT) / 1e6, 1) AS depense_M,
               ROUND(SUM(FLT_REM_MNT) / 1e6, 1) AS rembourse_M,
               ROUND(100 * SUM(FLT_REM_MNT) / NULLIF(SUM(FLT_PAI_MNT), 0), 1) AS taux_rembt_pct
        FROM damir
        GROUP BY CPT_ENV_TYP
        ORDER BY depense_M DESC
        """
    )
)
