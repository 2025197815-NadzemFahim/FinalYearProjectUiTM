// The extra detail around a risk % (SV feedback, December 2026). The % itself
// does not change; these parts explain it:
//
//   RiskFactorCount        "Risk factors: 3 of 7"  [BMI 30.4] [High cholesterol] ...
//   WhatRaisesYourEstimate  • BMI 30.4: about 21.8% if this were healthy
//                           (up to 3 lines) + "More details" -> all the notes
//   DeepCheckAdvice        "Deep check recommended" + the reasons in one line,
//                           or "Your answers look healthy for this disease."
//   NoteBullets            the API's notes as bullet points
//   WhatIfCaveat           grey note: a what-if number is not a treatment effect
//
// None of these can be tapped (except "More details"), so they never float or
// press in: only things that do something react to touch.
import 'package:flutter/material.dart';

import '../models/disease.dart';
import '../services/prediction_service.dart';
import '../theme/app_theme.dart';

/// "Risk factors: 3 of 7" and the factors as small grey chips.
/// It is a COUNT, not a %: 3 of the 7 things this check looks at.
class RiskFactorCount extends StatelessWidget {
  const RiskFactorCount({super.key, required this.result});
  final RiskResult result;

  @override
  Widget build(BuildContext context) {
    // 0 = the API did not say (an older result, or History): show nothing
    if (result.riskFactorTotal == 0) {
      return const SizedBox.shrink();
    }
    if (result.riskFactors.isEmpty) {
      return Text('No risk factors found in your answers',
          key: const Key('riskFactorCount'), style: AppFonts.body(size: 15, weight: FontWeight.w600));
    }

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text('Risk factors: ${result.riskFactors.length} of ${result.riskFactorTotal}',
            key: const Key('riskFactorCount'), style: AppFonts.heading(size: 16)),
        const SizedBox(height: 8),
        // Wrap: chips side by side, moving to a new line when the row is full
        Wrap(
          spacing: 6,
          runSpacing: 6,
          children: [for (final factor in result.riskFactors) _FactorChip(label: factor.label)],
        ),
      ],
    );
  }
}

/// One factor as a small grey pill (not tappable).
class _FactorChip extends StatelessWidget {
  const _FactorChip({required this.label});
  final String label;

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
      decoration: BoxDecoration(
        color: AppColors.segmentTrack,
        borderRadius: BorderRadius.circular(AppTheme.radiusButton),
      ),
      child: Text(label, style: AppFonts.body(size: 14)),
    );
  }
}

/// "What raises your estimate the most": the (up to) 3 factors with a what-if
/// number, in the API's order (biggest effect first), then "More details".
class WhatRaisesYourEstimate extends StatelessWidget {
  const WhatRaisesYourEstimate({super.key, required this.result});
  final RiskResult result;

  /// The most lines shown on the card (the rest are under "More details").
  static const maxLines = 3;

  @override
  Widget build(BuildContext context) {
    // Only factors with a what-if number (not age), at most 3
    final withWhatIf = [
      for (final f in result.riskFactors)
        if (f.riskIfHealthy != null) f,
    ].take(maxLines).toList();
    if (withWhatIf.isEmpty) {
      return const SizedBox.shrink();
    }

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text('What raises your estimate the most', style: AppFonts.heading(size: 16)),
        const SizedBox(height: 6),
        for (final f in withWhatIf)
          _Bullet(
            text: '${f.label}: about ${RiskResult.formatPercent(f.riskIfHealthy!)}% '
                'if this were healthy',
          ),
        // only reached when there is at least one what-if line (see the return above)
        const WhatIfCaveat(),
        if (result.notes.isNotEmpty)
          TextButton(
            key: const Key('moreDetails'),
            onPressed: () => showNotesSheet(context, result.notes),
            child: const Text('More details'),
          ),
      ],
    );
  }
}

/// The short grey note under the what-if lines. The numbers come from changing
/// ONE reading in the model's input, so they describe the model, not a treatment.
class WhatIfCaveat extends StatelessWidget {
  const WhatIfCaveat({super.key});

  static const text = "These numbers show how the model's estimate would change if one "
      'reading were healthy. They are not the effect of a treatment.';

  /// True when at least one risk factor has a what-if number (age never does).
  static bool hasWhatIf(RiskResult result) {
    return result.riskFactors.any((f) => f.riskIfHealthy != null);
  }

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.only(top: 4),
      child: Text(text,
          key: const Key('whatIfCaveat'), style: AppFonts.body(size: 13, color: AppColors.hint)),
    );
  }
}

/// A sheet that slides up from the bottom with all the notes as bullets.
Future<void> showNotesSheet(BuildContext context, List<String> notes) {
  return showModalBottomSheet<void>(
    context: context,
    isScrollControlled: true, // may be taller than half the screen
    showDragHandle: true,     // the small bar at the top: drag down to close
    backgroundColor: AppColors.field,
    builder: (context) => SafeArea(
      // DraggableScrollableSheet: the sheet starts at 70% of the screen and scrolls
      child: DraggableScrollableSheet(
        expand: false,
        initialChildSize: 0.7,
        maxChildSize: 0.95,
        builder: (context, scroll) => ListView(
          controller: scroll,
          padding: const EdgeInsets.fromLTRB(24, 0, 24, 24),
          children: [
            Text('Why your estimate is this high', style: AppFonts.heading(size: 18)),
            const SizedBox(height: 12),
            NoteBullets(notes: notes),
          ],
        ),
      ),
    ),
  );
}

/// The notes as bullet points, one under the other.
class NoteBullets extends StatelessWidget {
  const NoteBullets({super.key, required this.notes});
  final List<String> notes;

  @override
  Widget build(BuildContext context) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        for (final note in notes) _Bullet(text: note, gap: 10),
      ],
    );
  }
}

/// "•  text", with the text wrapping under itself (not under the dot).
class _Bullet extends StatelessWidget {
  const _Bullet({required this.text, this.gap = 4});
  final String text;
  final double gap; // space under this line

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: EdgeInsets.only(bottom: gap),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text('•  ', style: AppFonts.body(size: 15, weight: FontWeight.w700)),
          Expanded(child: Text(text, style: AppFonts.body(size: 15))),
        ],
      ),
    );
  }
}

/// Is a deep check recommended? (The rule is RiskResult.deepCheckReasons.)
///   yes -> a soft banner "Deep check recommended" with the reasons
///   no  -> "Your answers look healthy for this disease."
class DeepCheckAdvice extends StatelessWidget {
  const DeepCheckAdvice({super.key, required this.result});
  final RiskResult result;

  @override
  Widget build(BuildContext context) {
    final reasons = result.deepCheckReasons;
    if (reasons.isEmpty) {
      return Text('Your answers look healthy for this disease.',
          key: const Key('healthyNote'),
          textAlign: TextAlign.center,
          style: AppFonts.body(size: 15, weight: FontWeight.w600, color: AppColors.riskLow));
    }

    return Container(
      key: const Key('deepCheckAdvice'),
      padding: const EdgeInsets.all(12),
      decoration: BoxDecoration(
        color: AppColors.lavenderCard,
        borderRadius: BorderRadius.circular(AppTheme.radiusSmall),
      ),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          const Icon(Icons.assignment_late_outlined, color: AppColors.accent),
          const SizedBox(width: 10),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text('Deep check recommended', style: AppFonts.heading(size: 15)),
                const SizedBox(height: 2),
                Text(PredictionService.deepCheckAdvice(reasons), style: AppFonts.body(size: 14)),
              ],
            ),
          ),
        ],
      ),
    );
  }
}
