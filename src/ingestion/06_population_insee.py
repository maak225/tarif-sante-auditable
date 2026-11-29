"""
Étape 3.6 — Préparer la population (l'EXPOSITION) à partir des estimations de l'INSEE.

Pourquoi : Open DAMIR donne des montants et des nombres d'actes, mais pas le nombre de
personnes. Pour calculer une fréquence (actes PAR PERSONNE), il faut savoir combien de
personnes vivent dans chaque groupe âge × sexe × région.

Source : INSEE, « Estimation de population par région, sexe et âge quinquennal »
(fichier Excel, un onglet par année, population au 1er janvier).

Le script :
  1. lit les onglets des années demandées ;
  2. regroupe les âges de 5 en 5 ans (0-4, 5-9…) dans les tranches d'Open DAMIR
     (0-19, 20-29, …, 80 et +) ;
  3. regroupe les régions comme Open DAMIR (Corse avec PACA, outre-mer ensemble) ;
  4. enregistre data/processed/population.parquet.

S'il ne reconnaît pas la structure du fichier, il affiche le début de l'onglet
pour qu'on adapte la lecture (au lieu de produire des chiffres faux).

Lancement :
    python src/ingestion/06_population_insee.py data/raw/<fichier_insee>.xlsx 2025 2026
"""

import re
import sys
import unicodedata
from pathlib import Path

import duckdb
import pandas as pd

SORTIE = Path("data/processed/population.parquet")

# Régions INSEE (désignées par leur NOM dans le fichier) → codes Open DAMIR (BEN_RES_REG).
# Les noms sont comparés sans accents, tirets, apostrophes ni majuscules.
REGIONS = {
    "auvergnerhonealpes": 84, "bourgognefranchecomte": 27, "bretagne": 53,
    "centrevaldeloire": 24, "grandest": 44, "hautsdefrance": 32, "iledefrance": 11,
    "normandie": 28, "nouvelleaquitaine": 75, "occitanie": 76, "paysdelaloire": 52,
    "provencealpescotedazur": 93,
    "corse": 93,  # regroupée avec PACA dans Open DAMIR
    # Outre-mer : une seule zone dans Open DAMIR (Mayotte incluse : hypothèse à noter)
    "guadeloupe": 5, "martinique": 5, "guyane": 5, "lareunion": 5, "reunion": 5, "mayotte": 5,
}
# Les lignes de total (France, France métropolitaine, DOM…) ne correspondent à aucun nom : ignorées.


def normaliser(nom: str) -> str:
    """« Provence-Alpes-Côte d'Azur » → « provencealpescotedazur »."""
    sans_accents = unicodedata.normalize("NFKD", str(nom)).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z]", "", sans_accents.lower())


SEXES = {"hommes": 1, "femmes": 2}


def tranche_damir(age_min: int) -> int:
    """Âge de début d'une tranche quinquennale → tranche Open DAMIR."""
    if age_min < 20:
        return 0
    if age_min >= 80:
        return 80
    return age_min // 10 * 10


def lire_onglet(fichier: Path, annee: int) -> pd.DataFrame:
    brut = pd.read_excel(fichier, sheet_name=str(annee), header=None, dtype=str)

    # a) La ligne des âges est celle qui contient « 0 à 4 ans ».
    ligne_ages = next(
        (i for i, row in brut.iterrows()
         if row.astype(str).str.match(r"^\s*0\s*(à|-)\s*4").any()),
        None,
    )
    if ligne_ages is None:
        print(f"\n⚠️  Onglet {annee} : ligne des âges introuvable. Début de l'onglet :")
        print(brut.head(8).to_string())
        sys.exit(1)

    # b) Au-dessus, une ligne indique le bloc de chaque colonne (Ensemble / Hommes / Femmes).
    #    Ces cellules sont fusionnées dans Excel : on « propage » le libellé vers la droite.
    blocs = None
    for i in range(ligne_ages - 1, -1, -1):
        rangee = brut.iloc[i].fillna("").str.lower()
        if rangee.str.contains("hommes").any() and rangee.str.contains("femmes").any():
            blocs = brut.iloc[i].ffill().fillna("").str.lower()
            break
    if blocs is None:
        print(f"\n⚠️  Onglet {annee} : ligne Hommes/Femmes introuvable. Début de l'onglet :")
        print(brut.head(8).to_string())
        sys.exit(1)

    # c) Colonnes utiles : celles d'un bloc Hommes ou Femmes avec un âge qui commence par un nombre.
    colonnes = []
    for j, libelle in brut.iloc[ligne_ages].items():
        m = re.match(r"^\s*(\d+)", str(libelle))
        sexe = next((code for mot, code in SEXES.items() if mot in blocs[j]), None)
        if m and sexe:
            colonnes.append((j, sexe, tranche_damir(int(m.group(1)))))

    # d) Lignes utiles : celles dont la première colonne est le NOM d'une région connue.
    lignes = []
    for i in range(ligne_ages + 1, len(brut)):
        region = REGIONS.get(normaliser(brut.iat[i, 0]))
        if region is not None:
            for j, sexe, tranche in colonnes:
                valeur = pd.to_numeric(brut.iat[i, j], errors="coerce")
                if pd.notna(valeur):
                    lignes.append((annee, region, sexe, tranche, float(valeur)))

    # e) Contrôle : un résultat vide ou incomplet doit ARRÊTER le script, pas passer en silence.
    regions_trouvees = {r for _, r, *_ in lignes}
    if not colonnes or len(regions_trouvees) < 13:  # 12 zones métropole + outre-mer
        print(f"\n⚠️  Onglet {annee} : lecture incomplète.")
        print(f"    Ligne des âges : {ligne_ages} | colonnes Hommes/Femmes trouvées : {len(colonnes)}"
              f" | régions trouvées : {sorted(regions_trouvees)}")
        print("    Début de l'onglet (à envoyer pour adapter la lecture) :")
        with pd.option_context("display.max_columns", 8, "display.width", 200):
            print(brut.iloc[: ligne_ages + 6, :8].to_string())
        sys.exit(1)

    return pd.DataFrame(lignes, columns=["annee_1er_janvier", "region", "sexe", "tranche_age", "population"])


def main() -> None:
    fichier = Path(sys.argv[1])
    annees = [int(a) for a in sys.argv[2:]]

    pop = pd.concat([lire_onglet(fichier, a) for a in annees])
    pop = pop.groupby(["annee_1er_janvier", "region", "sexe", "tranche_age"], as_index=False)["population"].sum()

    SORTIE.parent.mkdir(parents=True, exist_ok=True)
    duckdb.sql("COPY (SELECT * FROM pop) TO '" + SORTIE.as_posix() + "' (FORMAT parquet)")
    print(f"Population enregistrée dans {SORTIE}\n")

    # Contrôles : total France par année (≈ 68,6 millions au 1er janvier 2025 selon l'INSEE),
    # et un exemple de répartition.
    print("Contrôle 1 — population totale par année (millions) :")
    print(duckdb.sql("""
        SELECT annee_1er_janvier, ROUND(SUM(population) / 1e6, 2) AS population_M
        FROM pop GROUP BY 1 ORDER BY 1"""))
    print("Contrôle 2 — Bretagne, dernière année, par sexe et tranche d'âge (milliers) :")
    print(duckdb.sql(f"""
        SELECT tranche_age,
               ROUND(SUM(population) FILTER (WHERE sexe = 1) / 1e3) AS hommes_k,
               ROUND(SUM(population) FILTER (WHERE sexe = 2) / 1e3) AS femmes_k
        FROM pop WHERE region = 53 AND annee_1er_janvier = {max(annees)}
        GROUP BY 1 ORDER BY 1"""))


if __name__ == "__main__":
    main()
