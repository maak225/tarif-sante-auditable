"""
Étape 6 (suite) — Le GLM passe-t-il à côté de quelque chose ? Comparaison avec un gradient boosting.

Principe d'une comparaison honnête :
  - on coupe le portefeuille en deux : 80 % pour ENTRAÎNER les modèles, 20 % pour les TESTER ;
  - les assurés de test n'ont jamais été vus par les modèles : on mesure ainsi leur capacité
    à prévoir le coût de NOUVEAUX assurés, et non à « réciter » ceux qu'ils connaissent ;
  - les deux modèles reçoivent les mêmes variables (âge, région, formule ; jamais le sexe).

Le gradient boosting construit des centaines de petits arbres de décision, chacun corrigeant
les erreurs des précédents. Il ne suppose AUCUNE structure : si l'effet de l'âge est différent
selon la formule (une « interaction »), il peut le trouver tout seul. Le GLM, lui, ne le peut pas.

Le script affiche :
  1. la qualité de prévision des deux modèles sur les assurés de test (la « déviance ») ;
  2. un test de classement : chaque modèle range-t-il bien les assurés du moins au plus coûteux ?
  3. les cases où les deux modèles sont le plus en désaccord — pour comprendre ce que voit le boosting ;
  4. l'effet de l'âge selon la formule, vu par chaque modèle.

Version 2 : on ajoute un troisième modèle, le GLM AVEC une interaction âge × formule,
pour vérifier s'il rattrape le boosting tout en restant un tableau de coefficients lisible.

Lancement :
    python src/tarification/10_comparaison_ml.py
"""

from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
import statsmodels.api as sm
import statsmodels.formula.api as smf
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.metrics import mean_tweedie_deviance

PORTEFEUILLE = Path("data/processed/portefeuille.parquet")
VARIABLES = ["tranche_age", "region", "formule"]
FORMULE_GLM = (
    "rembourse_total ~ C(tranche_age, Treatment(40)) + C(region, Treatment(11))"
    " + C(formule, Treatment('Essentiel'))"
)
# Même GLM + une INTERACTION âge × formule : l'effet de l'âge peut être différent selon la formule.
FORMULE_GLM_INTER = (
    "rembourse_total ~ C(tranche_age, Treatment(40)) * C(formule, Treatment('Essentiel'))"
    " + C(region, Treatment(11))"
)


def titre(t: str) -> None:
    print("\n" + "=" * 78 + f"\n{t}\n" + "=" * 78)


def preparer_ml(df: pd.DataFrame) -> pd.DataFrame:
    """Le boosting veut des nombres : on code la formule et on marque région/formule comme catégories."""
    x = df[VARIABLES].copy()
    x["formule"] = x["formule"].map({"Essentiel": 0, "Confort": 1, "Premium": 2})
    return x


def main() -> None:
    pf = duckdb.sql(f"SELECT * FROM '{PORTEFEUILLE.as_posix()}'").df()
    rng = np.random.default_rng(7)
    test = rng.random(len(pf)) < 0.20
    app, val = pf[~test].copy(), pf[test].copy()
    print(f"Assurés d'entraînement : {len(app):,}   Assurés de test : {len(val):,}")

    # --- Modèle 1 : le GLM (le même qu'au script 09)
    famille = sm.families.Tweedie(var_power=1.5, link=sm.families.links.Log())
    glm = smf.glm(FORMULE_GLM, data=app, family=famille).fit()
    glmi = smf.glm(FORMULE_GLM_INTER, data=app, family=famille).fit()
    print(f"GLM simple : {len(glm.params)} coefficients ; GLM avec interaction : {len(glmi.params)} coefficients.")

    # --- Modèle 2 : le gradient boosting
    #   loss="poisson" : adaptée à des montants positifs avec beaucoup de zéros (comme Tweedie) ;
    #   categorical_features : la région et la formule sont des catégories, pas des quantités ;
    #   early_stopping : le modèle s'arrête quand il ne progresse plus, pour ne pas « apprendre le bruit ».
    gbm = HistGradientBoostingRegressor(
        loss="poisson", learning_rate=0.05, max_iter=500, max_leaf_nodes=15,
        min_samples_leaf=200, categorical_features=[False, True, True],
        early_stopping=True, validation_fraction=0.15, random_state=0,
    ).fit(preparer_ml(app), app["rembourse_total"])
    print(f"Le boosting s'est arrêté après {gbm.n_iter_} arbres.")

    val["pred_glm"] = glm.predict(val)
    val["pred_glmi"] = glmi.predict(val)
    val["pred_gbm"] = gbm.predict(preparer_ml(val))
    val["pred_moyenne"] = app["rembourse_total"].mean()  # repère : même prix pour tout le monde

    # ------------------------------------------------------------------ 1
    titre("1) Qualité de prévision sur les assurés de TEST (déviance : plus c'est bas, mieux c'est)")
    dev = {m: mean_tweedie_deviance(val["rembourse_total"], val[f"pred_{m}"], power=1.5)
           for m in ["moyenne", "glm", "glmi", "gbm"]}
    gain = lambda m: 100 * (dev["moyenne"] - dev[m]) / dev["moyenne"]
    print(f"Prix unique pour tous : déviance {dev['moyenne']:.1f}")
    print(f"GLM                   : déviance {dev['glm']:.1f}   (gain {gain('glm'):.2f} % par rapport au prix unique)")
    print(f"GLM + interaction     : déviance {dev['glmi']:.1f}   (gain {gain('glmi'):.2f} %)")
    print(f"Gradient boosting     : déviance {dev['gbm']:.1f}   (gain {gain('gbm'):.2f} %)")

    # ------------------------------------------------------------------ 2
    titre("2) Classement : coût réel moyen des assurés de test, rangés en 10 groupes selon la prévision")
    for m in ["glm", "glmi", "gbm"]:
        groupe = pd.qcut(val[f"pred_{m}"].rank(method="first"), 10, labels=range(1, 11))
        val[f"decile_{m}"] = groupe
    lift = pd.DataFrame({
        "GLM_reel": val.groupby("decile_glm", observed=True)["rembourse_total"].mean(),
        "GLM_prevu": val.groupby("decile_glm", observed=True)["pred_glm"].mean(),
        "GLMi_reel": val.groupby("decile_glmi", observed=True)["rembourse_total"].mean(),
        "GLMi_prevu": val.groupby("decile_glmi", observed=True)["pred_glmi"].mean(),
        "GBM_reel": val.groupby("decile_gbm", observed=True)["rembourse_total"].mean(),
        "GBM_prevu": val.groupby("decile_gbm", observed=True)["pred_gbm"].mean(),
    }).round(0)
    lift.index.name = "groupe (1 = moins cher)"
    print(lift.to_string())
    print("Lecture : un bon modèle donne un coût réel qui monte régulièrement du groupe 1 au groupe 10,")
    print("et un coût prévu proche du coût réel dans chaque groupe.")

    # ------------------------------------------------------------------ 3
    titre("3) Les 10 cases où les deux modèles sont le plus en désaccord")
    cases = pf.groupby(VARIABLES).size().rename("nb_assures").reset_index()
    cases["glm"] = glm.predict(cases)
    cases["glm_inter"] = glmi.predict(cases)
    cases["gbm"] = gbm.predict(preparer_ml(cases))
    cases["reel_moyen"] = cases.merge(pf.groupby(VARIABLES)["rembourse_total"].mean().reset_index(),
                                      on=VARIABLES)["rembourse_total"]
    cases["ecart_pct"] = 100 * (cases["gbm"] - cases["glm"]) / cases["glm"]
    print(cases.reindex(cases["ecart_pct"].abs().sort_values(ascending=False).index)
          .head(10).round(0).to_string(index=False))
    print("Lecture : si le boosting s'écarte du GLM là où les cases sont grandes et que le coût réel")
    print("lui donne raison, c'est une vraie interaction ; dans de petites cases, c'est peut-être du bruit.")

    # ------------------------------------------------------------------ 4
    titre("4) L'effet de l'âge selon la formule (coût à 80 ans et + / coût à 40-49 ans, toutes régions)")
    poids_region = pf["region"].value_counts(normalize=True)
    lignes = []
    for f in ["Essentiel", "Confort", "Premium"]:
        ratio = {}
        for m in ["glm", "glm_inter", "gbm"]:
            sel = cases[cases["formule"] == f].set_index(["tranche_age", "region"])[m]
            moy = lambda a: (sel.loc[a] * poids_region).sum()
            ratio[m] = moy(80) / moy(40)
        lignes.append((f, round(ratio["glm"], 2), round(ratio["glm_inter"], 2), round(ratio["gbm"], 2)))
    print(pd.DataFrame(lignes, columns=["formule", "GLM", "GLM_interaction", "boosting"]).to_string(index=False))
    print("Lecture : le GLM impose le même rapport pour toutes les formules (c'est son hypothèse) ;")
    print("le boosting peut trouver des rapports différents.")


if __name__ == "__main__":
    main()
