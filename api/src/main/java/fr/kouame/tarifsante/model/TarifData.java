package fr.kouame.tarifsante.model;

import com.fasterxml.jackson.annotation.JsonIgnoreProperties;
import com.fasterxml.jackson.annotation.JsonProperty;

import java.util.List;
import java.util.Map;

/**
 * Le tarif tel qu'exporté par Python (fichier tarif.json).
 * prix mensuel TTC = base × coefFormule × coefAge[formule] × coefRegion, arrondi.
 */
@JsonIgnoreProperties(ignoreUnknown = true)
public record TarifData(
        String nom,
        String version,
        String unite,
        double arrondi,
        @JsonProperty("formule_de_calcul") String formuleDeCalcul,
        double base,
        List<String> formules,
        @JsonProperty("tranches_age") List<Libelle> tranchesAge,
        List<Libelle> regions,
        @JsonProperty("coef_formule") Map<String, Double> coefFormule,
        @JsonProperty("coef_age") Map<String, Map<String, Double>> coefAge,
        @JsonProperty("coef_region") Map<String, Double> coefRegion,
        Map<String, Object> hypotheses,
        List<String> audit
) {
    /** Un code et son libellé lisible (tranche d'âge ou région). */
    public record Libelle(int code, String libelle) {}
}
