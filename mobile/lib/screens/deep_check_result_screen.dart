// =============================================================================
// 8. DEEP-CHECK RESULT INTERFACE (Figure 3.22)
//
//               .-------.
//              (   80%   )               <- ring gauge in the risk colour (UI refresh:
//               '-------'                   replaces Figure 3.22's circle with a tick)
//              [ High risk ]             <- the risk word, for colour-blind users
//   | /!\ Please see a doctor about    |   <- only when Typical Angina was chosen
//   |     your chest pain ... 999      |      (safety note, Section 4.6.5)
//   | Heart Disease                    ^ |
//   |  The model estimates ...           |   <- the risk paragraph
//   |  Risk factors: 5 of 8  [..] [..]   |   <- new results only (SV, Dec 2026)
//   |  Why your estimate is this high    |   <- the API's notes as bullets
//   |  How to lower your risk            |   <- links (new results only; hidden
//   |                                    |      when no factor has links, e.g. only age)
//   |  This is a screening estimate ...  |   <- disclaimer
//
// A History result has only its saved notes (no risk factors), so it shows
// the one paragraph as before: risk, notes, disclaimer.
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
import '../widgets/lower_your_risk.dart';
import '../widgets/phone_width.dart';
import '../widgets/risk_details.dart';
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

    // A NEW result from the API knows its risk factors -> the parts with
    // headings. A History result (explanation passed in) -> one paragraph.
    final showParts = explanation == null && result.riskFactorTotal > 0;
    final Widget cardText;
    if (showParts) {
      cardText = _ResultParts(services: services, result: result);
    } else {
      cardText = Text(text, textAlign: TextAlign.center, style: AppFonts.body(size: 14));
    }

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
              // ---- typical angina: "see a doctor", whatever the % and colour
              if (result.typicalAngina) ...[
                const SizedBox(height: 12),
                const _TypicalAnginaCard(),
              ],
              const SizedBox(height: 18),
              ExpandableCard(
                title: result.disease.label,
                initiallyExpanded: true,
                child: Padding(
                  padding: const EdgeInsets.only(bottom: 40),
                  child: cardText,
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

/// The text of a new deep-check result, split into parts with small headings,
/// because the notes are now longer (SV feedback: more technical detail).
class _ResultParts extends StatelessWidget {
  const _ResultParts({required this.services, required this.result});

  final AppServices services;
  final RiskResult result;

  @override
  Widget build(BuildContext context) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        // ---- the risk: "The model estimates ... Your result is above that."
        Text(PredictionService.riskParagraph(result), style: AppFonts.body(size: 15)),
        const SizedBox(height: 18),
        // ---- "Risk factors: 5 of 8" and the chips
        RiskFactorCount(result: result),
        // ---- the notes, one bullet per risk factor (biggest effect first)
        if (result.notes.isNotEmpty) ...[
          const SizedBox(height: 18),
          Text('Why your estimate is this high', style: AppFonts.heading(size: 16)),
          const SizedBox(height: 8),
          NoteBullets(notes: result.notes),
          // the API writes the what-if numbers into the notes of factors that have one
          if (WhatIfCaveat.hasWhatIf(result)) const WhatIfCaveat(),
        ],
        // ---- videos and pages for these risk factors. The section draws its
        // own heading, so nothing is shown when no factor has links (only age).
        if (result.riskFactors.isNotEmpty)
          LowerYourRiskSection(
            key: const Key('deepLowerYourRisk'),
            guides: services.tutorials,
            factorIds: [for (final f in result.riskFactors) f.id],
            title: 'How to lower your risk',
          ),
        const SizedBox(height: 18),
        // ---- the disclaimer the report requires
        Text(PredictionService.disclaimer,
            key: const Key('deepDisclaimer'),
            style: AppFonts.body(size: 14, color: AppColors.hint)),
      ],
    );
  }
}

/// The "see a doctor" card for typical angina (Section 4.6.5). The heart models
/// learned to give this chest pain a LOW risk, so the card is shown even when
/// the result is green. Light red with a red border and icon, like an alert.
class _TypicalAnginaCard extends StatelessWidget {
  const _TypicalAnginaCard();

  @override
  Widget build(BuildContext context) {
    return Container(
      key: const Key('typicalAnginaNote'),
      padding: const EdgeInsets.all(14),
      decoration: BoxDecoration(
        color: AppColors.errorCard,
        border: Border.all(color: AppColors.riskHigh, width: 1.5),
        borderRadius: BorderRadius.circular(AppTheme.radiusSmall),
      ),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          const Icon(Icons.warning_amber_rounded, color: AppColors.riskHigh, size: 28),
          const SizedBox(width: 10),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(RiskResult.typicalAnginaTitle, style: AppFonts.heading(size: 16)),
                const SizedBox(height: 6),
                Text(RiskResult.typicalAnginaNote, style: AppFonts.body(size: 14)),
                const SizedBox(height: 8),
                // The emergency line in bold red, so it stands out
                Text(RiskResult.typicalAnginaEmergency,
                    style: AppFonts.body(size: 14, weight: FontWeight.w700, color: AppColors.riskHigh)),
              ],
            ),
          ),
        ],
      ),
    );
  }
}
