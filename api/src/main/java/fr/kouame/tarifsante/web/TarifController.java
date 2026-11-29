package fr.kouame.tarifsante.web;

import fr.kouame.tarifsante.model.Devis;
import fr.kouame.tarifsante.service.TarifService;
import org.springframework.web.bind.annotation.CrossOrigin;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import java.util.LinkedHashMap;
import java.util.Map;

/**
 * Les « guichets » de l'API. Chaque méthode répond en JSON.
 *
 *   GET /api/tarif?age=50&region=53&formule=Confort   → le prix d'un profil et son explication
 *   GET /api/referentiel                              → les valeurs possibles (âges, régions, formules)
 *   GET /api/audit                                    → les chiffres clés de l'audit d'équité
 *   GET /api/hypotheses                               → les hypothèses du tarif (dérive, frais, TSA…)
 */
@RestController
@RequestMapping("/api")
@CrossOrigin   // autorise une page web hébergée ailleurs (GitHub Pages) à interroger l'API
public class TarifController {

    private final TarifService service;

    public TarifController(TarifService service) {
        this.service = service;
    }

    @GetMapping("/tarif")
    public Devis tarif(@RequestParam int age, @RequestParam int region, @RequestParam String formule) {
        return service.devis(age, region, formule);
    }

    @GetMapping("/referentiel")
    public Map<String, Object> referentiel() {
        var t = service.tarif();
        Map<String, Object> r = new LinkedHashMap<>();
        r.put("tranches_age", t.tranchesAge());
        r.put("regions", t.regions());
        r.put("formules", t.formules());
        r.put("version", t.version());
        return r;
    }

    @GetMapping("/audit")
    public Map<String, Object> audit() {
        return Map.of("version", service.tarif().version(), "chiffres_cles", service.tarif().audit());
    }

    @GetMapping("/hypotheses")
    public Map<String, Object> hypotheses() {
        return service.tarif().hypotheses();
    }
}
