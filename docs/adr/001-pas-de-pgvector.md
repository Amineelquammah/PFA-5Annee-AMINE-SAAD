# ADR 001 : embeddings stockés en REAL[], sans pgvector

**Statut :** accepté (semaine 1)

## Contexte
Chaque lieu a un vecteur de 384 dimensions (Sentence Transformers). Le catalogue visé compte
100 à 300 lieux au départ, et quelques milliers au maximum.

## Décision
- Stockage persistant dans PostgreSQL, en colonne `REAL[]` avec un CHECK sur la dimension.
- Au démarrage, l'API charge une matrice NumPy en mémoire ; la similarité cosinus est calculée
  de façon exacte sur tous les lieux.

## Justification
- 300 × 384 floats ≈ 0,5 Mo ; une recherche exacte prend moins d'une milliseconde.
- L'intérêt de pgvector, ce sont les index approchés (HNSW, IVF), utiles à partir de centaines
  de milliers de vecteurs. Ici, il n'apporterait qu'une extension de plus à installer.

## Conséquences
Au-delà de ~50 000 lieux, seule la classe `EmbeddingIndex` serait à remplacer par une
implémentation pgvector.
