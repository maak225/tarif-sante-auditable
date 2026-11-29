"""
Étape 9 — Ajuster le tarif sous contraintes commerciales, par programmation linéaire.

Le tarif statistique (étape 7) suit les données au plus près. Mais un tarif doit aussi être
ACCEPTABLE pour les clients et COHÉRENT pour les commerciaux. On impose donc des règles :

  R1. Courbe d'âge croissante à partir de 20 ans : le prix ne baisse jamais en vieillissant
      (à l'étape 7, Essentiel baissait après 80 ans, Confort aussi un peu).
  R2. Cohérence de gamme : à âge égal, Confort coûte au moins 10 % de plus qu'Essentiel,
      et Premium au moins 10 % de plus que Confort.
  R3. Écart d'âge plafonné : dans une formule, un assuré de 80 ans et plus ne paie pas plus de
      3 fois le prix d'un assuré de 20-29 ans.
  R4. Équilibre : l'encaissement total ne change pas (le S/P visé reste 76 %).

Problème d'optimisation : trouver les prix qui respectent R1 à R4 en s'éloignant LE MOINS
POSSIBLE du tarif statistique. On mesure cet éloignement en euros de cotisations déplacées :

    minimiser   Σ  W[a,f] × | x[a,f] − p0[a,f] |
    où  x[a,f]  = nouveau prix mensuel (âge a, formule f, en Île-de-France)
        p0[a,f] = prix statistique de l'étape 7
        W[a,f]  = poids : nombre d'assurés concernés (corrigé de leur coefficient de région)

La valeur absolue n'est pas linéaire : on l'écrit avec deux variables positives
(x − p0 = écart_haut − écart_bas). Le problème devient un PROGRAMME LINÉAIRE, résolu
par l'algorithme HiGHS (simplexe / points intérieurs) — votre cours d'optimisation.

Les coefficients de région ne changent pas : le prix d'un profil = x[a,f] × coefficient de région.

Résultat : data/processed/grille_tarifaire_optimisee.csv (même format que la grille de l'étape 7,
pour pouvoir la passer telle quelle dans le script d'audit).

Lancement :
    python src/tarification/13_optimisation_tarif.py
"""

from pathlib import Path

import numpy as np
import pandas as pd
from scipy.optimize import linprog

GRILLE = Path("data/processed/grille_tarifaire.csv")
SORTIE = Path("data/processed/grille_tarifaire_optimisee.csv")
FORMULES = ["Essentiel", "Confort", "Premium"]
REGION_REF = 11

# ------------------------------------------------------------------ RÈGLES (paramètres)
AGE_DEBUT_CROISSANCE = 20   # R1 : la courbe doit croître à partir de cette tranche
ECART_GAMME_MIN = 0.10      # R2 : +10 % minimum d'une formule à la suivante
RATIO_AGE_MAX = 3.0         # R3 : prix 80 ans et + ≤ 3 × prix 20-29 ans
ARRONDI = 0.10


def titre(t: str) -> None:
    print("\n" + "=" * 78 + f"\n{t}\n" + "=" * 78)


def main() -> None:
    g = pd.read_csv(GRILLE, sep=";")
    g["prix_exact"] = g["prime_ttc_annuelle"] / 12  # avant arrondi
    ages = sorted(g["tranche_age"].unique())

    # Coefficients de région (exacts, puisque le tarif est multiplicatif)
    ref = g[(g["tranche_age"] == 40) & (g["formule"] == "Essentiel")].set_index("region")["prix_exact"]
    coef_region = ref / ref.loc[REGION_REF]
    g["coef_region"] = g["region"].map(coef_region)

    # Prix de référence p0[a,f] (Île-de-France) et poids W[a,f]
    p0 = g[g["region"] == REGION_REF].set_index(["tranche_age", "formule"])["prix_exact"]
    W = (g["nb_assures"] * g["coef_region"]).groupby([g["tranche_age"], g["formule"]]).sum()

    cles = [(a, f) for f in FORMULES for a in ages]
    n = len(cles)
    idx = {k: i for i, k in enumerate(cles)}
    # Variables : x (n), écart_haut (n), écart_bas (n)
    X, H, B = 0, n, 2 * n
    nb_var = 3 * n

    # Objectif : Σ W × (écart_haut + écart_bas)
    c = np.zeros(nb_var)
    for k, i in idx.items():
        c[H + i] = c[B + i] = W.loc[k]

    A_eq, b_eq, A_ub, b_ub = [], [], [], []

    # Lien : x − écart_haut + écart_bas = p0
    for k, i in idx.items():
        ligne = np.zeros(nb_var)
        ligne[X + i], ligne[H + i], ligne[B + i] = 1, -1, 1
        A_eq.append(ligne); b_eq.append(p0.loc[k])

    # R4 : encaissement inchangé   Σ W x = Σ W p0
    ligne = np.zeros(nb_var)
    for k, i in idx.items():
        ligne[X + i] = W.loc[k]
    A_eq.append(ligne); b_eq.append(sum(W.loc[k] * p0.loc[k] for k in cles))

    for f in FORMULES:
        # R1 : x[a] ≤ x[a suivant] à partir de AGE_DEBUT_CROISSANCE
        suite = [a for a in ages if a >= AGE_DEBUT_CROISSANCE]
        for a1, a2 in zip(suite, suite[1:]):
            ligne = np.zeros(nb_var)
            ligne[X + idx[(a1, f)]], ligne[X + idx[(a2, f)]] = 1, -1
            A_ub.append(ligne); b_ub.append(0)
        # R3 : x[80] ≤ RATIO × x[20]
        ligne = np.zeros(nb_var)
        ligne[X + idx[(max(ages), f)]], ligne[X + idx[(20, f)]] = 1, -RATIO_AGE_MAX
        A_ub.append(ligne); b_ub.append(0)

    # R2 : (1 + écart) × x[a, formule inférieure] ≤ x[a, formule supérieure]
    for a in ages:
        for bas, haut in [("Essentiel", "Confort"), ("Confort", "Premium")]:
            ligne = np.zeros(nb_var)
            ligne[X + idx[(a, bas)]], ligne[X + idx[(a, haut)]] = 1 + ECART_GAMME_MIN, -1
            A_ub.append(ligne); b_ub.append(0)

    res = linprog(c, A_ub=np.array(A_ub), b_ub=b_ub, A_eq=np.array(A_eq), b_eq=b_eq,
                  bounds=[(0, None)] * nb_var, method="highs")

    titre("1) Résolution du programme linéaire")
    print(f"Statut : {res.message}")
    print(f"{nb_var} variables, {len(b_eq)} égalités, {len(b_ub)} inégalités")
    if not res.success:
        print("⚠️  Aucun tarif ne respecte toutes les règles : assouplissez un paramètre.")
        return
    x = pd.Series(res.x[X:X + n], index=pd.MultiIndex.from_tuples(cles, names=["tranche_age", "formule"]))
    total = (W * p0).sum()
    print(f"Cotisations déplacées : {res.fun:,.0f} € par mois sur {total:,.0f} € "
          f"({100 * res.fun / total:.2f} % de l'encaissement)")

    titre("2) Prix mensuel TTC en Île-de-France : avant → après")
    comp = pd.DataFrame({"avant": p0, "apres": x}).unstack("formule")
    for f in FORMULES:
        comp[("variation_%", f)] = 100 * (comp[("apres", f)] / comp[("avant", f)] - 1)
    affichage = pd.concat({f: comp.xs(f, axis=1, level=1)[["avant", "apres", "variation_%"]] for f in FORMULES}, axis=1)
    print(affichage.round(1).to_string())

    titre("3) Vérification des règles")
    ok = True
    for f in FORMULES:
        suite = [x[(a, f)] for a in ages if a >= AGE_DEBUT_CROISSANCE]
        croissant = all(b >= a - 1e-6 for a, b in zip(suite, suite[1:]))
        ratio = x[(max(ages), f)] / x[(20, f)]
        print(f"  {f:<10} courbe croissante dès 20 ans : {'oui' if croissant else 'NON'}"
              f"   |   80+ / 20-29 ans = {ratio:.2f} (max {RATIO_AGE_MAX})")
        ok &= croissant and ratio <= RATIO_AGE_MAX + 1e-6
    ecarts = min(min(x[(a, "Confort")] / x[(a, "Essentiel")], x[(a, "Premium")] / x[(a, "Confort")]) for a in ages)
    print(f"  Plus petit écart entre deux formules voisines : +{100 * (ecarts - 1):.1f} % (min {100 * ECART_GAMME_MIN:.0f} %)")
    print(f"  Encaissement : avant {total:,.0f} €, après {(W * x).sum():,.0f} € par mois")

    # Nouvelle grille, même format que celle de l'étape 7
    g["prix_exact_opt"] = [x[(a, f)] * cr for a, f, cr in zip(g["tranche_age"], g["formule"], g["coef_region"])]
    g["prime_ttc_annuelle"] = g["prix_exact_opt"] * 12
    g["prix_mensuel_ttc"] = np.round(g["prix_exact_opt"] / ARRONDI) * ARRONDI

    titre("4) Qui paie la différence ? Variation de la prime facturée par rapport au tarif statistique (%)")
    # La prime pure facturée change dans la même proportion que le prix
    facteur = g["prix_exact_opt"] / g["prix_exact"]
    g["prime_pure_2024_opt"] = g["prime_pure_2024"] * facteur
    w = g["nb_assures"]
    tab = pd.DataFrame({
        "avant": (g["prime_pure_2024"] * w).groupby([g["formule"], g["tranche_age"]]).sum(),
        "apres": (g["prime_pure_2024_opt"] * w).groupby([g["formule"], g["tranche_age"]]).sum(),
    })
    tab["variation_prime_%"] = 100 * (tab["apres"] / tab["avant"] - 1)
    print(tab["variation_prime_%"].unstack("formule").reindex(columns=FORMULES).round(1).to_string())
    print("Lecture : un chiffre positif = ce groupe paie désormais PLUS que son coût statistique ;")
    print("il finance les groupes dont le chiffre est négatif. Chaque règle commerciale a un coût.")

    g["prime_pure_2024"] = g["prime_pure_2024_opt"]  # pour que l'audit compare au prix réellement facturé
    colonnes = ["tranche_age", "region", "formule", "nb_assures", "prime_pure_2024",
                "prime_ttc_annuelle", "prix_mensuel_ttc"]
    g[colonnes].round(2).to_csv(SORTIE, sep=";", index=False)
    print(f"\nGrille optimisée : {SORTIE}")
    print("Pour l'auditer : python src/audit/12_audit_tarif.py data/processed/grille_tarifaire_optimisee.csv")


if __name__ == "__main__":
    main()
