"""
Étape 5 — La prime pure, calculée « à la main » par moyennes de groupes.

La prime pure d'un profil = ce que coûte EN MOYENNE à la complémentaire un assuré de ce profil
pendant un an. On la calcule ici de la façon la plus simple : la moyenne du portefeuille par case.

Le script montre trois choses :
  1. la prime pure = fréquence × coût moyen, poste par poste (la formule de l'étape 1) ;
  2. l'EFFET DE COMPOSITION : comparer les formules sans tenir compte de l'âge est trompeur ;
  3. les LIMITES des moyennes par case : avec 312 cases (8 âges × 13 régions × 3 formules),
     certaines contiennent trop peu d'assurés et leur moyenne est instable.

Résultat : data/processed/prime_pure_segments.parquet (une ligne par case).

Lancement :
    python src/tarification/08_prime_pure_segments.py
"""

from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

PORTEFEUILLE = Path("data/processed/portefeuille.parquet")
SORTIE = Path("data/processed/prime_pure_segments.parquet")
CASE = ["tranche_age", "region", "formule"]


def titre(t: str) -> None:
    print("\n" + "=" * 78 + f"\n{t}\n" + "=" * 78)


def main() -> None:
    pf = duckdb.sql(f"SELECT * FROM '{PORTEFEUILLE.as_posix()}'").df()
    postes = [c.removeprefix("rembourse_") for c in pf.columns
              if c.startswith("rembourse_") and c != "rembourse_total"]

    # ------------------------------------------------------------------ 1
    titre("1) Prime pure = fréquence × coût moyen, poste par poste (tout le portefeuille, € par an)")
    lignes = []
    for p in postes:
        nb = pf[f"nb_actes_{p}"].sum()
        frequence = nb / len(pf)                                   # actes par assuré et par an
        cout_moyen = pf[f"rembourse_{p}"].sum() / nb if nb else 0  # remboursé par acte
        lignes.append((p, round(frequence, 2), round(cout_moyen, 1),
                       round(frequence * cout_moyen, 1), round(pf[f"rembourse_{p}"].mean(), 1)))
    t = pd.DataFrame(lignes, columns=["poste", "frequence", "cout_moyen", "freq_x_cout", "prime_pure"])
    print(t.sort_values("prime_pure", ascending=False).to_string(index=False))
    print(f"\nPrime pure totale moyenne : {pf['rembourse_total'].mean():.0f} € par assuré et par an")

    # ------------------------------------------------------------------ 2
    titre("2) Effet de composition : la formule Premium coûte-t-elle cher à cause de ses garanties\n"
          "   ou parce que ses assurés sont plus âgés ?")
    repartition = pd.crosstab(pf["formule"], pf["tranche_age"], normalize="index").round(2)
    print("Répartition par âge de chaque formule :")
    print(repartition.to_string())

    # Moyenne « brute » par formule, puis moyenne « à âge égal » : on recalcule chaque formule
    # comme si ses assurés avaient la répartition par âge de TOUT le portefeuille.
    poids_age = pf["tranche_age"].value_counts(normalize=True)
    par_case = pf.groupby(["formule", "tranche_age"])["rembourse_total"].mean()
    comparaison = pd.DataFrame({
        "moyenne_brute": pf.groupby("formule")["rembourse_total"].mean(),
        "a_age_egal": {f: (par_case[f] * poids_age).sum() for f in pf["formule"].unique()},
    }).round(0).reindex(["Essentiel", "Confort", "Premium"])
    print("\nCoût moyen par formule (€ par an) :")
    print(comparaison.to_string())

    # ------------------------------------------------------------------ 3
    titre("3) La prime pure par case (âge × région × formule) et ses limites")
    cases = pf.groupby(CASE).agg(nb_assures=("id_assure", "size"),
                                 prime_pure=("rembourse_total", "mean")).reset_index()
    print(f"Nombre de cases : {len(cases)}")
    print(f"Assurés par case : minimum {cases['nb_assures'].min()}, "
          f"médiane {cases['nb_assures'].median():.0f}, maximum {cases['nb_assures'].max()}")
    print(f"Cases de moins de 100 assurés : {(cases['nb_assures'] < 100).sum()} "
          f"({100 * (cases['nb_assures'] < 100).mean():.0f} %)")

    # Test de stabilité : on coupe le portefeuille en deux moitiés tirées au hasard,
    # on calcule la prime de chaque case dans chaque moitié, et on mesure l'écart.
    rng = np.random.default_rng(1)
    moitie = rng.integers(0, 2, size=len(pf))
    m = [pf[moitie == k].groupby(CASE)["rembourse_total"].mean() for k in (0, 1)]
    stab = pd.concat(m, axis=1, keys=["moitie_A", "moitie_B"]).dropna()
    stab = stab.join(cases.set_index(CASE)["nb_assures"])
    stab["ecart_pct"] = 100 * (stab["moitie_A"] - stab["moitie_B"]).abs() / stab[["moitie_A", "moitie_B"]].mean(axis=1)
    stab["taille"] = pd.cut(stab["nb_assures"], [0, 100, 300, 1000, np.inf],
                            labels=["< 100", "100-300", "300-1000", "> 1000"])
    print("\nÉcart moyen entre les deux moitiés, selon la taille de la case :")
    print(stab.groupby("taille", observed=True)["ecart_pct"].mean().round(0).astype(int)
          .astype(str).add(" %").to_string())

    print("\nExemple — Bretagne (53), toutes les cases (€ par an) :")
    exemple = cases[cases["region"] == 53].pivot(index="tranche_age", columns="formule", values="prime_pure")
    print(exemple.reindex(columns=["Essentiel", "Confort", "Premium"]).round(0).to_string())

    SORTIE.parent.mkdir(parents=True, exist_ok=True)
    duckdb.sql(f"COPY (SELECT * FROM cases) TO '{SORTIE.as_posix()}' (FORMAT parquet)")
    print(f"\nPrimes pures par case enregistrées dans {SORTIE}")


if __name__ == "__main__":
    main()
