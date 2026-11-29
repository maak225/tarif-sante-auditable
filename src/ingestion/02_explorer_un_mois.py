"""
Étape 3.2 — Explorer UN fichier mensuel avant de tout industrialiser.

But : vérifier sur un seul mois que nous comprenons bien la donnée
(colonnes, types, séparateur, piège des doublons PRS_REM_TYP).

Prérequis : avoir téléchargé un fichier mensuel (ex. A202401.csv.gz)
et l'avoir placé dans data/raw/ — on ne le décompresse pas, DuckDB lit le .gz.

Lancement (depuis la racine du projet) :
    python src/ingestion/02_explorer_un_mois.py data/raw/A202401.csv.gz
"""

import sys

import duckdb

fichier = sys.argv[1]
con = duckdb.connect()  # base en mémoire : rien n'est écrit sur le disque

# On crée une "vue" : DuckDB ne charge pas le fichier en mémoire,
# il le relit à chaque requête. Parfait pour explorer un gros fichier.
con.execute(
    f"""
    CREATE VIEW damir AS
    SELECT * FROM read_csv('{fichier}', auto_detect = true, sample_size = 200000)
    """
)

print("=" * 70)
print("1) Structure détectée (nom et type de chaque colonne)")
print("=" * 70)
print(con.sql("DESCRIBE damir"))

print("=" * 70)
print("2) Nombre de lignes du mois")
print("=" * 70)
print(con.sql("SELECT COUNT(*) AS nb_lignes FROM damir"))

print("=" * 70)
print("3) Le piège des doublons : montants bruts vs préfiltrés")
print("=" * 70)
print(
    con.sql(
        """
        SELECT
            ROUND(SUM(PRS_PAI_MNT) / 1e6, 1) AS depense_brute_M_euros,
            ROUND(SUM(FLT_PAI_MNT) / 1e6, 1) AS depense_prefiltree_M_euros,
            ROUND(SUM(FLT_REM_MNT) / 1e6, 1) AS rembourse_secu_M_euros
        FROM damir
        """
    )
)

print("=" * 70)
print("4) Répartition par type de remboursement (PRS_REM_TYP)")
print("=" * 70)
print(
    con.sql(
        """
        SELECT PRS_REM_TYP,
               COUNT(*) AS nb_lignes,
               ROUND(SUM(PRS_PAI_MNT) / 1e6, 1) AS depense_brute_M_euros
        FROM damir
        GROUP BY PRS_REM_TYP
        ORDER BY PRS_REM_TYP
        """
    )
)

print("=" * 70)
print("5) Décalage soins / remboursement : de quels mois de soins vient ce fichier ?")
print("=" * 70)
print(
    con.sql(
        """
        SELECT SOI_ANN, SOI_MOI,
               ROUND(SUM(FLT_PAI_MNT) / 1e6, 1) AS depense_M_euros
        FROM damir
        GROUP BY SOI_ANN, SOI_MOI
        ORDER BY SOI_ANN DESC, SOI_MOI DESC
        LIMIT 12
        """
    )
)
