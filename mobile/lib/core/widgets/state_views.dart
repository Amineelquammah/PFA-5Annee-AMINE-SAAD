import 'package:material_ui/material_ui.dart';

/// Bouton d'action d'un état vide ou d'erreur.
class StateAction {
  const StateAction({required this.label, required this.onPressed, this.icon});

  final String label;
  final VoidCallback onPressed;
  final IconData? icon;
}

/// État vide ou d'erreur : icône, titre, explication et actions possibles.
class StateMessageView extends StatelessWidget {
  const StateMessageView({
    required this.icon,
    required this.title,
    required this.message,
    this.actions = const [],
    this.isError = false,
    this.compact = false,
    super.key,
  });

  final IconData icon;
  final String title;
  final String message;
  final List<StateAction> actions;
  final bool isError;

  /// Version réduite, insérée dans une page plutôt qu'en plein écran.
  final bool compact;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final colors = theme.colorScheme;
    final accent = isError ? colors.error : colors.primary;
    final content = Column(
      mainAxisSize: MainAxisSize.min,
      children: [
        Container(
          width: compact ? 64 : 88,
          height: compact ? 64 : 88,
          decoration: BoxDecoration(color: accent.withValues(alpha: 0.1), shape: BoxShape.circle),
          child: Icon(icon, size: compact ? 30 : 40, color: accent),
        ),
        SizedBox(height: compact ? 14 : 20),
        Text(title, textAlign: TextAlign.center, style: theme.textTheme.titleLarge),
        const SizedBox(height: 8),
        Text(
          message,
          textAlign: TextAlign.center,
          style: theme.textTheme.bodyMedium?.copyWith(color: colors.onSurfaceVariant),
        ),
        if (actions.isNotEmpty) ...[
          const SizedBox(height: 22),
          Wrap(
            alignment: WrapAlignment.center,
            spacing: 12,
            runSpacing: 10,
            children: [
              for (final (index, action) in actions.indexed)
                index == 0
                    ? FilledButton.icon(
                        onPressed: action.onPressed,
                        icon: Icon(action.icon ?? Icons.arrow_forward, size: 20),
                        label: Text(action.label),
                      )
                    : OutlinedButton.icon(
                        onPressed: action.onPressed,
                        icon: Icon(action.icon ?? Icons.arrow_forward, size: 20),
                        label: Text(action.label),
                      ),
            ],
          ),
        ],
      ],
    );
    return Center(
      child: SingleChildScrollView(
        padding: EdgeInsets.symmetric(horizontal: 32, vertical: compact ? 16 : 32),
        child: content,
      ),
    );
  }
}

/// Chargement en cours.
class LoadingView extends StatelessWidget {
  const LoadingView({this.message, super.key});

  final String? message;

  @override
  Widget build(BuildContext context) {
    return Center(
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          const CircularProgressIndicator(),
          if (message != null) ...[
            const SizedBox(height: 16),
            Text(message!, style: Theme.of(context).textTheme.bodyMedium),
          ],
        ],
      ),
    );
  }
}
