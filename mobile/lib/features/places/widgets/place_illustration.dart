import 'dart:math' as math;

import 'package:material_ui/material_ui.dart';

import '../../../data/models/place.dart';
import 'category_style.dart';

/// Visuel d'un lieu : illustration dessinée localement selon la catégorie.
///
/// Aucune photo n'est embarquée : faute de licence vérifiée, l'application
/// n'utilise ni photo distante ni image d'origine incertaine. Ce widget est le
/// point unique à remplacer le jour où des photos sous licence compatible
/// (par exemple Wikimedia Commons, attribution comprise) seront ajoutées.
class PlaceIllustration extends StatelessWidget {
  const PlaceIllustration({
    required this.category,
    this.seed = 0,
    this.borderRadius = BorderRadius.zero,
    this.showLabel = false,
    super.key,
  });

  /// Illustration d'un lieu donné (variation stable selon son identifiant).
  PlaceIllustration.forPlace(
    Place place, {
    BorderRadius borderRadius = BorderRadius.zero,
    bool showLabel = false,
    Key? key,
  }) : this(
         category: place.category,
         seed: place.id.hashCode,
         borderRadius: borderRadius,
         showLabel: showLabel,
         key: key,
       );

  final PlaceCategory category;
  final int seed;
  final BorderRadius borderRadius;

  /// Affiche la mention « Illustration » (écran de détail).
  final bool showLabel;

  @override
  Widget build(BuildContext context) {
    return ClipRRect(
      borderRadius: borderRadius,
      child: Semantics(
        label: 'Illustration : ${category.label.toLowerCase()}',
        image: true,
        child: Stack(
          fit: StackFit.expand,
          children: [
            CustomPaint(painter: _IllustrationPainter(category, seed)),
            if (showLabel)
              Positioned(
                right: 12,
                bottom: 12,
                child: Container(
                  padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
                  decoration: BoxDecoration(
                    color: Colors.black.withValues(alpha: 0.35),
                    borderRadius: BorderRadius.circular(8),
                  ),
                  child: const Text(
                    'Illustration',
                    style: TextStyle(
                      color: Colors.white,
                      fontSize: 11,
                      fontWeight: FontWeight.w600,
                    ),
                  ),
                ),
              ),
          ],
        ),
      ),
    );
  }
}

class _IllustrationPainter extends CustomPainter {
  _IllustrationPainter(this.category, this.seed);

  final PlaceCategory category;
  final int seed;

  static const _silhouette = Color(0xFF3E2A20);

  @override
  void paint(Canvas canvas, Size size) {
    final w = size.width;
    final h = size.height;
    final rect = Offset.zero & size;
    final variation = (seed.abs() % 100) / 100;

    // Ciel en dégradé.
    canvas.drawRect(
      rect,
      Paint()
        ..shader = LinearGradient(
          begin: Alignment.topCenter,
          end: Alignment.bottomCenter,
          colors: category.gradient,
        ).createShader(rect),
    );

    // Motif d'étoiles à huit branches, très discret (zellige).
    final pattern = Paint()
      ..color = Colors.white.withValues(alpha: 0.08)
      ..style = PaintingStyle.stroke
      ..strokeWidth = 1;
    final step = math.max(28.0, w / 7);
    for (var y = step / 2; y < h; y += step) {
      for (var x = step / 2; x < w; x += step) {
        _star(canvas, Offset(x, y), step * 0.32, pattern);
      }
    }

    // Soleil.
    canvas.drawCircle(
      Offset(w * (0.62 + variation * 0.25), h * 0.3),
      math.min(w, h) * 0.13,
      Paint()..color = Colors.white.withValues(alpha: 0.32),
    );

    // Sol.
    final ground = h * 0.8;
    final groundPath = Path()
      ..moveTo(0, ground)
      ..quadraticBezierTo(w * 0.3, ground - h * 0.05, w * 0.6, ground)
      ..quadraticBezierTo(w * 0.85, ground + h * 0.04, w, ground - h * 0.02)
      ..lineTo(w, h)
      ..lineTo(0, h)
      ..close();
    final silhouette = Paint()..color = _silhouette.withValues(alpha: 0.5);

    switch (category) {
      case PlaceCategory.monument:
        _minaret(canvas, Offset(w * (0.22 + variation * 0.1), ground), h, silhouette);
        _ramparts(canvas, w, ground, h, silhouette);
      case PlaceCategory.museum:
        _archDoor(canvas, Offset(w * 0.5, ground), w, h, silhouette);
      case PlaceCategory.garden:
        _palm(canvas, Offset(w * 0.25, ground), h * 0.6, silhouette);
        _palm(canvas, Offset(w * (0.62 + variation * 0.15), ground), h * 0.45, silhouette);
      case PlaceCategory.souk:
        _arcades(canvas, w, ground, h, silhouette);
        _lanterns(canvas, w, h, silhouette);
      case PlaceCategory.restaurant:
        _tajine(canvas, Offset(w * 0.5, ground), math.min(w, h * 1.6), silhouette);
      case PlaceCategory.cafe:
        _teaGlass(canvas, Offset(w * 0.42, ground), h, silhouette);
        _teaGlass(canvas, Offset(w * 0.62, ground), h * 0.8, silhouette);
      case PlaceCategory.hammam:
        _archDoor(canvas, Offset(w * 0.5, ground), w, h, silhouette);
        _star(canvas, Offset(w * 0.5, h * 0.22), h * 0.06, silhouette);
      case PlaceCategory.viewpoint:
        _ramparts(canvas, w, ground, h, silhouette);
        _palm(canvas, Offset(w * (0.7 + variation * 0.1), ground), h * 0.4, silhouette);
      case PlaceCategory.religious:
        _minaret(canvas, Offset(w * 0.5, ground), h, silhouette);
    }

    canvas.drawPath(groundPath, Paint()..color = _silhouette.withValues(alpha: 0.28));
  }

  void _star(Canvas canvas, Offset center, double r, Paint paint) {
    final square = Rect.fromCenter(center: center, width: r * 2, height: r * 2);
    canvas.drawRect(square, paint);
    canvas.save();
    canvas.translate(center.dx, center.dy);
    canvas.rotate(math.pi / 4);
    canvas.drawRect(Rect.fromCenter(center: Offset.zero, width: r * 2, height: r * 2), paint);
    canvas.restore();
  }

  void _minaret(Canvas canvas, Offset base, double h, Paint paint) {
    final towerW = h * 0.16;
    final towerH = h * 0.58;
    final left = base.dx - towerW / 2;
    final top = base.dy - towerH;
    canvas.drawRect(Rect.fromLTWH(left, top, towerW, towerH), paint);
    // Lanternon et coupole.
    canvas.drawRect(
      Rect.fromLTWH(left + towerW * 0.25, top - h * 0.1, towerW * 0.5, h * 0.1),
      paint,
    );
    canvas.drawCircle(Offset(base.dx, top - h * 0.11), towerW * 0.22, paint);
    canvas.drawLine(
      Offset(base.dx, top - h * 0.2),
      Offset(base.dx, top - h * 0.12),
      Paint()
        ..color = paint.color
        ..strokeWidth = 2,
    );
    // Créneaux.
    final merlon = towerW / 4;
    for (var i = 0; i < 4; i += 2) {
      canvas.drawRect(
        Rect.fromLTWH(left + i * merlon, top - merlon * 0.8, merlon, merlon * 0.8),
        paint,
      );
    }
  }

  void _ramparts(Canvas canvas, double w, double ground, double h, Paint paint) {
    final wallTop = ground - h * 0.12;
    canvas.drawRect(Rect.fromLTRB(w * 0.4, wallTop, w, ground + 2), paint);
    final merlon = h * 0.04;
    for (var x = w * 0.4; x < w; x += merlon * 2) {
      canvas.drawRect(Rect.fromLTWH(x, wallTop - merlon, merlon, merlon), paint);
    }
  }

  void _archDoor(Canvas canvas, Offset base, double w, double h, Paint paint) {
    final outerW = math.min(w * 0.46, h * 0.62);
    final outerH = h * 0.62;
    final outer = Rect.fromLTWH(base.dx - outerW / 2, base.dy - outerH, outerW, outerH);
    final innerW = outerW * 0.56;
    final innerTop = outer.top + outerH * 0.18;
    final inner = Path()
      ..moveTo(base.dx - innerW / 2, base.dy)
      ..lineTo(base.dx - innerW / 2, innerTop + innerW * 0.55)
      ..arcToPoint(
        Offset(base.dx + innerW / 2, innerTop + innerW * 0.55),
        radius: Radius.circular(innerW * 0.58),
        largeArc: true,
      )
      ..lineTo(base.dx + innerW / 2, base.dy)
      ..close();
    final door = Path.combine(PathOperation.difference, Path()..addRect(outer), inner);
    canvas.drawPath(door, paint);
  }

  void _palm(Canvas canvas, Offset base, double height, Paint paint) {
    final top = Offset(base.dx + height * 0.08, base.dy - height);
    final trunk = Paint()
      ..color = paint.color
      ..strokeWidth = height * 0.06
      ..strokeCap = StrokeCap.round
      ..style = PaintingStyle.stroke;
    canvas.drawPath(
      Path()
        ..moveTo(base.dx, base.dy)
        ..quadraticBezierTo(base.dx - height * 0.05, base.dy - height * 0.5, top.dx, top.dy),
      trunk,
    );
    final frond = Paint()
      ..color = paint.color
      ..strokeWidth = height * 0.045
      ..strokeCap = StrokeCap.round
      ..style = PaintingStyle.stroke;
    for (var i = 0; i < 6; i++) {
      final angle = -math.pi + i * math.pi / 5;
      final end = top + Offset(math.cos(angle), math.sin(angle) * 0.6 + 0.35) * height * 0.38;
      final control = top + Offset(math.cos(angle) * height * 0.2, -height * 0.12);
      canvas.drawPath(
        Path()
          ..moveTo(top.dx, top.dy)
          ..quadraticBezierTo(control.dx, control.dy, end.dx, end.dy),
        frond,
      );
    }
  }

  void _arcades(Canvas canvas, double w, double ground, double h, Paint paint) {
    final top = ground - h * 0.42;
    final wall = Path()..addRect(Rect.fromLTRB(0, top, w, ground + 2));
    final count = math.max(3, (w / (h * 0.32)).floor());
    final span = w / count;
    var openings = Path();
    for (var i = 0; i < count; i++) {
      final cx = span * (i + 0.5);
      final half = span * 0.3;
      openings = Path.combine(
        PathOperation.union,
        openings,
        Path()
          ..moveTo(cx - half, ground + 2)
          ..lineTo(cx - half, top + h * 0.16)
          ..arcToPoint(Offset(cx + half, top + h * 0.16), radius: Radius.circular(half))
          ..lineTo(cx + half, ground + 2)
          ..close(),
      );
    }
    canvas.drawPath(Path.combine(PathOperation.difference, wall, openings), paint);
  }

  void _lanterns(Canvas canvas, double w, double h, Paint paint) {
    final line = Paint()
      ..color = paint.color
      ..strokeWidth = 1.5;
    for (final fraction in [0.2, 0.5, 0.8]) {
      final x = w * fraction;
      final drop = h * (0.12 + fraction * 0.08);
      canvas.drawLine(Offset(x, 0), Offset(x, drop), line);
      final body = Path()
        ..moveTo(x, drop)
        ..lineTo(x + h * 0.04, drop + h * 0.06)
        ..lineTo(x, drop + h * 0.13)
        ..lineTo(x - h * 0.04, drop + h * 0.06)
        ..close();
      canvas.drawPath(body, paint);
    }
  }

  void _tajine(Canvas canvas, Offset base, double size, Paint paint) {
    final plateW = size * 0.5;
    canvas.drawOval(
      Rect.fromCenter(center: base.translate(0, -size * 0.02), width: plateW, height: size * 0.07),
      paint,
    );
    final lid = Path()
      ..moveTo(base.dx - plateW * 0.4, base.dy - size * 0.04)
      ..quadraticBezierTo(
        base.dx - plateW * 0.08,
        base.dy - size * 0.12,
        base.dx,
        base.dy - size * 0.32,
      )
      ..quadraticBezierTo(
        base.dx + plateW * 0.08,
        base.dy - size * 0.12,
        base.dx + plateW * 0.4,
        base.dy - size * 0.04,
      )
      ..close();
    canvas.drawPath(lid, paint);
    canvas.drawCircle(base.translate(0, -size * 0.34), size * 0.025, paint);
  }

  void _teaGlass(Canvas canvas, Offset base, double h, Paint paint) {
    final height = h * 0.34;
    final topW = height * 0.62;
    final bottomW = height * 0.46;
    final glass = Path()
      ..moveTo(base.dx - bottomW / 2, base.dy)
      ..lineTo(base.dx - topW / 2, base.dy - height)
      ..lineTo(base.dx + topW / 2, base.dy - height)
      ..lineTo(base.dx + bottomW / 2, base.dy)
      ..close();
    canvas.drawPath(glass, paint);
    // Vapeur.
    final steam = Paint()
      ..color = Colors.white.withValues(alpha: 0.4)
      ..strokeWidth = 2
      ..style = PaintingStyle.stroke
      ..strokeCap = StrokeCap.round;
    for (final dx in [-0.15, 0.15]) {
      final x = base.dx + topW * dx;
      canvas.drawPath(
        Path()
          ..moveTo(x, base.dy - height - 4)
          ..cubicTo(
            x - 6,
            base.dy - height - 14,
            x + 6,
            base.dy - height - 22,
            x,
            base.dy - height - 32,
          ),
        steam,
      );
    }
  }

  @override
  bool shouldRepaint(_IllustrationPainter oldDelegate) =>
      oldDelegate.category != category || oldDelegate.seed != seed;
}
