# Image en deux temps : on compile avec Maven, puis on ne garde que le nécessaire pour exécuter.

# 1) Compilation
FROM maven:3.9-eclipse-temurin-21 AS build
WORKDIR /app
COPY pom.xml .
RUN mvn -q dependency:go-offline
COPY src ./src
RUN mvn -q package -DskipTests

# 2) Exécution (image légère, sans Maven ni code source)
FROM eclipse-temurin:21-jre
WORKDIR /app
COPY --from=build /app/target/tarif-sante-api-1.0.0.jar app.jar
EXPOSE 8080
ENTRYPOINT ["java", "-jar", "app.jar"]
