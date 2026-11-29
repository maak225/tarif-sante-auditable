"""
Étape 7 — Du modèle au prix vendu : le tarif commercial.

On part du GLM retenu à l'étape 6 (Tweedie, interaction âge × formule) et on applique
quatre opérations, dans cet ordre :

  1. ÉQUILIBRE   : le total des primes pures doit être EXACTEMENT égal au total observé ;
  2. PROJECTION  : les coûts observés datent de 2024 ; le tarif s'appliquera en 2027.
                   On les fait évoluer au rythme de la hausse des remboursements des complémentaires ;
  3. CHARGEMENTS : on ajoute les frais de l'assureur et une marge → prime hors taxe ;
                   puis la taxe sur les contrats santé → prime toutes taxes comprises ;
  4. GRILLE      : prix MENSUEL par profil, arrondi, prêt à être publié.

Toutes les hypothèses sont regroupées ci-dessous, avec leur source : c'est ce qu'un
auditeur ou un régulateur demandera en premier.

Résultats :
  data/processed/grille_tarifaire.csv et .xlsx  (une ligne par profil)
  data/processed/coefficients_tarif.xlsx        (le tarif sous forme de coefficients)

Lancement :
    python src/tarification/11_tarif_commercial.py
"""

from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
import statsmodels.api as sm
import statsmodels.formula.api as smf

PORTEFEUILLE = Path("data/processed/portefeuille.parquet")
SORTIE = Path("data/processed")
CASE = ["tranche_age", "region", "formule"]
FORMULES = ["Essentiel", "Confort", "Premium"]

# ------------------------------------------------------------------ HYPOTHÈSES
ANNEE_DONNEES = 2024
ANNEE_TARIF = 2027
# Hausse annuelle des remboursements des complémentaires : +5,4 % en 2024, +6,4 % en 2023
# (DREES, rapport 2025 sur la situation financière des organismes complémentaires). On retient 5 %.
DERIVE_ANNUELLE = 0.05
# Frais de gestion des contrats individuels : 20,8 % des cotisations en 2024 (même source).
TAUX_FRAIS = 0.21
# Marge de sécurité et de résultat : hypothèse du projet.
TAUX_MARGE = 0.03
# Taxe de solidarité additionnelle (TSA) des contrats responsables : 13,27 % (taux à vérifier
# chaque année : la fiscalité des complémentaires change souvent).
TAUX_TSA = 0.1327
ARRONDI = 0.10  # prix mensuel arrondi aux 10 centimes

FORMULE_GLM = (
    "rembourse_total ~ C(tranche_age, Treatment(40)) * C(formule, Treatment('Essentiel'))"
    " + C(region, Treatment(11))"
)


def titre(t: str) -> None:
    print("\n" + "=" * 78 + f"\n{t}\n" + "=" * 78)


def main() -> None:
    pf = duckdb.sql(f"SELECT * FROM '{PORTEFEUILLE.as_posix()}'").df()
    famille = sm.families.Tweedie(var_power=1.5, link=sm.families.links.Log())
    glm = smf.glm(FORMULE_GLM, data=pf, family=famille).fit()

    # Toutes les combinaisons possibles (même celles absentes du portefeuille)
    grille = pd.MultiIndex.from_product(
        [sorted(pf["tranche_age"].unique()), sorted(pf["region"].unique()), FORMULES], names=CASE
    ).to_frame(index=False)
    effectifs = pf.groupby(CASE).size().rename("nb_assures")
    grille = grille.merge(effectifs.reset_index(), on=CASE, how="left").fillna({"nb_assures": 0})

    # ------------------------------------------------------------------ 1
    titre("1) Équilibre")
    prevu = glm.predict(pf).sum()
    observe = pf["rembourse_total"].sum()
    k_equilibre = observe / prevu
    print(f"Observé {observe / 1e6:.3f} M€, prévu {prevu / 1e6:.3f} M€ → coefficient d'équilibre {k_equilibre:.4f}")
    grille["prime_pure_2024"] = glm.predict(grille) * k_equilibre

    # ------------------------------------------------------------------ 2
    titre(f"2) Projection {ANNEE_DONNEES} → {ANNEE_TARIF}")
    n = ANNEE_TARIF - ANNEE_DONNEES
    k_projection = (1 + DERIVE_ANNUELLE) ** n
    print(f"{n} ans à +{DERIVE_ANNUELLE:.0%} par an → coefficient de projection {k_projection:.4f}")
    grille[f"prime_pure_{ANNEE_TARIF}"] = grille["prime_pure_2024"] * k_projection

    # ------------------------------------------------------------------ 3
    titre("3) Chargements et taxe")
    chargements = TAUX_FRAIS + TAUX_MARGE
    print(f"Frais {TAUX_FRAIS:.0%} + marge {TAUX_MARGE:.0%} = {chargements:.0%} de la prime hors taxe")
    print(f"→ prime HT = prime pure / (1 − {chargements:.2f})   |   S/P visé = {1 - chargements:.0%}")
    print(f"→ prime TTC = prime HT × (1 + TSA {TAUX_TSA:.2%})")
    grille["prime_ht_annuelle"] = grille[f"prime_pure_{ANNEE_TARIF}"] / (1 - chargements)
    grille["prime_ttc_annuelle"] = grille["prime_ht_annuelle"] * (1 + TAUX_TSA)

    # ------------------------------------------------------------------ 4
    titre("4) Grille mensuelle arrondie")
    grille["prix_mensuel_ttc"] = np.round(grille["prime_ttc_annuelle"] / 12 / ARRONDI) * ARRONDI
    ttc_avant = (grille["prime_ttc_annuelle"] * grille["nb_assures"]).sum()
    ttc_apres = (grille["prix_mensuel_ttc"] * 12 * grille["nb_assures"]).sum()
    print(f"Effet de l'arrondi sur l'encaissement total : {100 * (ttc_apres / ttc_avant - 1):+.3f} %")

    # Contrôle final sur le portefeuille : S/P prévisionnel = sinistres projetés / primes HT
    sp = (grille[f"prime_pure_{ANNEE_TARIF}"] * grille["nb_assures"]).sum() / \
         (grille["prime_ht_annuelle"] * grille["nb_assures"]).sum()
    cotis_moy = ttc_apres / grille["nb_assures"].sum() / 12
    print(f"S/P prévisionnel du portefeuille : {sp:.1%}")
    print(f"Cotisation moyenne : {cotis_moy:.2f} € TTC par mois et par assuré")

    print("\nPrix mensuel TTC moyen par formule (€) :")
    moy = grille.groupby("formule").apply(
        lambda g: (g["prix_mensuel_ttc"] * g["nb_assures"]).sum() / g["nb_assures"].sum(),
        include_groups=False,
    )
    print(moy.reindex(FORMULES).round(2).to_string())

    print("\nExemple — grille de la Bretagne (€ TTC par mois) :")
    bzh = grille[grille["region"] == 53].pivot(index="tranche_age", columns="formule", values="prix_mensuel_ttc")
    print(bzh.reindex(columns=FORMULES).to_string())

    # ------------------------------------------------------------------ Coefficients lisibles
    # Le même tarif, écrit comme un assureur le publie : base × âge (selon la formule) × région.
    prix = grille.set_index(CASE)["prime_ttc_annuelle"] / 12
    base = prix.loc[(40, 11, "Essentiel")]
    coef_formule = pd.Series({f: prix.loc[(40, 11, f)] / base for f in FORMULES}, name="coefficient")
    coef_age = pd.DataFrame({f: {a: prix.loc[(a, 11, f)] / prix.loc[(40, 11, f)]
                                 for a in sorted(pf["tranche_age"].unique())} for f in FORMULES})
    coef_region = pd.Series({r: prix.loc[(40, r, "Essentiel")] / base
                             for r in sorted(pf["region"].unique())}, name="coefficient")
    print(f"\nLe tarif en coefficients : base {base:.2f} € TTC/mois (40-49 ans, Île-de-France, Essentiel)")
    print("Coefficients d'âge, par formule :")
    print(coef_age.round(3).to_string())

    # ------------------------------------------------------------------ Export
    colonnes = CASE + ["nb_assures", "prime_pure_2024", f"prime_pure_{ANNEE_TARIF}",
                       "prime_ht_annuelle", "prime_ttc_annuelle", "prix_mensuel_ttc"]
    grille[colonnes].round(2).to_csv(SORTIE / "grille_tarifaire.csv", sep=";", index=False)
    grille[colonnes].round(2).to_excel(SORTIE / "grille_tarifaire.xlsx", index=False)
    hypotheses = pd.DataFrame({
        "hypothese": ["Année des données", "Année du tarif", "Dérive annuelle", "Frais", "Marge", "TSA",
                      "Coefficient d'équilibre", "Coefficient de projection"],
        "valeur": [ANNEE_DONNEES, ANNEE_TARIF, DERIVE_ANNUELLE, TAUX_FRAIS, TAUX_MARGE, TAUX_TSA,
                   round(k_equilibre, 4), round(k_projection, 4)],
    })
    with pd.ExcelWriter(SORTIE / "coefficients_tarif.xlsx") as xl:
        hypotheses.to_excel(xl, sheet_name="hypotheses", index=False)
        pd.DataFrame({"base_ttc_mensuelle": [round(base, 2)]}).to_excel(xl, sheet_name="base", index=False)
        coef_formule.round(4).to_frame().to_excel(xl, sheet_name="formule")
        coef_age.round(4).to_excel(xl, sheet_name="age_par_formule")
        coef_region.round(4).to_frame().to_excel(xl, sheet_name="region")
    print(f"\nGrille : {SORTIE / 'grille_tarifaire.xlsx'}   Coefficients : {SORTIE / 'coefficients_tarif.xlsx'}")


if __name__ == "__main__":
    main()
