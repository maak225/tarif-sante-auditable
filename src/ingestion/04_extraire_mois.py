"""
Étape 3.4 — Extraire chaque mois : appliquer nos règles, agréger, enregistrer en Parquet.

Pour chaque fichier data/raw/AAAAAMM.csv.gz :
  1. on lit le fichier UNE seule fois ;
  2. on donne à chaque ligne un « motif » : retenue, ou la raison de son exclusion ;
  3. on additionne les montants par groupe (on passe de ~34 millions de lignes à beaucoup moins) ;
  4. on enregistre les lignes retenues dans data/processed/mois/AAAAMM.parquet ;
  5. on écrit dans le journal ce qui a été gardé et exclu, en euros.

Règles appliquées (voir le récapitulatif du projet) :
  - montants : indicateurs préfiltrés FLT_ (pas de doublons) ;
  - périmètre : enveloppes 1 (soins de ville), 2 (hospitalisation), 9 (inconnue) ;
  - population : on exclut les bénéficiaires de la C2S (BEN_CMU_TOP = 1) ;
  - dates : année/mois de soins invalides → exclus et mesurés.

Un mois déjà extrait n'est pas refait (on peut relancer sans risque).
Option --supprimer-brut : supprime le .csv.gz une fois le mois extrait (gain de place).

Lancement :
    python src/ingestion/04_extraire_mois.py
    python src/ingestion/04_extraire_mois.py --supprimer-brut
"""

import argparse
import csv
import time
from pathlib import Path

import duckdb

BRUT = Path("data/raw")
SORTIE = Path("data/processed/mois")
JOURNAL = Path("data/processed/journal_extraction.csv")

REQUETE = """
CREATE OR REPLACE TABLE agg AS
WITH source AS (
    SELECT
        *,
        TRY_CAST(SOI_ANN AS INTEGER) AS soi_annee_brute,
        TRY_CAST(SOI_MOI AS INTEGER) AS soi_mois_brut
    FROM read_csv('{fichier}', auto_detect = true, sample_size = 200000,
                  types = {{'SOI_ANN': 'VARCHAR', 'SOI_MOI': 'VARCHAR'}})
),
qualifiee AS (
    SELECT
        *,
        -- L'ordre compte : une ligne reçoit le PREMIER motif qui s'applique.
        CASE
            WHEN CPT_ENV_TYP NOT IN (1, 2, 9) THEN 'exclu_hors_soins'
            WHEN BEN_CMU_TOP = 1 THEN 'exclu_c2s'
            WHEN soi_annee_brute NOT BETWEEN 2010 AND 2030
              OR soi_mois_brut NOT BETWEEN 1 AND 12
              OR soi_annee_brute IS NULL OR soi_mois_brut IS NULL THEN 'exclu_date_invalide'
            ELSE 'retenu'
        END AS motif
    FROM source
)
SELECT
    motif,
    FLX_ANN_MOI                     AS mois_traitement,
    soi_annee_brute                 AS soi_annee,
    soi_mois_brut                   AS soi_mois,
    AGE_BEN_SNDS                    AS tranche_age,
    BEN_SEX_COD                     AS sexe,
    BEN_RES_REG                     AS region,
    BEN_QLT_COD                     AS qualite_beneficiaire,
    CPT_ENV_TYP                     AS enveloppe,
    PRS_NAT                         AS prestation,
    PSE_SPE_SNDS                    AS specialite,
    COUNT(*)                        AS nb_lignes_source,
    SUM(FLT_PAI_MNT)                AS depense,
    SUM(FLT_REM_MNT)                AS rembourse_secu,
    SUM(FLT_DEP_MNT)                AS depassement,
    SUM(FLT_ACT_QTE)                AS quantite,
    SUM(PRS_REM_BSE) FILTER (WHERE PRS_REM_TYP IN (0, 99)) AS base_rembt  -- à vérifier à l'étape 5
FROM qualifiee
GROUP BY ALL
"""


def extraire(con: duckdb.DuckDBPyConnection, fichier: Path) -> dict:
    debut = time.time()
    con.execute(REQUETE.format(fichier=fichier.as_posix()))

    # Bilan par motif, pour le journal
    bilan = dict(
        con.execute(
            "SELECT motif, ROUND(SUM(depense) / 1e6, 2) FROM agg GROUP BY motif"
        ).fetchall()
    )
    nb_lignes = con.execute("SELECT SUM(nb_lignes_source) FROM agg").fetchone()[0]

    mois = fichier.name[1:7]  # « A202506.csv.gz » → « 202506 »
    destination = SORTIE / f"{mois}.parquet"
    con.execute(
        f"COPY (SELECT * EXCLUDE (motif) FROM agg WHERE motif = 'retenu') "
        f"TO '{destination.as_posix()}' (FORMAT parquet)"
    )
    nb_groupes = con.execute("SELECT COUNT(*) FROM agg WHERE motif = 'retenu'").fetchone()[0]

    return {
        "fichier": fichier.name,
        "lignes_lues": nb_lignes,
        "groupes_retenus": nb_groupes,
        "depense_retenue_M": bilan.get("retenu", 0),
        "exclu_hors_soins_M": bilan.get("exclu_hors_soins", 0),
        "exclu_c2s_M": bilan.get("exclu_c2s", 0),
        "exclu_date_invalide_M": bilan.get("exclu_date_invalide", 0),
        "duree_s": round(time.time() - debut),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--supprimer-brut", action="store_true")
    args = parser.parse_args()

    SORTIE.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect()

    # Fichiers compressés (.csv.gz) ou non (.csv) : DuckDB lit les deux.
    fichiers = sorted(list(BRUT.glob("A*.csv.gz")) + list(BRUT.glob("A*.csv")))
    if not fichiers:
        print("Aucun fichier A*.csv.gz ou A*.csv dans data/raw/.")
        return

    for fichier in fichiers:
        destination = SORTIE / f"{fichier.name[1:7]}.parquet"
        if destination.exists():
            print(f"{fichier.name} : déjà extrait, ignoré")
            continue

        print(f"{fichier.name} : extraction…")
        ligne = extraire(con, fichier)
        print(
            f"    {ligne['lignes_lues']:,} lignes lues → {ligne['groupes_retenus']:,} groupes retenus, "
            f"{ligne['depense_retenue_M']} M€ retenus ({ligne['duree_s']} s)"
        )

        nouveau = not JOURNAL.exists()
        with JOURNAL.open("a", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=ligne.keys())
            if nouveau:
                writer.writeheader()
            writer.writerow(ligne)

        if args.supprimer_brut:
            fichier.unlink()
            print("    fichier brut supprimé")

    print(f"\nJournal : {JOURNAL}")


if __name__ == "__main__":
    main()
