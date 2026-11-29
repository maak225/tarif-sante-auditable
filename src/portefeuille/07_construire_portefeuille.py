"""
Étape 4 — Construire un portefeuille de 100 000 assurés fictifs, calibré sur les données réelles.

Rappel de l'idée (voir le récapitulatif du projet) :
  - Open DAMIR donne des GROUPES (âge × sexe × région), pas des personnes ;
  - on fabrique des personnes fictives qui, EN MOYENNE, coûtent comme leur groupe réel,
    mais qui varient entre elles comme dans la réalité (beaucoup à 0 €, quelques-unes très chères).

Le script se déroule en 5 temps :
  A. CALIBRAGE : pour chaque groupe et chaque poste, fréquence annuelle (actes par personne)
     et coût moyen d'un acte (reste après Sécu), à partir d'Open DAMIR + population INSEE ;
  B. QUI : 100 000 assurés tirés au sort selon la population française (âge, sexe, région) ;
  C. ÉTAT DE SANTÉ CACHÉ : chacun reçoit un « multiplicateur de consommation » que l'assureur
     ne voit pas (certains se soignent bien plus que la moyenne de leur groupe) ;
  D. FORMULE : chacun choisit Essentiel, Confort ou Premium — les plus âgés et ceux qui se
     savent gros consommateurs choisissent plus souvent Premium (anti-sélection) ;
  E. CONSOMMATION ET REMBOURSEMENT : nombre d'actes (loi de Poisson), coût des actes,
     puis ce que la complémentaire rembourse selon les garanties de sa formule.

Résultat : data/processed/portefeuille.parquet (une ligne par assuré).

Lancement :
    python src/portefeuille/07_construire_portefeuille.py
"""

from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

MOIS = Path("data/processed/mois")
REFERENTIEL = Path("referentiel/postes_prestations.csv")
POPULATION = Path("data/processed/population.parquet")
SORTIE = Path("data/processed/portefeuille.parquet")

TAILLE = 100_000
GRAINE = 2026  # la « graine » fixe le hasard : relancer le script redonne exactement le même portefeuille
# Année de SOINS étudiée (vision survenance). None = mode prototype (tous les mois extraits,
# classés par mois de remboursement, ramenés à 12 mois).
ANNEE_SOINS = 2024


def population_sql() -> str:
    """Population moyenne de l'année de soins : moyenne des 1er janvier N et N+1 (si disponibles)."""
    annees = (ANNEE_SOINS, ANNEE_SOINS + 1) if ANNEE_SOINS else (2025,)
    liste = ", ".join(str(a) for a in annees)
    return f"""(SELECT tranche_age, sexe, region, AVG(population) AS population
                FROM '{POPULATION.as_posix()}' WHERE annee_1er_janvier IN ({liste})
                GROUP BY ALL)"""

POSTES = [
    "consultations", "actes_techniques", "auxiliaires", "biologie", "pharmacie",
    "hospitalisation", "dentaire", "optique", "audiologie", "dispositifs_medicaux",
    "transport_cures", "prevention",
    "dentaire_100_sante", "optique_100_sante", "audiologie_100_sante",
]
FORMULES = ["Essentiel", "Confort", "Premium"]

# Garanties de chaque formule (hypothèses simples, à présenter comme telles dans le rapport).
#   part_depassements : part des dépassements d'honoraires remboursée (consultations, actes techniques)
#   optique / audiologie : plafond annuel remboursé, en euros
#   dentaire : (taux du reste remboursé, plafond annuel en euros)
GARANTIES = {
    "Essentiel": {"part_depassements": 0.0, "optique": 100, "audiologie": 300, "dentaire": (0.50, 600)},
    "Confort":   {"part_depassements": 0.5, "optique": 250, "audiologie": 700, "dentaire": (0.75, 1000)},
    "Premium":   {"part_depassements": 1.0, "optique": 450, "audiologie": 1200, "dentaire": (1.00, 1500)},
}


def calibrer() -> pd.DataFrame:
    """A. Fréquence annuelle et coût moyen par groupe (tranche d'âge × sexe × région) et par poste."""
    if ANNEE_SOINS:
        filtre = f"AND m.soi_annee = {ANNEE_SOINS}"
        facteur = 1.0  # une année de soins complète : pas besoin de ramener à 12 mois
        mois_soins = duckdb.sql(
            f"SELECT COUNT(DISTINCT soi_mois) FROM '{MOIS.as_posix()}/*.parquet' WHERE soi_annee = {ANNEE_SOINS}"
        ).fetchall()[0][0]
        print(f"Vision survenance : soins de {ANNEE_SOINS}, {mois_soins} mois de soins présents "
              f"(doit valoir 12).")
        if mois_soins < 12:
            print("⚠️  Année de soins incomplète : vérifiez que les fichiers de janvier à décembre sont extraits.")
    else:
        filtre = ""
        nb_mois = len(list(MOIS.glob("*.parquet")))
        facteur = 12.0 / nb_mois
        print(f"Mode prototype : {nb_mois} mois de remboursement, ramenés à 12 mois.")
    postes_sql = ", ".join(f"'{p}'" for p in POSTES)
    calib = duckdb.sql(f"""
        WITH depenses AS (
            SELECT m.tranche_age, m.sexe, m.region, r.poste,
                   -- fréquence = recours aux soins : on ne compte que les actes principaux
                   -- (pas les majorations ni suppléments, qui s'ajoutent à une visite).
                   -- Si un groupe n'a que des lignes secondaires, on garde toutes ses lignes.
                   COALESCE(NULLIF(SUM(m.quantite) FILTER (WHERE r.acte_principal = 1), 0),
                            SUM(m.quantite))           AS actes,
                   SUM(m.depense - m.rembourse_secu)   AS reste_apres_secu,
                   SUM(GREATEST(m.depassement, 0))     AS depassements
            FROM '{MOIS.as_posix()}/*.parquet' AS m
            JOIN read_csv('{REFERENTIEL.as_posix()}', delim = ';', header = true) AS r
              ON m.prestation = r.code
            WHERE r.poste IN ({postes_sql})
              AND m.sexe IN (1, 2)
              AND m.tranche_age IN (0, 20, 30, 40, 50, 60, 70, 80)
              AND m.region <> 99
              {filtre}
            GROUP BY ALL
        )
        SELECT d.*, p.population,
               -- fréquence ANNUELLE : actes du (des) mois observé(s), ramenés à 12 mois, par personne
               d.actes * {facteur} / p.population                AS frequence_annuelle,
               d.reste_apres_secu / d.actes                      AS cout_moyen_acte,
               LEAST(GREATEST(d.depassements / NULLIF(d.reste_apres_secu, 0), 0), 1) AS part_depassements
        FROM depenses AS d
        JOIN {population_sql()} AS p
          ON  p.tranche_age = d.tranche_age AND p.sexe = d.sexe AND p.region = d.region
        WHERE d.actes > 0 AND d.reste_apres_secu > 0
    """).df()
    print(f"A. Calibrage : {len(calib):,} combinaisons groupe × poste.")
    return calib


def tirer_assures(rng: np.random.Generator) -> pd.DataFrame:
    """B. Tirer 100 000 assurés selon la répartition de la population française."""
    pop = duckdb.sql(f"""
        SELECT tranche_age, sexe, region, population FROM {population_sql()}
    """).df()
    tirage = rng.choice(len(pop), size=TAILLE, p=pop["population"] / pop["population"].sum())
    assures = pop.iloc[tirage][["tranche_age", "sexe", "region"]].reset_index(drop=True)
    assures.insert(0, "id_assure", np.arange(1, TAILLE + 1))
    return assures


def main() -> None:
    rng = np.random.default_rng(GRAINE)
    calib = calibrer()
    assures = tirer_assures(rng)
    print(f"B. {TAILLE:,} assurés tirés selon la population INSEE.")

    # C. État de santé caché : moyenne 1, mais très variable d'une personne à l'autre (loi Gamma).
    #    L'assureur ne le connaît pas : c'est ce qui rend le coût individuel imprévisible.
    assures["latent_non_observe"] = rng.gamma(shape=1.5, scale=1 / 1.5, size=TAILLE)
    print("C. État de santé caché attribué (moyenne 1).")

    # D. Choix de la formule : plus on est âgé ou gros consommateur, plus on choisit haut.
    score = (
        0.03 * (assures["tranche_age"] - 40)
        + 0.8 * np.log(assures["latent_non_observe"])
        + rng.gumbel(size=TAILLE)  # part de hasard dans le choix
    )
    seuils = np.quantile(score, [0.40, 0.80])  # ≈ 40 % Essentiel, 40 % Confort, 20 % Premium
    assures["formule"] = np.select(
        [score <= seuils[0], score <= seuils[1]], ["Essentiel", "Confort"], "Premium"
    )
    print("D. Formules attribuées :", assures["formule"].value_counts(normalize=True).round(2).to_dict())

    # E. Consommation et remboursement, poste par poste.
    total_rembourse = np.zeros(TAILLE)
    for poste in POSTES:
        c = assures.merge(
            calib[calib["poste"] == poste][
                ["tranche_age", "sexe", "region", "frequence_annuelle", "cout_moyen_acte", "part_depassements"]
            ],
            on=["tranche_age", "sexe", "region"], how="left",
        ).fillna({"frequence_annuelle": 0, "cout_moyen_acte": 0, "part_depassements": 0})

        # Nombre d'actes : loi de Poisson, dont la moyenne = fréquence du groupe × état de santé caché
        nb_actes = rng.poisson(c["frequence_annuelle"] * assures["latent_non_observe"])
        # Coût total : somme de nb_actes coûts variables autour du coût moyen
        # (somme de n tirages Gamma de forme 2 = un tirage Gamma de forme 2n)
        forme = 2.0
        reste = np.where(
            nb_actes > 0,
            rng.gamma(shape=np.maximum(forme * nb_actes, 1e-9), scale=c["cout_moyen_acte"] / forme),
            0.0,
        )

        # Remboursement de la complémentaire selon la formule
        g = assures["formule"].map(GARANTIES)
        if poste in ("consultations", "actes_techniques"):
            depassements = reste * c["part_depassements"]
            rembourse = (reste - depassements) + depassements * g.map(lambda x: x["part_depassements"])
        elif poste in ("optique", "audiologie"):
            rembourse = np.minimum(reste, g.map(lambda x: x[poste]))
        elif poste == "dentaire":
            taux = g.map(lambda x: x["dentaire"][0])
            plafond = g.map(lambda x: x["dentaire"][1])
            rembourse = np.minimum(reste * taux, plafond)
        elif poste.endswith("_100_sante"):
            rembourse = reste  # panier 100 % Santé : remboursé intégralement, quelle que soit la formule
        else:
            rembourse = reste  # ticket modérateur remboursé en totalité par toutes les formules

        assures[f"nb_actes_{poste}"] = nb_actes
        assures[f"reste_{poste}"] = np.round(reste, 2)
        assures[f"rembourse_{poste}"] = np.round(rembourse, 2)
        total_rembourse += rembourse

    assures["rembourse_total"] = np.round(total_rembourse, 2)
    SORTIE.parent.mkdir(parents=True, exist_ok=True)
    duckdb.sql(f"COPY (SELECT * FROM assures) TO '{SORTIE.as_posix()}' (FORMAT parquet)")
    print(f"E. Consommation simulée. Portefeuille enregistré dans {SORTIE}\n")

    # ---------------- Contrôles ----------------
    print("Contrôle 1 — le calibrage est-il respecté ? Reste après Sécu moyen par personne et par an (€)")
    cible = (
        calib.assign(cible=calib["frequence_annuelle"] * calib["cout_moyen_acte"] * calib["population"])
        .groupby("poste")[["cible", "population"]].sum()
    )
    pop_totale = duckdb.sql(
        f"SELECT SUM(population) FROM {population_sql()}"
    ).fetchall()[0][0]
    lignes = []
    for poste in POSTES:
        attendu = cible.loc[poste, "cible"] / pop_totale if poste in cible.index else 0
        simule = assures[f"reste_{poste}"].mean()
        lignes.append((poste, round(attendu, 1), round(simule, 1)))
    print(pd.DataFrame(lignes, columns=["poste", "reel_DAMIR", "simule"]).to_string(index=False))

    print("\nContrôle 2 — part des assurés qui ne consomment rien dans l'année, par poste (%)")
    print(pd.Series({p: round(100 * (assures[f"nb_actes_{p}"] == 0).mean()) for p in POSTES}).to_string())

    print("\nContrôle 3 — ce que coûte un assuré à la complémentaire, en moyenne (€ par an)")
    print(assures.groupby("formule")["rembourse_total"].mean().round(0).reindex(FORMULES).to_string())
    print()
    print(assures.groupby("tranche_age")["rembourse_total"].mean().round(0).to_string())


if __name__ == "__main__":
    main()
