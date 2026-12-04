# ADR 003 : calcul d'itinéraires derrière une interface RoutingProvider

**Statut :** accepté (semaine 1, mise en œuvre en semaine 7)

## Décision
Les algorithmes d'optimisation dépendent d'une interface `RoutingProvider` (`table`, `route`)
qui a trois implémentations, choisies par configuration :

1. OSRM public, profil piéton : par défaut en développement, aucune infrastructure à monter.
2. OSRM local (image officielle, profil standard) : seulement si nécessaire (quota,
   lenteur, démonstration hors ligne). Ajouté sous le profil compose `routing`.
3. Haversine × facteur de détour : utilisé par les tests unitaires et comme repli si OSRM est indisponible.

## Justification
- On évite de construire dès le départ une infrastructure OSRM personnalisée.
- Les algorithmes (NN, 2-opt) restent testables sans réseau, de façon reproductible.
