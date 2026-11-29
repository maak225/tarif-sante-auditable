"""
Étape 3.3 — Télécharger les fichiers mensuels Open DAMIR.

Le script relit les pages annuelles (les liens contiennent un jeton qui expire),
puis télécharge les fichiers des années demandées dans data/raw/.

Bonnes pratiques appliquées :
  - un fichier déjà présent n'est pas retéléchargé (on peut relancer sans risque) ;
  - le fichier est d'abord écrit sous un nom provisoire (.part), puis renommé
    seulement s'il est complet : un téléchargement coupé ne laisse pas de faux fichier ;
  - si la connexion coupe, on réessaie en reprenant là où on s'était arrêté ;
  - une pause entre deux fichiers, pour ne pas surcharger le serveur.

Lancement (depuis la racine du projet) :
    python src/ingestion/03_telecharger_fichiers.py 2023 2024 2025
    python src/ingestion/03_telecharger_fichiers.py 2025 --mois 7   (un seul fichier, pour tester)
"""

import argparse
import importlib.util
import time
from pathlib import Path

import requests

# On réutilise les fonctions du script 01 (sa session avec nouvelles tentatives, la lecture des pages).
# Son nom commence par un chiffre, donc on le charge "à la main".
_spec = importlib.util.spec_from_file_location(
    "lister", Path(__file__).with_name("01_lister_fichiers.py")
)
lister = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(lister)

DOSSIER = Path("data/raw")


TENTATIVES = 6


def telecharger(url: str, destination: Path) -> None:
    """Télécharge un fichier en reprenant là où il s'est arrêté si la connexion coupe."""
    provisoire = destination.with_suffix(destination.suffix + ".part")

    for tentative in range(1, TENTATIVES + 1):
        deja = provisoire.stat().st_size if provisoire.exists() else 0
        # « Range » demande au serveur d'envoyer seulement la suite du fichier.
        entetes = {"Range": f"bytes={deja}-"} if deja else {}
        try:
            with lister.SESSION.get(url, stream=True, timeout=120, headers=entetes) as r:
                r.raise_for_status()
                # 206 = le serveur accepte de reprendre ; sinon il renvoie tout le fichier.
                reprise = r.status_code == 206
                if deja and not reprise:
                    deja = 0
                # r.raw.read(decode_content=False) : on enregistre les octets EXACTEMENT
                # comme le serveur les envoie (iter_content pouvait décompresser à notre insu).
                with provisoire.open("ab" if reprise else "wb") as f:
                    while morceau := r.raw.read(8 * 1024 * 1024, decode_content=False):  # 8 Mo
                        f.write(morceau)
            with provisoire.open("rb") as f:
                debut = f.read(2)
            if debut != b"\x1f\x8b":
                provisoire.unlink()
                raise ValueError("le fichier reçu n'est pas un gzip (page d'erreur ?)")
            provisoire.rename(destination)
            print(f"    ok ({destination.stat().st_size / 1e6:.0f} Mo)")
            return
        except (requests.exceptions.RequestException, ValueError) as erreur:
            attente = 10 * 2 ** (tentative - 1)  # 10 s, 20 s, 40 s…
            recu = provisoire.stat().st_size / 1e6 if provisoire.exists() else 0
            print(f"    coupure ({type(erreur).__name__}) après {recu:.0f} Mo reçus — "
                  f"tentative {tentative}/{TENTATIVES}, nouvel essai dans {attente} s")
            time.sleep(attente)

    print(f"    ÉCHEC après {TENTATIVES} tentatives : relancez le script plus tard, "
          f"il reprendra ce fichier.")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("annees", type=int, nargs="+")
    parser.add_argument("--mois", type=int, help="un seul mois (pour tester)")
    args = parser.parse_args()

    DOSSIER.mkdir(parents=True, exist_ok=True)
    pages = dict(lister.pages_annuelles())

    for annee in args.annees:
        fichiers = lister.fichiers_du_mois(annee, pages[annee])
        if args.mois:
            fichiers = [f for f in fichiers if f["mois"] == args.mois]
        for f in sorted(fichiers, key=lambda x: x["mois"]):
            destination = DOSSIER / f["fichier"]
            if destination.exists() or destination.with_name(f["fichier"].removesuffix(".gz")).exists():
                print(f"  {f['fichier']} : déjà présent, ignoré")
                continue
            print(f"  {f['fichier']} : téléchargement…")
            telecharger(f["url"], destination)
            time.sleep(lister.PAUSE_SECONDES)


if __name__ == "__main__":
    main()
