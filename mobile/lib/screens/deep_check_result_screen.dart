// =============================================================================
// 8. DEEP-CHECK RESULT INTERFACE (Figure 3.22)
//
//               .-------.
//              (   80%   )               <- ring gauge in the risk colour (UI refresh:
//               '-------'                   replaces Figure 3.22's circle with a tick)
//              [ High risk ]             <- the risk word, for colour-blind users
//   | Heart Disease                    ^ |
//   |  Based on your deep check ...      |   <- explanation + disclaimer
//
// Opened in two ways:
//  - right after a deep check (from the Home tab)  -> tab = AppTabs.home
//  - from a History card                           -> tab = AppTabs.history
// The mockup has no back arrow: use the bottom bar (or the phone's back gesture).
// Under the card, a link opens the "Understanding your results" guide.
// =============================================================================
import 'package:flutter/material.dart';

import '../models/disease.dart';
import '../navigation/app_tabs.dart';
import '../navigation/guides.dart';
import '../services/app_services.dart';
import '../services/prediction_service.dart';
import '../theme/app_theme.dart';
import '../widgets/app_bottom_nav.dart';
import '../widgets/expandable_card.dart';
import '../widgets/phone_width.dart';
import '../widgets/risk_visuals.dart';

class DeepCheckResultScreen extends StatelessWidget {
  const DeepCheckResultScreen({
    super.key,
    required this.services,
    required this.result,
    this.explanation,
    this.tab = AppTabs.home,
  });

  final AppServices services;
  final RiskResult result;
  final String? explanation; // null -> build it from the result
  final int tab;             // which bottom-bar icon is green

  @override
  Widget build(BuildContext context) {
    // The paragraph in the card: the one passed in, else the result's own
    // (the API's notes), else the standard sentence built from the percentage
    final text = explanation ?? result.explanation ?? PredictionService.deepExplanation(result);

    return Scaffold(
      bottomNavigationBar: AppBottomNav(currentIndex: tab),
      body: SafeArea(
        child: PhoneWidth(
          child: ListView(
            padding: const EdgeInsets.fromLTRB(24, 40, 24, 24),
            children: [
              // ---- the big ring with the percentage inside. Colour comes from
              // the risk level: red high, orange moderate, green low.
              Center(
                child: RiskRing(
                  result: result,
                  size: 190,
                  stroke: 14,
                  percentKey: const Key('deepPercent'),
                  textStyle: AppFonts.title(size: 52, color: result.level.color),
                ),
              ),
              const SizedBox(height: 14),
              // ---- the risk word next to the colour
              Center(child: RiskChip(level: result.level)),
              const SizedBox(height: 8),
              // ---- heart without a stress test: the same note as on the form
              if (result.withoutStressTest)
                Text(
                  RiskResult.noStressTestNote,
                  key: const Key('noStressTestNote'),
                  textAlign: TextAlign.center,
                  style: AppFonts.body(size: 14, color: AppColors.hint),
                ),
              const SizedBox(height: 18),
              ExpandableCard(
                title: result.disease.label,
                initiallyExpanded: true,
                child: Padding(
                  padding: const EdgeInsets.only(bottom: 40),
                  child: Text(
                    text,
                    textAlign: TextAlign.center,
                    style: AppFonts.body(size: 14),
                  ),
                ),
              ),
              const SizedBox(height: 8),
              Center(
                child: TextButton.icon(
                  key: const Key('resultGuide'),
                  onPressed: () => openGuide(context, services, Guides.readingResults),
                  icon: const Icon(Icons.help_outline, size: 18),
                  label: const Text('What does this result mean?'),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}
