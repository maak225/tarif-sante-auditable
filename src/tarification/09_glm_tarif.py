"""
Étape 6 — Le GLM : un tarif à coefficients, stable et explicable.

Idée : au lieu de 312 prix indépendants (un par case), on suppose que le prix s'écrit

    prime pure = base × coefficient d'âge × coefficient de région × coefficient de formule

et on estime ces coefficients en utilisant TOUS les assurés pour chacun d'eux.

Choix du modèle (à savoir justifier) :
  - lien LOG : les effets se MULTIPLIENT (un assuré de 80 ans coûte « × 3 », qu'il habite
    à Paris ou à Brest). Le log transforme ce produit en somme, que le modèle sait estimer ;
  - loi de TWEEDIE : faite pour des montants qui valent souvent exactement 0 (pas de soin)
    et sinon un montant positif variable. C'est le cas de la consommation de soins.
  - le SEXE n'est PAS dans le modèle (interdit en tarification) ; il sert seulement à l'audit.

Le script :
  1. estime le GLM et affiche les coefficients (« relativités ») avec leur marge d'incertitude ;
  2. vérifie l'équilibre : le total prévu = le total observé ;
  3. refait le test des deux moitiés de l'étape 5 : le GLM est-il plus stable que les moyennes ?
  4. affiche le tarif de la Bretagne, à comparer avec celui de l'étape 5.

Résultats : data/processed/glm_coefficients.csv et data/processed/prime_pure_glm.parquet

Lancement :
    python src/tarification/09_glm_tarif.py
"""

from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
import statsmodels.api as sm
import statsmodels.formula.api as smf

PORTEFEUILLE = Path("data/processed/portefeuille.parquet")
COEFS = Path("data/processed/glm_coefficients.csv")
SORTIE = Path("data/processed/prime_pure_glm.parquet")
CASE = ["tranche_age", "region", "formule"]

# Modalités de RÉFÉRENCE : leur coefficient vaut 1, les autres se lisent par rapport à elles.
FORMULE = (
    "rembourse_total ~ C(tranche_age, Treatment(40))"
    " + C(region, Treatment(11))"
    " + C(formule, Treatment('Essentiel'))"
)


def estimer(donnees: pd.DataFrame):
    famille = sm.families.Tweedie(var_power=1.5, link=sm.families.links.Log())
    return smf.glm(FORMULE, data=donnees, family=famille).fit()


def titre(t: str) -> None:
    print("\n" + "=" * 78 + f"\n{t}\n" + "=" * 78)


def lisible(nom: str) -> str:
    """« C(tranche_age, Treatment(40))[T.80] » → « tranche_age = 80 »."""
    if nom == "Intercept":
        return "base (40-49 ans, Île-de-France, Essentiel)"
    variable = nom.split("(")[1].split(",")[0]
    modalite = nom.split("[T.")[1].rstrip("]")
    return f"{variable} = {modalite}"


def main() -> None:
    pf = duckdb.sql(f"SELECT * FROM '{PORTEFEUILLE.as_posix()}'").df()

    # ------------------------------------------------------------------ 1
    titre("1) Les coefficients du tarif (« relativités »)")
    glm = estimer(pf)
    coefs = pd.DataFrame({
        "coefficient": np.exp(glm.params),
        "borne_basse_95": np.exp(glm.conf_int()[0]),
        "borne_haute_95": np.exp(glm.conf_int()[1]),
    })
    coefs.index = [lisible(n) for n in coefs.index]
    print("La base est en euros par an ; les autres lignes sont des multiplicateurs.\n")
    print(coefs.round(2).to_string())
    COEFS.parent.mkdir(parents=True, exist_ok=True)
    coefs.to_csv(COEFS, sep=";")

    # ------------------------------------------------------------------ 2
    titre("2) Équilibre : le modèle prévoit-il le bon montant total ?")
    pf["prime_glm"] = glm.predict(pf)
    print(f"Remboursé observé : {pf['rembourse_total'].sum() / 1e6:.2f} M€")
    print(f"Prévu par le GLM  : {pf['prime_glm'].sum() / 1e6:.2f} M€")

    # ------------------------------------------------------------------ 3
    titre("3) Stabilité : le test des deux moitiés, GLM contre moyennes par case")
    cases = pf.groupby(CASE).size().rename("nb_assures").reset_index()
    rng = np.random.default_rng(1)  # même découpage qu'à l'étape 5
    moitie = rng.integers(0, 2, size=len(pf))

    prix_glm, prix_moy = [], []
    for k in (0, 1):
        sous = pf[moitie == k]
        prix_glm.append(estimer(sous).predict(cases))
        prix_moy.append(cases.merge(sous.groupby(CASE)["rembourse_total"].mean().reset_index(),
                                    on=CASE, how="left")["rembourse_total"])

    def ecart(a, b):
        return 100 * (a - b).abs() / ((a + b) / 2)

    cases["ecart_glm"] = ecart(prix_glm[0], prix_glm[1])
    cases["ecart_moyennes"] = ecart(prix_moy[0], prix_moy[1])
    cases["taille"] = pd.cut(cases["nb_assures"], [0, 100, 300, 1000, np.inf],
                             labels=["< 100", "100-300", "300-1000", "> 1000"])
    print("Écart moyen entre les deux moitiés, selon la taille de la case (%) :")
    print(cases.groupby("taille", observed=True)[["ecart_moyennes", "ecart_glm"]].mean().round(0).to_string())

    # ------------------------------------------------------------------ 4
    titre("4) Le tarif GLM de la Bretagne (€ par an), à comparer avec l'étape 5")
    cases["prime_pure_glm"] = glm.predict(cases)
    bzh = cases[cases["region"] == 53].pivot(index="tranche_age", columns="formule", values="prime_pure_glm")
    print(bzh.reindex(columns=["Essentiel", "Confort", "Premium"]).round(0).to_string())

    sortie = cases[CASE + ["nb_assures", "prime_pure_glm"]]
    duckdb.sql(f"COPY (SELECT * FROM sortie) TO '{SORTIE.as_posix()}' (FORMAT parquet)")
    print(f"\nCoefficients : {COEFS}\nPrimes pures par case : {SORTIE}")


if __name__ == "__main__":
    main()
