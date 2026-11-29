package fr.kouame.tarifsante.model;

import java.util.List;

/**
 * Réponse de l'API : le prix d'un profil et son explication, multiplicateur par multiplicateur.
 */
public record Devis(
        Profil profil,
        double prixMensuelTtc,
        double prixAnnuelTtc,
        String unite,
        List<Etape> decomposition,
        String versionTarif
) {
    public record Profil(int trancheAge, String libelleAge, int region, String libelleRegion, String formule) {}

    /** Une ligne de l'explication : « × âge 50-59 ans (Confort) : 1.214 ». */
    public record Etape(String libelle, double valeur) {}
}
