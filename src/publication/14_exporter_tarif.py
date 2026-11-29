"""
Étape 10 — Exporter le tarif final dans un fichier JSON, lu à la fois par l'API (Java)
et par la page web.

Le tarif final est la grille ajustée de l'étape 9. Comme il est multiplicatif, on l'écrit
sous forme de coefficients :

    prix mensuel TTC = base × coef_formule × coef_age[formule] × coef_region   (arrondi à 0,10 €)

Le script :
  1. calcule ces coefficients à partir de la grille ;
  2. VÉRIFIE qu'ils redonnent exactement tous les prix de la grille (contrôle de bouclage) ;
  3. ajoute les hypothèses du tarif et les chiffres clés de l'audit ;
  4. écrit le même fichier à deux endroits :
       api/src/main/resources/tarif.json  (lu par l'API Spring Boot)
       docs/tarif.json                    (lu par la page web publiée sur GitHub Pages)

Lancement :
    python src/publication/14_exporter_tarif.py
"""

import json
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

GRILLE = Path("data/processed/grille_tarifaire_optimisee.csv")
AUDIT = Path("data/processed/rapport_audit_grille_tarifaire_optimisee.md")
HYPOTHESES = Path("data/processed/coefficients_tarif.xlsx")
SORTIES = [Path("api/src/main/resources/tarif.json"), Path("docs/tarif.json")]

FORMULES = ["Essentiel", "Confort", "Premium"]
TRANCHES = {0: "0-19 ans", 20: "20-29 ans", 30: "30-39 ans", 40: "40-49 ans",
            50: "50-59 ans", 60: "60-69 ans", 70: "70-79 ans", 80: "80 ans et plus"}
REGIONS = {11: "Île-de-France", 24: "Centre-Val de Loire", 27: "Bourgogne-Franche-Comté",
           28: "Normandie", 32: "Hauts-de-France", 44: "Grand Est", 52: "Pays de la Loire",
           53: "Bretagne", 75: "Nouvelle-Aquitaine", 76: "Occitanie", 84: "Auvergne-Rhône-Alpes",
           93: "Provence-Alpes-Côte d'Azur et Corse", 5: "Outre-mer"}
REF = (40, 11, "Essentiel")
ARRONDI = 0.10


def main() -> None:
    g = pd.read_csv(GRILLE, sep=";")
    p = (g.set_index(["tranche_age", "region", "formule"])["prime_ttc_annuelle"] / 12)
    base = p.loc[REF]

    coef_formule = {f: p.loc[(40, 11, f)] / base for f in FORMULES}
    coef_age = {f: {str(a): p.loc[(a, 11, f)] / p.loc[(40, 11, f)] for a in TRANCHES} for f in FORMULES}
    coef_region = {str(r): p.loc[(40, r, "Essentiel")] / base for r in REGIONS}

    # Contrôle : les coefficients redonnent-ils tous les prix de la grille ?
    ecart_max = 0.0
    for (a, r, f), prix in p.items():
        recalcule = base * coef_formule[f] * coef_age[f][str(a)] * coef_region[str(r)]
        ecart_max = max(ecart_max, abs(recalcule - prix))
    print(f"Contrôle de bouclage : écart maximal {ecart_max:.6f} € sur {len(p)} profils")
    assert ecart_max < 0.01, "Les coefficients ne redonnent pas la grille : export annulé."

    hyp = pd.read_excel(HYPOTHESES, sheet_name="hypotheses")
    hypotheses = {str(k): (float(v) if isinstance(v, (int, float, np.floating)) else str(v))
                  for k, v in zip(hyp["hypothese"], hyp["valeur"])}
    hypotheses["Règles commerciales"] = ("prix croissant avec l'âge dès 20 ans ; +10 % minimum entre "
                                         "formules ; 80 ans et + ≤ 3 × 20-29 ans ; encaissement inchangé")
    audit = [ligne[2:].replace("**", "") for ligne in AUDIT.read_text(encoding="utf-8").splitlines()
             if ligne.startswith("- ")] if AUDIT.exists() else []

    tarif = {
        "nom": "Tarif santé auditable",
        "version": date.today().isoformat(),
        "unite": "euros TTC par mois et par assuré",
        "arrondi": ARRONDI,
        "formule_de_calcul": "base × coef_formule × coef_age[formule] × coef_region",
        "reference": {"tranche_age": REF[0], "region": REF[1], "formule": REF[2]},
        "base": round(float(base), 6),
        "formules": FORMULES,
        "tranches_age": [{"code": a, "libelle": l} for a, l in TRANCHES.items()],
        "regions": [{"code": r, "libelle": l} for r, l in sorted(REGIONS.items(), key=lambda x: x[1])],
        "coef_formule": {f: round(float(v), 6) for f, v in coef_formule.items()},
        "coef_age": {f: {a: round(float(v), 6) for a, v in d.items()} for f, d in coef_age.items()},
        "coef_region": {r: round(float(v), 6) for r, v in coef_region.items()},
        "hypotheses": hypotheses,
        "audit": audit,
    }
    for sortie in SORTIES:
        sortie.parent.mkdir(parents=True, exist_ok=True)
        sortie.write_text(json.dumps(tarif, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"Tarif exporté : {sortie}")

    exemple = base * coef_formule["Confort"] * coef_age["Confort"]["50"] * coef_region["53"]
    print(f"Exemple — 50-59 ans, Bretagne, Confort : {np.round(exemple / ARRONDI) * ARRONDI:.2f} € par mois")


if __name__ == "__main__":
    main()
