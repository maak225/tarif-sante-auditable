package fr.kouame.tarifsante;

import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;

/**
 * Point d'entrée du service de tarification.
 * Lancement : mvn spring-boot:run   puis   http://localhost:8080/api/tarif?age=50&region=53&formule=Confort
 */
@SpringBootApplication
public class TarifSanteApplication {

    public static void main(String[] args) {
        SpringApplication.run(TarifSanteApplication.class, args);
    }
}
