# Tarif santé auditable

Construire le tarif d'une complémentaire santé à partir des données publiques de l'Assurance Maladie,
puis vérifier qu'il est **équitable** et **explicable**, comme l'exigera l'AI Act pour la tarification
en assurance santé (systèmes « à haut risque », obligations applicables à partir de décembre 2027).

**Démo en ligne :** voir la page GitHub Pages du dépôt (dossier `docs/`).
**Rapport technique :** [docs/rapport-technique.pdf](docs/rapport-technique.pdf)
**Auteure :** Marie Ange Kouame — Master 2 MIASHS Ingénierie décisionnelle et optimisation (UCO Angers), data analyst en alternance.

---

## En bref

| | |
|---|---|
| Données | Open DAMIR (Assurance Maladie) : 24 fichiers mensuels 2024-2025, environ 900 millions de lignes ; population INSEE |
| Portefeuille | 100 000 assurés fictifs calibrés sur les dépenses réelles (écart < 1 % par poste) |
| Modèle | GLM Tweedie avec interaction âge × formule, validé contre un gradient boosting |
| Tarif | Équilibre, projection 2024 → 2027, chargements (21 % frais, 3 % marge), TSA ; cotisation moyenne 70,49 € TTC / mois |
| Audit | Écart femmes/hommes +6,3 %, entièrement expliqué par l'âge ; aucune variable proxy (AUC 0,53) ; solidarité entre sexes chiffrée |
| Optimisation | Ajustement sous contraintes commerciales par programmation linéaire (0,17 % des cotisations déplacées) |
| Publication | API REST Spring Boot (Java) + page web statique, même fichier de coefficients |

## Résultats clés

- **Le boosting a révélé ce que le GLM ratait** : l'effet de l'âge dépend de la formule
  (× 0,92 en Essentiel, × 1,74 en Premium entre 40 et 80 ans). Sans cette interaction, les assurés âgés en
  formule d'entrée de gamme étaient surfacturés d'environ 60 %. Le GLM avec interaction rattrape 80 % de l'écart
  de performance tout en restant une grille de 36 coefficients.
- **L'audit ne détecte pas de discrimination indirecte** : les femmes paient 6,3 % de plus en moyenne, mais
  l'écart est nul à âge égal (plus de femmes aux âges élevés). Les variables du tarif ne permettent pas de deviner
  le sexe (AUC 0,534).
- **La solidarité imposée par l'arrêt Test-Achats est mesurée** : les femmes coûtent environ 22 % de plus que les
  hommes mais paient 6 % de plus (coût / prime : 106,4 % contre 92,7 %).
- **Chaque prix s'explique exactement** : base × formule × âge × région, au centime près.

## Structure

```
src/ingestion/        01-06  récupération, contrôles, extraction (DuckDB → Parquet), référentiel, population
src/portefeuille/     07     portefeuille de 100 000 assurés calibré
src/tarification/     08-11  prime pure, GLM, comparaison ML, tarif commercial ; 13 optimisation (PL)
src/audit/            12     audit d'équité et d'explicabilité (accepte n'importe quelle grille)
src/publication/      14     export des coefficients en JSON
api/                         service de tarification Spring Boot (Java 21) + Dockerfile
docs/                        page web publiée sur GitHub Pages
referentiel/                 correspondance 1 570 codes de prestation → postes de soins
```

Les données (`data/`) ne sont pas versionnées : elles se reconstruisent avec les scripts.

## Reproduire

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
# Fichiers Open DAMIR A202401 à A202512 dans data/raw/ (téléchargement manuel sur le site de l'Assurance Maladie)
python src/ingestion/04_extraire_mois.py
python src/ingestion/05_referentiel_postes.py data/raw/<descriptif>.xlsx
python src/ingestion/06_population_insee.py data/raw/estim-pop-nreg-sexe-aq-1975-2025.xlsx 2024 2025
python src/portefeuille/07_construire_portefeuille.py
python src/tarification/09_glm_tarif.py
python src/tarification/10_comparaison_ml.py
python src/tarification/11_tarif_commercial.py
python src/tarification/13_optimisation_tarif.py
python src/audit/12_audit_tarif.py data/processed/grille_tarifaire_optimisee.csv
python src/publication/14_exporter_tarif.py
```

## API

```bash
cd api
mvn test                # 4 tests du calcul de prix
mvn spring-boot:run     # ou : docker build -t tarif-sante-api . && docker run -p 8080:8080 tarif-sante-api
```

| Requête | Réponse |
|---|---|
| `GET /api/tarif?age=50&region=53&formule=Confort` | Prix mensuel et annuel TTC, décomposition multiplicateur par multiplicateur |
| `GET /api/referentiel` | Tranches d'âge, régions, formules acceptées |
| `GET /api/audit` | Chiffres clés de l'audit d'équité |
| `GET /api/hypotheses` | Hypothèses du tarif (dérive, frais, marge, TSA, règles commerciales) |

## Limites

Données publiques agrégées (pas de contrats individuels), portefeuille simulé, garanties hypothétiques,
hospitalisation partiellement observée dans Open DAMIR, une seule année de soins (2024), pharmacie comptée en
boîtes. Le tarif illustre une méthode ; il n'est pas destiné à être commercialisé.

## Sources

Assurance Maladie (Open DAMIR) · INSEE (estimations de population) · DREES (rapport 2025 sur la situation
financière des organismes complémentaires) · Règlement (UE) 2024/1689 (AI Act) et omnibus numérique 2026/1744.
