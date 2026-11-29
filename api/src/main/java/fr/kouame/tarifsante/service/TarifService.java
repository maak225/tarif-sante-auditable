package fr.kouame.tarifsante.service;

import com.fasterxml.jackson.databind.ObjectMapper;
import fr.kouame.tarifsante.model.Devis;
import fr.kouame.tarifsante.model.TarifData;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.stereotype.Service;

import java.io.IOException;
import java.io.InputStream;
import java.io.UncheckedIOException;
import java.util.List;

/**
 * Logique métier : calcule le prix d'un profil à partir des coefficients du tarif.
 * Le tarif est chargé une seule fois, au démarrage, depuis src/main/resources/tarif.json.
 */
@Service
public class TarifService {

    private final TarifData tarif;

    /** Constructeur utilisé par Spring : charge le fichier tarif.json. */
    @Autowired
    public TarifService(ObjectMapper mapper) {
        this(charger(mapper));
    }

    /** Constructeur utilisé par les tests, avec un tarif déjà chargé. */
    public TarifService(TarifData tarif) {
        this.tarif = tarif;
    }

    private static TarifData charger(ObjectMapper mapper) {
        try (InputStream in = TarifService.class.getResourceAsStream("/tarif.json")) {
            if (in == null) {
                throw new IllegalStateException("tarif.json introuvable : lancez d'abord l'export Python (script 14).");
            }
            return mapper.readValue(in, TarifData.class);
        } catch (IOException e) {
            throw new UncheckedIOException("Lecture de tarif.json impossible", e);
        }
    }

    public TarifData tarif() {
        return tarif;
    }

    /**
     * Calcule le devis d'un profil.
     * @throws IllegalArgumentException si la tranche d'âge, la région ou la formule n'existe pas
     */
    public Devis devis(int trancheAge, int region, String formule) {
        String libelleAge = libelle(tarif.tranchesAge(), trancheAge, "tranche d'âge");
        String libelleRegion = libelle(tarif.regions(), region, "région");
        Double coefFormule = tarif.coefFormule().get(formule);
        if (coefFormule == null) {
            throw new IllegalArgumentException("Formule inconnue : " + formule + ". Valeurs possibles : " + tarif.formules());
        }
        double coefAge = tarif.coefAge().get(formule).get(String.valueOf(trancheAge));
        double coefRegion = tarif.coefRegion().get(String.valueOf(region));

        double exact = tarif.base() * coefFormule * coefAge * coefRegion;
        double mensuel = Math.round(exact / tarif.arrondi()) * tarif.arrondi();
        mensuel = Math.round(mensuel * 100.0) / 100.0;   // supprime les erreurs d'arrondi binaire (96.60000001)

        List<Devis.Etape> etapes = List.of(
                new Devis.Etape("Prix de référence (40-49 ans, Île-de-France, Essentiel)", arrondi4(tarif.base())),
                new Devis.Etape("× formule " + formule, arrondi4(coefFormule)),
                new Devis.Etape("× âge " + libelleAge + " (dans la formule " + formule + ")", arrondi4(coefAge)),
                new Devis.Etape("× région " + libelleRegion, arrondi4(coefRegion)),
                new Devis.Etape("= prix exact avant arrondi", arrondi4(exact))
        );
        return new Devis(
                new Devis.Profil(trancheAge, libelleAge, region, libelleRegion, formule),
                mensuel,
                Math.round(mensuel * 12 * 100.0) / 100.0,
                tarif.unite(),
                etapes,
                tarif.version()
        );
    }

    private static String libelle(List<TarifData.Libelle> liste, int code, String quoi) {
        return liste.stream()
                .filter(l -> l.code() == code)
                .map(TarifData.Libelle::libelle)
                .findFirst()
                .orElseThrow(() -> new IllegalArgumentException(
                        "Code de " + quoi + " inconnu : " + code + ". Valeurs possibles : "
                                + liste.stream().map(TarifData.Libelle::code).toList()));
    }

    private static double arrondi4(double x) {
        return Math.round(x * 10000.0) / 10000.0;
    }
}
