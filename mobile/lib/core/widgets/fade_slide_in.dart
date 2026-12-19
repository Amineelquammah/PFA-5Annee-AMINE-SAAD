import 'package:material_ui/material_ui.dart';

/// Apparition légère : fondu et petit glissement vers le haut.
///
/// [delay] décale l'animation pour créer un effet de cascade dans une liste.
class FadeSlideIn extends StatelessWidget {
  const FadeSlideIn({required this.child, this.delay = Duration.zero, super.key});

  final Widget child;
  final Duration delay;

  static const _duration = Duration(milliseconds: 380);

  @override
  Widget build(BuildContext context) {
    final total = _duration + delay;
    final start = delay.inMicroseconds / total.inMicroseconds;
    return TweenAnimationBuilder<double>(
      tween: Tween(begin: 0, end: 1),
      duration: total,
      curve: Interval(start, 1, curve: Curves.easeOutCubic),
      builder: (context, value, child) => Opacity(
        opacity: value,
        child: Transform.translate(offset: Offset(0, 16 * (1 - value)), child: child),
      ),
      child: child,
    );
  }
}
