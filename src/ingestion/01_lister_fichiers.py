"""
Étape 3.1 — Lister les fichiers mensuels Open DAMIR disponibles.

Comment les fichiers sont organisés (constaté le 12/11/2026) :
  - data.gouv.fr liste une ressource PAR ANNÉE (« Open DAMIR 2025 »…) ;
  - chaque ressource pointe vers une page HTML du site de l'Assurance Maladie
    qui contient les liens des 12 fichiers mensuels (A202501.csv.gz…) ;
  - ces liens contiennent un jeton (token) probablement temporaire :
    on les relit donc à chaque exécution au lieu de les figer.

Le script :
  1. interroge l'API data.gouv.fr pour obtenir les pages annuelles ;
  2. ouvre chaque page annuelle (à partir de 2015, fichiers « A ») ;
  3. y repère les liens des fichiers mensuels ;
  4. enregistre le catalogue dans data/raw/catalogue_fichiers.csv.

Il ne télécharge AUCUN gros fichier.

Lancement (depuis la racine du projet) :
    python src/ingestion/01_lister_fichiers.py
"""

import csv
import html
import re
import sys
import time
from datetime import date
from pathlib import Path
from urllib.parse import urljoin

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

# Une "session" réutilise la même connexion et les mêmes réglages pour toutes les requêtes.
SESSION = requests.Session()
# On s'identifie clairement (par défaut, requests s'annonce « python-requests »,
# ce que certains serveurs refusent).
SESSION.headers.update(
    {
        "User-Agent": "Mozilla/5.0 (Macintosh) tarif-sante-auditable/0.1 (projet personnel)",
        "Accept": "text/html,application/json",
    }
)
# En cas de coupure, on réessaie jusqu'à 5 fois en attendant de plus en plus longtemps
# (2 s, 4 s, 8 s…) : c'est le « backoff exponentiel ».
SESSION.mount(
    "https://",
    HTTPAdapter(
        max_retries=Retry(
            total=5, connect=5, read=5, backoff_factor=2,
            status_forcelist=[429, 500, 502, 503, 504],
        )
    ),
)
PAUSE_SECONDES = 3  # pause entre deux pages annuelles, pour ne pas surcharger le serveur

DATASET = "open-damir-base-complete-sur-les-depenses-dassurance-maladie-interregimes"
API_V1 = f"https://www.data.gouv.fr/api/1/datasets/{DATASET}/"
SORTIE = Path("data/raw/catalogue_fichiers.csv")
ANNEE_MIN = 2015  # avant 2015 : fichiers « P » avec un découpage géographique différent (ZEAT)

# Titre d'une ressource annuelle : « Open DAMIR 2025 »
MOTIF_ANNEE = re.compile(r"Open DAMIR (20\d{2})", re.IGNORECASE)
# Lien d'un fichier mensuel dans la page HTML : href="...A202501.csv.gz"
MOTIF_LIEN = re.compile(r'href="([^"]*?(A(20\d{2})(0[1-9]|1[0-2])\.csv\.gz))"', re.IGNORECASE)


def pages_annuelles() -> list[tuple[int, str]]:
    """Renvoie la liste (année, url de la page annuelle) depuis data.gouv.fr."""
    reponse = SESSION.get(API_V1, timeout=60)
    reponse.raise_for_status()
    pages = []
    for r in reponse.json().get("resources", []):
        m = MOTIF_ANNEE.search(r.get("title", ""))
        if m and int(m.group(1)) >= ANNEE_MIN:
            pages.append((int(m.group(1)), r["url"]))
    return sorted(pages)


def fichiers_du_mois(annee: int, url_page: str) -> list[dict]:
    """Ouvre la page d'une année et renvoie les fichiers mensuels qu'elle contient."""
    reponse = SESSION.get(url_page, timeout=60)
    reponse.raise_for_status()
    trouves = {}
    for lien, nom, a, mois in MOTIF_LIEN.findall(reponse.text):
        # html.unescape : dans le HTML, « & » est souvent écrit « &amp; »
        # urljoin : transforme un lien relatif en adresse complète
        trouves[nom] = {
            "annee": int(a),
            "mois": int(mois),
            "fichier": nom,
            "url": urljoin(url_page, html.unescape(lien)),
            "page_annee": url_page,
            "date_catalogue": date.today().isoformat(),
        }
    return list(trouves.values())


def main() -> None:
    pages = pages_annuelles()
    print(f"{len(pages)} pages annuelles trouvées ({pages[0][0]} à {pages[-1][0]}).")

    lignes = []
    echecs = []
    for annee, url_page in pages:
        # Une page qui échoue ne doit pas tout arrêter : on la note et on continue.
        try:
            fichiers = fichiers_du_mois(annee, url_page)
            print(f"  {annee} : {len(fichiers)} fichiers mensuels")
            lignes.extend(fichiers)
        except requests.exceptions.RequestException as erreur:
            print(f"  {annee} : ÉCHEC ({type(erreur).__name__})")
            echecs.append(annee)
        time.sleep(PAUSE_SECONDES)

    if echecs:
        print(f"\n⚠️  Années non récupérées : {echecs}. Relancez le script plus tard pour les compléter.")

    # Contrôle de cohérence : si rien n'est trouvé, on s'arrête en l'expliquant.
    if not lignes:
        print("\n⚠️  Aucun fichier mensuel trouvé dans les pages annuelles.")
        print("→ Ouvrez une page annuelle dans votre navigateur pour vérifier son contenu.")
        sys.exit(1)

    lignes.sort(key=lambda x: (x["annee"], x["mois"]))

    SORTIE.parent.mkdir(parents=True, exist_ok=True)
    with SORTIE.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=lignes[0].keys())
        writer.writeheader()
        writer.writerows(lignes)

    print(f"\n{len(lignes)} fichiers mensuels au total.")
    print(f"Premier : {lignes[0]['fichier']}   Dernier : {lignes[-1]['fichier']}")
    print(f"Catalogue enregistré dans {SORTIE}")
    print("Attention : les liens contiennent un jeton qui peut expirer ;")
    print("relancez ce script juste avant de télécharger.")


if __name__ == "__main__":
    main()