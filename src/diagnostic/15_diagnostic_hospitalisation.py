"""
Diagnostic — Pourquoi le poste hospitalisation coûte 34 € par personne (année de soins 2024)
alors que le prototype (fichier de juin 2025) donnait 9 € ?

Le script LIT seulement les fichiers déjà extraits (data/processed/mois/*.parquet) : il ne modifie rien.
Il compare les deux façons de compter et décompose l'écart :
  A. le total par personne, dans les deux visions ;
  B. le reste après Sécu de 2024 selon le mois où il a été remboursé (un mois anormal ?) ;
  C. selon l'enveloppe (soins de ville, hospitalisation, inconnue) ;
  D. les 15 codes de prestation qui pèsent le plus, comparés au prototype ;
  E. les montants négatifs (régularisations).

Lancement (depuis le dossier du projet) :
    python src/diagnostic/15_diagnostic_hospitalisation.py
Copiez-collez toute la sortie dans la conversation.
"""

from pathlib import Path

import duckdb

MOIS = Path("data/processed/mois")
REFERENTIEL = Path("referentiel/postes_prestations.csv")
POPULATION = Path("data/processed/population.parquet")
MOIS_PROTOTYPE = "202506"   # le fichier utilisé par le prototype

con = duckdb.connect()
con.execute(f"""
    CREATE VIEW hospi AS
    SELECT m.*, r.libelle, r.acte_principal,
           m.depense - m.rembourse_secu AS reste,
           CAST(m.mois_traitement AS VARCHAR) AS mois_txt
    FROM '{MOIS.as_posix()}/*.parquet' AS m
    JOIN read_csv('{REFERENTIEL.as_posix()}', delim = ';', header = true) AS r
      ON m.prestation = r.code
    WHERE r.poste = 'hospitalisation'
      AND m.sexe IN (1, 2)
      AND m.tranche_age IN (0, 20, 30, 40, 50, 60, 70, 80)
      AND m.region <> 99
""")
pop_2024 = con.execute(f"""
    SELECT SUM(p) FROM (SELECT AVG(population) AS p FROM '{POPULATION.as_posix()}'
                        WHERE annee_1er_janvier IN (2024, 2025) GROUP BY tranche_age, sexe, region)
""").fetchall()[0][0]
pop_2025 = con.execute(f"""
    SELECT SUM(population) FROM '{POPULATION.as_posix()}' WHERE annee_1er_janvier = 2025
""").fetchall()[0][0]
print(f"Population de référence : {pop_2024 / 1e6:.2f} M (2024), {pop_2025 / 1e6:.2f} M (2025)\n")


def euros(x):
    return f"{x:,.2f}".replace(",", " ").replace(".", ",")


# ---------------------------------------------------------------- A
print("A. RESTE APRÈS SÉCU DU POSTE HOSPITALISATION, PAR PERSONNE ET PAR AN")
a = con.execute(f"""
    SELECT
      SUM(reste)   FILTER (WHERE soi_annee = 2024)                 AS reste_2024,
      SUM(depense) FILTER (WHERE soi_annee = 2024)                 AS depense_2024,
      SUM(quantite) FILTER (WHERE soi_annee = 2024 AND acte_principal = 1) AS actes_2024,
      SUM(reste)   FILTER (WHERE mois_txt = '{MOIS_PROTOTYPE}') * 12 AS reste_proto,
      SUM(depense) FILTER (WHERE mois_txt = '{MOIS_PROTOTYPE}') * 12 AS depense_proto,
      SUM(quantite) FILTER (WHERE mois_txt = '{MOIS_PROTOTYPE}' AND acte_principal = 1) * 12 AS actes_proto
    FROM hospi
""").fetchall()[0]
r24, d24, n24, rp, dp, npr = a
print(f"  Soins 2024 (vision survenance)   : reste {euros(r24 / pop_2024)} € / pers. ; "
      f"dépense {euros(d24 / pop_2024)} € ; actes principaux {n24 / pop_2024:.3f} / pers. ; "
      f"reste par acte {euros(r24 / n24)} €")
print(f"  Prototype (juin 2025 × 12)       : reste {euros(rp / pop_2025)} € / pers. ; "
      f"dépense {euros(dp / pop_2025)} € ; actes principaux {npr / pop_2025:.3f} / pers. ; "
      f"reste par acte {euros(rp / npr)} €")
print(f"  Part du reste dans la dépense    : 2024 {r24 / d24:.1%} ; prototype {rp / dp:.1%}\n")

# ---------------------------------------------------------------- B
print("B. SOINS 2024 : RESTE APRÈS SÉCU SELON LE MOIS DE REMBOURSEMENT (en M€)")
for mois, reste, dep in con.execute("""
    SELECT mois_txt, SUM(reste) / 1e6, SUM(depense) / 1e6 FROM hospi
    WHERE soi_annee = 2024 GROUP BY mois_txt ORDER BY mois_txt
""").fetchall():
    print(f"  {mois} : reste {reste:8.1f} M€   dépense {dep:9.1f} M€")
print()

# ---------------------------------------------------------------- C
print("C. SOINS 2024 : SELON L'ENVELOPPE (1 = ville, 2 = hospitalisation, 9 = inconnue)")
for env, reste, dep in con.execute("""
    SELECT enveloppe, SUM(reste) / 1e6, SUM(depense) / 1e6 FROM hospi
    WHERE soi_annee = 2024 GROUP BY enveloppe ORDER BY enveloppe
""").fetchall():
    print(f"  enveloppe {env} : reste {reste:9.1f} M€   dépense {dep:10.1f} M€")
print()

# ---------------------------------------------------------------- D
print("D. LES 15 CODES QUI PÈSENT LE PLUS (reste par personne et par an, en €)")
print(f"  {'code':>5}  {'2024':>7}  {'proto':>7}  libellé")
for code, lib, r_a, r_p in con.execute(f"""
    SELECT prestation, ANY_VALUE(libelle),
           SUM(reste) FILTER (WHERE soi_annee = 2024) / {pop_2024},
           COALESCE(SUM(reste) FILTER (WHERE mois_txt = '{MOIS_PROTOTYPE}'), 0) * 12 / {pop_2025}
    FROM hospi GROUP BY prestation
    ORDER BY 3 DESC NULLS LAST LIMIT 15
""").fetchall():
    print(f"  {code:>5}  {r_a or 0:7.2f}  {r_p:7.2f}  {lib[:70]}")
print()

# ---------------------------------------------------------------- E
print("E. SOINS 2024 : MONTANTS POSITIFS ET NÉGATIFS (régularisations)")
pos, neg = con.execute("""
    SELECT SUM(reste) FILTER (WHERE reste > 0) / 1e6, SUM(reste) FILTER (WHERE reste < 0) / 1e6
    FROM hospi WHERE soi_annee = 2024
""").fetchall()[0]
print(f"  restes positifs : {pos:,.1f} M€ ; restes négatifs : {neg or 0:,.1f} M€")
print("\nFin du diagnostic.")
