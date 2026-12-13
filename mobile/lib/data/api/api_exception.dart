/// Erreurs renvoyées par la couche API, indépendantes de la bibliothèque HTTP.
sealed class ApiException implements Exception {
  const ApiException(this.message);

  final String message;

  @override
  String toString() => '$runtimeType: $message';
}

/// Serveur injoignable : pas de réseau, connexion refusée ou délai dépassé.
final class NetworkException extends ApiException {
  const NetworkException(super.message);
}

/// Le serveur a répondu avec un code HTTP non attendu.
final class HttpStatusException extends ApiException {
  const HttpStatusException(this.statusCode, super.message);

  final int statusCode;
}

/// Le serveur a répondu, mais le contenu ne respecte pas le format attendu.
final class InvalidResponseException extends ApiException {
  const InvalidResponseException(super.message);
}
