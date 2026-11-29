package fr.kouame.tarifsante;

import com.fasterxml.jackson.databind.ObjectMapper;
import fr.kouame.tarifsante.model.Devis;
import fr.kouame.tarifsante.service.TarifService;
import org.junit.jupiter.api.Test;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

/**
 * Tests du calcul de prix. Ils vérifient la logique métier sans démarrer le serveur web.
 */
class TarifServiceTest {

    private final TarifService service = new TarifService(new ObjectMapper());

    @Test
    void leProfilDeReferenceVautLaBaseArrondie() {
        Devis d = service.devis(40, 11, "Essentiel");
        double attendu = Math.round(service.tarif().base() / 0.10) * 0.10;
        assertEquals(attendu, d.prixMensuelTtc(), 0.001);
    }

    @Test
    void lePrixEstLeProduitDesCoefficients() {
        var t = service.tarif();
        double attendu = t.base() * t.coefFormule().get("Confort")
                * t.coefAge().get("Confort").get("50") * t.coefRegion().get("53");
        assertEquals(attendu, service.devis(50, 53, "Confort").prixMensuelTtc(), 0.051);
    }

    @Test
    void premiumCouteToujoursPlusQuEssentiel() {
        for (var age : service.tarif().tranchesAge()) {
            assertTrue(service.devis(age.code(), 53, "Premium").prixMensuelTtc()
                    > service.devis(age.code(), 53, "Essentiel").prixMensuelTtc());
        }
    }

    @Test
    void unProfilInconnuEstRefuse() {
        assertThrows(IllegalArgumentException.class, () -> service.devis(45, 53, "Confort"));
        assertThrows(IllegalArgumentException.class, () -> service.devis(50, 99, "Confort"));
        assertThrows(IllegalArgumentException.class, () -> service.devis(50, 53, "Luxe"));
    }
}
