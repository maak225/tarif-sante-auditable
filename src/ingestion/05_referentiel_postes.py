"""
Étape 3.5 — Construire le référentiel « prestation → poste de soins ».

Open DAMIR compte 1 570 codes de prestation (PRS_NAT). Un tarif de complémentaire
se raisonne par grands POSTES (consultations, pharmacie, optique, dentaire…).
Ce script :
  1. lit les codes et leurs libellés dans le descriptif officiel (onglet « MOD OPEN DAMIR ») ;
  2. range chaque code dans un poste, avec des règles écrites ci-dessous ;
  3. enregistre le référentiel dans referentiel/postes_prestations.csv
     (code, libellé, poste, règle appliquée, acte principal ou ligne secondaire) — à relire dans Excel ;
  4. si des mois ont déjà été extraits, affiche la dépense par poste pour contrôle.

Comment les règles fonctionnent :
  - d'abord des MOTS-CLÉS qui excluent les lignes qui ne sont pas des soins remboursables
    par une complémentaire (rémunérations des soignants, contestations, franchises…) ;
  - puis des mots-clés pour l'optique et l'audiologie (mêlées aux autres dispositifs médicaux) ;
  - enfin des PLAGES DE CODES : la numérotation de l'Assurance Maladie suit une logique
    (1300-1399 = actes techniques, 1400-1499 = dentaire, 3300-3499 = pharmacie…).

Lancement :
    python src/ingestion/05_referentiel_postes.py data/raw/2024_descriptif-variables_open-damir-base-complete.xlsx
"""

import csv
import re
import sys
from pathlib import Path

import duckdb
import openpyxl

SORTIE = Path("referentiel/postes_prestations.csv")
MOIS = Path("data/processed/mois")

# 1) Mots-clés d'exclusion : ce ne sont pas des soins qu'une complémentaire rembourse.
EXCLUSIONS = re.compile(
    r"CONTESTATION|ROSP|REMUNERATION|RÉMUNÉRATION|FORFAIT STRUCTURE|AIDE FINANCIERE|"
    r"PAIEMENT|GARANTIE CONVENTIONNELLE|PARTICIPATION ASSURE|FRANCHISE|CONTRAT",
    re.IGNORECASE,
)
# Pour les consultations, on ne retient comme recours que ce qui EST une visite.
VISITE = re.compile(r"CONSULT|VISITE|AVIS|EXAMEN|BILAN", re.IGNORECASE)


def acte_principal(poste: str, libelle: str) -> int:
    """1 si la ligne compte comme un recours aux soins, 0 si elle s'ajoute à un autre soin."""
    if LIGNE_SECONDAIRE.search(libelle):
        return 0
    if poste == "consultations" and not VISITE.search(libelle):
        return 0
    return 1
# 2) Mots-clés pour séparer l'optique et l'audiologie des autres dispositifs médicaux.
OPTIQUE = re.compile(r"VERRE|MONTURE|LENTILLE|OPTIQUE", re.IGNORECASE)
AUDIO = re.compile(r"AUDITI|AUDIO", re.IGNORECASE)

# 4) Panier « 100 % Santé » (reste à charge zéro) : à rembourser intégralement par toutes les formules.
#    \b = fin de mot, pour ne pas confondre « CLASSE A » et « CLASSE AGE ».
CENT_POUR_CENT_SANTE = re.compile(r"RAC 0\b|PANIER 1\b|RESTE A CHARGE ZERO|CLASSE A\b|CLS A\b", re.IGNORECASE)

# 5) Lignes « secondaires » : elles s'ajoutent à un soin (majoration, supplément, déplacement,
#    honoraire…) mais ne sont pas une visite de plus. On les compte dans le COÛT,
#    pas dans la FRÉQUENCE (nombre de recours aux soins).
LIGNE_SECONDAIRE = re.compile(
    r"^\s*(MAJORATION|MAJ\b|SUPPL|SUPP\b|SUPP\.|FORFAIT|INDEMNIT|IK\b|FRAIS DE DEPLACEMENT|"
    r"DIFFERENTIEL|HONORAIRE|HONO\b|CODE TRACEUR|COPIE)",
    re.IGNORECASE,
)

# 3) Plages de codes → poste (borne basse incluse, borne haute incluse).
PLAGES = [
    (1000, 1299, "consultations"),        # consultations, visites, téléconsultations
    (1300, 1399, "actes_techniques"),     # chirurgie, anesthésie, imagerie (CCAM)
    (1400, 1499, "dentaire"),             # soins et prothèses dentaires
    (1500, 1599, "consultations"),        # sages-femmes
    (1600, 1799, "hors_complementaire"),  # forfaits et contrats des professionnels
    (1800, 1999, "consultations"),        # déplacements et majorations des médecins
    (2000, 2599, "hospitalisation"),      # établissements de santé
    (3100, 3199, "auxiliaires"),          # infirmiers, kinés, orthophonistes…
    (3200, 3299, "biologie"),             # analyses de laboratoire
    (3300, 3499, "pharmacie"),            # médicaments et honoraires de dispensation
    (3500, 3699, "dispositifs_medicaux"), # LPP (optique et audio séparés par mots-clés)
    (4100, 4299, "transport_cures"),      # cures thermales, transports
    (4300, 4699, "hors_complementaire"),  # expertises, aide sociale, divers
    (5100, 5199, "optique"),              # forfaits optique (C2S)
    (5200, 5299, "dentaire"),             # forfaits dentaires (C2S)
    (5400, 5499, "audiologie"),           # forfaits audio (C2S)
    (6000, 8999, "hors_complementaire"),  # indemnités journalières, pensions, rentes
    (9100, 9199, "hors_complementaire"),  # compléments propres à certains régimes
    (9200, 9399, "prevention"),           # dépistages, suivis
    (9400, 9499, "dentaire"),             # prévention bucco-dentaire
    (9500, 9599, "prevention"),           # bilans de santé, consultations de prévention
    (9600, 9999, "hors_complementaire"),  # action sociale, codes réservés
]


def lire_codes(descriptif: Path) -> list[tuple[int, str]]:
    """Lit les codes PRS_NAT et leurs libellés dans l'onglet des modalités."""
    feuille = openpyxl.load_workbook(descriptif, read_only=True)["MOD OPEN DAMIR"]
    codes, dans_prs_nat = [], False
    for ligne in feuille.iter_rows(values_only=True):
        valeurs = [v for v in ligne if v is not None]
        if not valeurs:
            dans_prs_nat = False
            continue
        if valeurs[0] == "PRS_NAT":
            dans_prs_nat = True
            continue
        if dans_prs_nat and isinstance(valeurs[0], (int, float)) and len(valeurs) >= 2:
            codes.append((int(valeurs[0]), str(valeurs[1]).strip()))
    return codes


def classer(code: int, libelle: str) -> tuple[str, str]:
    """Renvoie (poste, règle appliquée) pour un code, en distinguant le panier 100 % Santé."""
    poste, regle = classer_poste(code, libelle)
    if poste in ("optique", "dentaire", "audiologie") and CENT_POUR_CENT_SANTE.search(libelle):
        return f"{poste}_100_sante", regle + " + panier 100 % Santé"
    return poste, regle


def classer_poste(code: int, libelle: str) -> tuple[str, str]:
    """Renvoie (poste, règle appliquée) pour un code."""
    if code == 0:
        return "non_renseigne", "code 0 = sans objet"
    if EXCLUSIONS.search(libelle):
        return "hors_complementaire", "mot-clé d'exclusion"
    for bas, haut, poste in PLAGES:
        if bas <= code <= haut:
            if poste == "dispositifs_medicaux":
                if AUDIO.search(libelle):
                    return "audiologie", f"plage {bas}-{haut} + mot-clé audio"
                if OPTIQUE.search(libelle):
                    return "optique", f"plage {bas}-{haut} + mot-clé optique"
            return poste, f"plage {bas}-{haut}"
    return "non_classe", "aucune règle"


def main() -> None:
    codes = lire_codes(Path(sys.argv[1]))
    print(f"{len(codes)} codes de prestation lus dans le descriptif.")

    lignes = []
    for c, l in codes:
        poste, regle = classer(c, l)
        lignes.append((c, l, poste, regle, acte_principal(poste, l)))
    SORTIE.parent.mkdir(parents=True, exist_ok=True)
    with SORTIE.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, delimiter=";")  # « ; » pour qu'Excel l'ouvre directement
        w.writerow(["code", "libelle", "poste", "regle", "acte_principal"])
        w.writerows(lignes)
    print(f"Référentiel enregistré dans {SORTIE}\n")

    print("Nombre de codes par poste :")
    compte = {}
    for _, _, poste, _, _ in lignes:
        compte[poste] = compte.get(poste, 0) + 1
    for poste, n in sorted(compte.items(), key=lambda x: -x[1]):
        print(f"  {poste:<22} {n:>5}")

    # Contrôle sur les données déjà extraites : combien d'euros dans chaque poste ?
    if list(MOIS.glob("*.parquet")):
        print("\nDépense retenue par poste (mois extraits) :")
        print(
            duckdb.sql(
                f"""
                SELECT COALESCE(r.poste, 'code_absent_du_descriptif') AS poste,
                       ROUND(SUM(m.depense) / 1e6, 1)                 AS depense_M,
                       ROUND(100 * SUM(m.depense) / SUM(SUM(m.depense)) OVER (), 1) AS part_pct,
                       ROUND(SUM(m.rembourse_secu) / 1e6, 1)          AS rembourse_secu_M
                FROM '{MOIS.as_posix()}/*.parquet' AS m
                LEFT JOIN read_csv('{SORTIE.as_posix()}', delim = ';', header = true) AS r
                       ON m.prestation = r.code
                GROUP BY 1
                ORDER BY depense_M DESC
                """
            )
        )


if __name__ == "__main__":
    main()
