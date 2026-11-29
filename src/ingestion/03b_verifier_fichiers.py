"""
Étape 3.3 bis — Vérifier que les fichiers téléchargés sont bien ce qu'ils prétendent être.

Pour chaque fichier de data/raw/ commençant par « A », on lit ses premiers octets :
  - 1f 8b              → vrai fichier compressé gzip         ✅
  - « FLX_ANN_MOI… »   → CSV NON compressé (malgré le .gz)   ⚠️  utilisable, à renommer
  - « < » (HTML)       → page web d'erreur, pas des données   ❌  à retélécharger

Option --corriger :
  - renomme les CSV non compressés en .csv (le script 04 les lit aussi) ;
  - supprime les pages HTML, pour que le script 03 les retélécharge.

Lancement :
    python src/ingestion/03b_verifier_fichiers.py
    python src/ingestion/03b_verifier_fichiers.py --corriger
"""

import argparse
from pathlib import Path

DOSSIER = Path("data/raw")


def nature(fichier: Path) -> str:
    with fichier.open("rb") as f:
        debut = f.read(64)
    if debut[:2] == b"\x1f\x8b":
        return "gzip"
    texte = debut.decode("latin-1", errors="replace").lstrip()
    if texte.startswith("<"):
        return "html"
    if ";" in texte:
        return "csv"
    return "inconnu"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--corriger", action="store_true")
    args = parser.parse_args()

    compte = {}
    for fichier in sorted(DOSSIER.glob("A*.csv*")):
        if fichier.suffix == ".part":
            continue
        n = nature(fichier)
        compte[n] = compte.get(n, 0) + 1
        taille = fichier.stat().st_size / 1e6
        symbole = {"gzip": "✅", "csv": "⚠️ ", "html": "❌", "inconnu": "❓"}[n]
        print(f"{symbole} {fichier.name:<18} {taille:>9.1f} Mo   {n}")

        if args.corriger and n == "csv" and fichier.name.endswith(".csv.gz"):
            cible = fichier.with_name(fichier.name.removesuffix(".gz"))
            fichier.rename(cible)
            print(f"     → renommé en {cible.name}")
        elif args.corriger and n == "html":
            fichier.unlink()
            print("     → supprimé (à retélécharger avec le script 03)")

    print(f"\nBilan : {compte}")


if __name__ == "__main__":
    main()
