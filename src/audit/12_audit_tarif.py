"""
Étape 8 — Auditer un tarif santé : équité entre femmes et hommes, et explicabilité.

Ce script est conçu pour auditer N'IMPORTE QUEL tarif, pas seulement le nôtre. Il suffit de lui
fournir :
  - un portefeuille d'assurés (avec le sexe, qui ne sert QU'AU contrôle) ;
  - une grille tarifaire : les variables du tarif + un prix par profil.

Il répond aux questions qu'un régulateur posera (AI Act, article 10 : détecter les biais) :
  1. ÉCART DE PRIX     — les femmes et les hommes paient-ils en moyenne la même chose ?
  2. DÉCOMPOSITION     — d'où vient l'écart : de l'âge, de la formule, de la région ?
  3. VARIABLES PROXY   — les variables du tarif permettent-elles de deviner le sexe ?
  4. MUTUALISATION     — chaque sexe paie-t-il selon son coût, ou l'un finance-t-il l'autre ?
  5. EXPLICABILITÉ     — peut-on expliquer à un assuré, chiffre par chiffre, le prix qu'il paie ?

Résultat : data/processed/rapport_audit_<nom de la grille>.md (les chiffres clés, prêts pour le rapport final).

Lancement :
    python src/audit/12_audit_tarif.py                                   (grille de l'étape 7)
    python src/audit/12_audit_tarif.py data/processed/grille_tarifaire_optimisee.csv
"""

import sys
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import cross_val_score
from sklearn.preprocessing import OneHotEncoder

# ------------------------------------------------------------------ PARAMÈTRES (à changer pour un autre tarif)
PORTEFEUILLE = Path("data/processed/portefeuille.parquet")
# La grille à auditer peut être donnée en argument (sinon : la grille de l'étape 7)
GRILLE = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("data/processed/grille_tarifaire.csv")
VARIABLES_TARIF = ["tranche_age", "region", "formule"]  # les variables utilisées par le tarif
PRIX = "prix_mensuel_ttc"                               # le prix payé par l'assuré
PRIME_PURE = "prime_pure_2024"                          # le coût attendu, même année que les coûts observés
COUT_OBSERVE = "rembourse_total"                        # ce que l'assuré a réellement coûté
VARIABLE_PROTEGEE = "sexe"                              # 1 = homme, 2 = femme
RAPPORT = Path("data/processed") / f"rapport_audit_{GRILLE.stem}.md"


def titre(t: str) -> None:
    print("\n" + "=" * 78 + f"\n{t}\n" + "=" * 78)


def prix_moyen(df: pd.DataFrame, poids=None) -> float:
    return float(np.average(df[PRIX], weights=poids))


def main() -> None:
    pf = duckdb.sql(f"SELECT * FROM '{PORTEFEUILLE.as_posix()}'").df()
    grille = pd.read_csv(GRILLE, sep=";")
    df = pf.merge(grille[VARIABLES_TARIF + [PRIX, PRIME_PURE]], on=VARIABLES_TARIF, how="left")
    assert df[PRIX].notna().all(), "Des assurés n'ont pas de prix : la grille ne couvre pas tous les profils."
    femmes, hommes = df[df[VARIABLE_PROTEGEE] == 2], df[df[VARIABLE_PROTEGEE] == 1]
    lignes_rapport = []

    # ------------------------------------------------------------------ 1
    titre("1) Écart de prix moyen entre femmes et hommes")
    pf_, ph_ = prix_moyen(femmes), prix_moyen(hommes)
    ecart = 100 * (pf_ / ph_ - 1)
    print(f"Femmes : {pf_:.2f} € par mois   Hommes : {ph_:.2f} € par mois   Écart : {ecart:+.1f} %")
    lignes_rapport.append(f"- Écart de prix moyen femmes / hommes : **{ecart:+.1f} %** "
                          f"({pf_:.2f} € contre {ph_:.2f} € par mois)")

    # ------------------------------------------------------------------ 2
    titre("2) D'où vient l'écart ? On donne aux hommes, pas à pas, la composition des femmes")
    # Principe (« repondération ») : on recalcule le prix moyen des hommes comme s'ils avaient
    # la même répartition que les femmes selon une ou plusieurs variables. Ce qu'il reste d'écart
    # ne vient pas de ces variables.
    etapes = [[], ["tranche_age"], ["tranche_age", "formule"], VARIABLES_TARIF]
    noms = ["écart brut", "à âge égal", "à âge et formule égaux", "à profil tarifaire égal"]
    resultats = []
    for vars_, nom in zip(etapes, noms):
        if not vars_:
            poids = None
        else:
            part_f = femmes.groupby(vars_).size() / len(femmes)
            part_h = hommes.groupby(vars_).size() / len(hommes)
            ratio = (part_f / part_h).rename("w")
            poids = hommes.merge(ratio.reset_index(), on=vars_, how="left")["w"].fillna(0).to_numpy()
        e = 100 * (pf_ / prix_moyen(hommes, poids) - 1)
        resultats.append((nom, round(e, 1)))
        print(f"  {nom:<25} {e:+.1f} %")
    print("Lecture : ce qui disparaît d'une ligne à l'autre est expliqué par la variable ajoutée.")
    print("À profil tarifaire égal, l'écart DOIT être nul : le tarif ne dépend pas du sexe.")
    lignes_rapport.append("- Décomposition de l'écart : " + " ; ".join(f"{n} {e:+.1f} %" for n, e in resultats))

    # ------------------------------------------------------------------ 3
    titre("3) Variables proxy : peut-on deviner le sexe à partir des variables du tarif ?")
    # On entraîne un modèle qui essaie de deviner le sexe. Sa réussite se mesure par l'AUC :
    # 0,5 = pas mieux que pile ou face (aucune information) ; 1 = devine parfaitement.
    y = (df[VARIABLE_PROTEGEE] == 2).astype(int)
    auc = {}
    for nom, vars_ in [("toutes les variables du tarif", VARIABLES_TARIF)] + [(v, [v]) for v in VARIABLES_TARIF]:
        x = OneHotEncoder(handle_unknown="ignore").fit_transform(df[vars_].astype(str))
        auc[nom] = cross_val_score(LogisticRegression(max_iter=1000), x, y, cv=5, scoring="roc_auc").mean()
        print(f"  AUC avec {nom:<30} : {auc[nom]:.3f}")
    print("Lecture : proche de 0,5 → la variable ne révèle presque rien du sexe ; au-delà de 0,6 environ,")
    print("elle commence à servir de « proxy » et mérite une justification.")
    lignes_rapport.append(f"- Capacité des variables du tarif à deviner le sexe : AUC **{auc['toutes les variables du tarif']:.3f}** "
                          f"(âge {auc['tranche_age']:.3f}, région {auc['region']:.3f}, formule {auc['formule']:.3f})")

    # ------------------------------------------------------------------ 4
    titre("4) Mutualisation : chaque sexe paie-t-il selon son coût ?")
    # On compare le coût réellement observé à la prime pure facturée (même année, sans frais).
    # Ratio > 100 % : ce groupe coûte plus qu'il ne paie (il est financé par l'autre).
    tab = df.groupby(VARIABLE_PROTEGEE).agg(cout_observe=(COUT_OBSERVE, "mean"),
                                            prime_pure_facturee=(PRIME_PURE, "mean"))
    tab["cout_sur_prime"] = 100 * tab["cout_observe"] / tab["prime_pure_facturee"]
    tab.index = tab.index.map({1: "hommes", 2: "femmes"})
    print(tab.round(1).to_string())
    print("Lecture : sans le sexe dans le tarif, un écart de coût réel entre femmes et hommes devient")
    print("une SOLIDARITÉ voulue par la loi. L'audit ne la corrige pas : il la mesure et la documente.")
    lignes_rapport.append("- Coût observé / prime pure : " + " ; ".join(
        f"{i} {v:.1f} %" for i, v in tab["cout_sur_prime"].items()))

    # ------------------------------------------------------------------ 5
    titre("5) Explicabilité : le prix de trois assurés, expliqué chiffre par chiffre")
    p = grille.set_index(VARIABLES_TARIF)["prime_ttc_annuelle"] / 12  # prix avant arrondi
    ref = (40, 11, "Essentiel")
    base = p.loc[ref]
    rng = np.random.default_rng(3)
    for formule in ["Essentiel", "Confort", "Premium"]:
        a = df[df["formule"] == formule].iloc[rng.integers(0, (df["formule"] == formule).sum())]
        age, reg = int(a["tranche_age"]), int(a["region"])
        c_formule = p.loc[(40, 11, formule)] / base
        c_age = p.loc[(age, 11, formule)] / p.loc[(40, 11, formule)]
        c_region = p.loc[(40, reg, "Essentiel")] / base
        total = base * c_formule * c_age * c_region
        libelle_age = "0-19 ans" if age == 0 else ("80 ans et +" if age == 80 else f"{age}-{age + 9} ans")
        print(f"\nAssuré n° {int(a['id_assure'])} — {libelle_age}, région {reg}, {formule}")
        print(f"  Prix de référence (40-49 ans, Île-de-France, Essentiel) : {base:8.2f} €")
        print(f"  × formule {formule:<10}                                 × {c_formule:.3f}")
        print(f"  × âge {libelle_age} (dans la formule {formule})       × {c_age:.3f}")
        print(f"  × région {reg}                                           × {c_region:.3f}")
        print(f"  = {total:.2f} € par mois   (grille arrondie : {a[PRIX]:.2f} €)")
    print("\nAvec un GLM, cette explication est EXACTE : le prix est littéralement ce produit.")
    print("Un gradient boosting aurait demandé des outils d'approximation (valeurs de Shapley).")

    # ------------------------------------------------------------------ Rapport
    RAPPORT.write_text(
        "# Audit du tarif — chiffres clés\n\n"
        f"Tarif audité : `{GRILLE}` · variables du tarif : {', '.join(VARIABLES_TARIF)} · "
        f"variable protégée contrôlée : {VARIABLE_PROTEGEE}\n\n" + "\n".join(lignes_rapport) + "\n",
        encoding="utf-8",
    )
    print(f"\nChiffres clés enregistrés dans {RAPPORT}")


if __name__ == "__main__":
    main()
