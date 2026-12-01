// Two small widgets that SHOW a risk result (UI refresh, style B):
//
//   RiskRing   ( 50% )   a ring in the risk colour, filled up to the %,
//                        with the % written inside. It sweeps in once.
//   RiskChip   [ High risk ]  the risk word in its colour, so the meaning
//                        never depends on colour alone (colour-blind users).
//
// Both read the colour and the word from RiskResult.level, so the numbers and
// the labels stay exactly what the model and models/disease.dart decide.
import 'dart:math' as math;

import 'package:flutter/material.dart';

import '../models/disease.dart';
import '../theme/app_theme.dart';

/// "low" -> "Low risk".
String riskWord(RiskLevel level) =>
    '${level.word[0].toUpperCase()}${level.word.substring(1)} risk';

/// A ring gauge: the coloured part is [result]'s % of a full circle.
class RiskRing extends StatelessWidget {
  const RiskRing({
    super.key,
    required this.result,
    this.size = 64,
    this.stroke = 6,
    this.textStyle,
    this.percentKey,
  });

  final RiskResult result;
  final double size;            // width and height of the ring
  final double stroke;          // thickness of the ring
  final TextStyle? textStyle;   // the "50%" inside (default: bold, fits the ring)
  final Key? percentKey;        // lets tests find the % text (e.g. 'deepPercent')

  @override
  Widget build(BuildContext context) {
    final color = result.level.color;
    final style = textStyle ?? AppFonts.heading(size: size * 0.25);

    // TweenAnimationBuilder counts from 0 to the result once, and redraws the
    // ring each step. With reduced motion the time is zero: it is drawn full at once.
    return TweenAnimationBuilder<double>(
      tween: Tween(begin: 0, end: result.percent / 100),
      duration: AppTheme.motion(context, AppTheme.slow),
      curve: Curves.easeOutCubic,
      builder: (context, filled, _) => SizedBox(
        width: size,
        height: size,
        child: CustomPaint(
          painter: _RingPainter(filled: filled, color: color, stroke: stroke),
          child: Center(
            // FittedBox: "100%" still fits inside a small ring
            child: Padding(
              padding: EdgeInsets.all(stroke + 4),
              child: FittedBox(
                fit: BoxFit.scaleDown,
                child: Text('${result.percentText}%', key: percentKey, style: style),
              ),
            ),
          ),
        ),
      ),
    );
  }
}

/// Draws the grey track, a soft glow, and the coloured part of the ring.
class _RingPainter extends CustomPainter {
  _RingPainter({required this.filled, required this.color, required this.stroke});

  final double filled; // 0 to 1
  final Color color;
  final double stroke;

  @override
  void paint(Canvas canvas, Size size) {
    final box = (Offset.zero & size).deflate(stroke / 2 + 2);
    const start = -math.pi / 2;            // 12 o'clock
    final sweep = math.pi * 2 * filled;    // how far round to draw

    // The full grey circle underneath
    final track = Paint()
      ..style = PaintingStyle.stroke
      ..strokeWidth = stroke
      ..color = AppColors.divider;
    canvas.drawArc(box, 0, math.pi * 2, false, track);

    // A blurred copy of the coloured part: the soft "glow"
    final glow = Paint()
      ..style = PaintingStyle.stroke
      ..strokeWidth = stroke + 2
      ..color = color.withValues(alpha: 0.30)
      ..maskFilter = const MaskFilter.blur(BlurStyle.normal, 4);
    canvas.drawArc(box, start, sweep, false, glow);

    // The coloured part, with round ends
    final arc = Paint()
      ..style = PaintingStyle.stroke
      ..strokeWidth = stroke
      ..strokeCap = StrokeCap.round
      ..color = color;
    canvas.drawArc(box, start, sweep, false, arc);
  }

  @override
  bool shouldRepaint(_RingPainter old) => old.filled != filled || old.color != color;
}

/// The risk word in a white pill with an edge of its colour:
/// "Low risk" / "Moderate risk" / "High risk". (White behind the word keeps
/// the contrast at 4.9:1 or more for all three colours.)
class RiskChip extends StatelessWidget {
  const RiskChip({super.key, required this.level});

  final RiskLevel level;

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 4),
      decoration: BoxDecoration(
        color: AppColors.field,
        border: Border.all(color: level.color.withValues(alpha: 0.5), width: 1.5),
        borderRadius: BorderRadius.circular(AppTheme.radiusButton),
      ),
      child: Text(riskWord(level),
          style: AppFonts.body(size: 14, weight: FontWeight.w700, color: level.color)),
    );
  }
}
