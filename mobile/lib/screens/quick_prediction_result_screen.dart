// =============================================================================
// 6. QUICK PREDICTION RESULT INTERFACE (Figure 3.20)
//
//   <-
//   | (50%) Heart Disease                ^ |   <- opened (highest risk)
//   |       [ High risk ]                  |      ring + risk word (UI refresh)
//   |   Your responses indicate ...        |   <- incl. people of your sex and age
//   |   Risk factors: 3 of 8  [..] [..]    |   <- SV feedback (Dec 2026): a count
//   |   What raises your estimate the most |   <- up to 3 what-if lines
//   |   [ Deep check recommended ... ]     |   <- or "looks healthy"
//   |          [ Deep Check ]              |
//   | (40%) Diabetes Mellitus            v |   <- closed, tap to open
//   | (20%) Stroke                       v |
//   | How to lower your risk               |   <- one section for all three
//
// One ExpandableCard per disease, highest risk first (the service sorts them).
// The % sits in a ring in the risk colour, with the risk word next to it.
// "Deep Check" opens the Deep-Check Input form for THAT disease (Figure 3.25).
// =============================================================================
import 'package:flutter/material.dart';

import '../models/disease.dart';
import '../navigation/app_tabs.dart';
import '../navigation/guides.dart';
import '../services/app_services.dart';
import '../services/prediction_service.dart';
import '../theme/app_theme.dart';
import '../widgets/app_back_button.dart';
import '../widgets/app_bottom_nav.dart';
import '../widgets/expandable_card.dart';
import '../widgets/float_in.dart';
import '../widgets/lower_your_risk.dart';
import '../widgets/phone_width.dart';
import '../widgets/primary_button.dart';
import '../widgets/risk_details.dart';
import '../widgets/risk_visuals.dart';
import '../widgets/secondary_button.dart';
import 'deep_check_input_screen.dart';

class QuickPredictionResultScreen extends StatelessWidget {
  const QuickPredictionResultScreen({super.key, required this.services, required this.results});

  final AppServices services;
  final List<RiskResult> results;

  /// The risk-factor ids of all three results for "How to lower your risk",
  /// taking turns: each disease's biggest factor first, then each one's
  /// second, and so on. So every disease gets a link near the top.
  List<String> get _factorIdsTakingTurns {
    final ids = <String>[];
    var longest = 0;
    for (final r in results) {
      if (r.riskFactors.length > longest) {
        longest = r.riskFactors.length;
      }
    }
    for (var place = 0; place < longest; place++) {
      for (final r in results) {
        if (place < r.riskFactors.length) {
          ids.add(r.riskFactors[place].id);
        }
      }
    }
    return ids;
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      bottomNavigationBar: const AppBottomNav(currentIndex: AppTabs.home),
      body: SafeArea(
        child: PhoneWidth(
          child: ListView(
            padding: const EdgeInsets.fromLTRB(20, 8, 20, 24),
            children: [
              const Align(alignment: Alignment.centerLeft, child: AppBackButton()),
              const SizedBox(height: 24),
              // One card per result. Only the first (highest risk) starts open.
              // The cards float in one after another (widgets/float_in.dart).
              for (var i = 0; i < results.length; i++)
                FloatIn(
                  group: 'quickResult',
                  index: i,
                  child: ExpandableCard(
                    key: Key('quickResult-${results[i].disease.name}'),
                    title: results[i].disease.label,
                    leading: RiskRing(result: results[i]),           // the % in a ring
                    badge: RiskChip(level: results[i].level),        // "High risk"
                    initiallyExpanded: i == 0,
                    child: _CardBody(services: services, result: results[i]),
                  ),
                ),
              const SizedBox(height: 8),
              // ---- one "How to lower your risk" section for all three diseases
              Container(
                key: const Key('lowerYourRisk'),
                padding: const EdgeInsets.all(18),
                decoration: AppTheme.cardDecoration(),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text('How to lower your risk', style: AppFonts.heading(size: 17)),
                    const SizedBox(height: 12),
                    LowerYourRiskSection(
                      guides: services.tutorials,
                      factorIds: _factorIdsTakingTurns,
                      showStartSimple: true,
                    ),
                  ],
                ),
              ),
              const SizedBox(height: 8),
              Center(
                child: TextButton.icon(
                  key: const Key('resultGuide'),
                  onPressed: () => openGuide(context, services, Guides.readingResults),
                  icon: const Icon(Icons.help_outline, size: 18),
                  label: const Text('What do these results mean?'),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

/// What appears inside an opened card: the sentence, the risk factors, what
/// raises the estimate, whether a deep check is recommended, and the button.
class _CardBody extends StatelessWidget {
  const _CardBody({required this.services, required this.result});

  final AppServices services;
  final RiskResult result;

  @override
  Widget build(BuildContext context) {
    // Opens the Deep-Check form for this disease
    void openDeepCheck() => Navigator.of(context).push(MaterialPageRoute(
          builder: (_) => DeepCheckInputScreen(services: services, disease: result.disease),
        ));

    // Recommended -> the main (gradient) button; otherwise the quieter one.
    // Either way the deep check is still there for anyone who wants it.
    final recommended = result.deepCheckReasons.isNotEmpty;
    final key = Key('deepCheck-${result.disease.name}');
    final Widget button;
    if (recommended) {
      button = PrimaryButton(key: key, label: 'Deep Check', width: 180, onPressed: openDeepCheck);
    } else {
      button = SecondaryButton(key: key, label: 'Deep Check', onPressed: openDeepCheck);
    }

    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch, // full width; texts choose their own alignment
      children: [
        Text(
          PredictionService.quickSummary(result),
          textAlign: TextAlign.center,
          style: AppFonts.body(size: 15),
        ),
        const SizedBox(height: 16),
        RiskFactorCount(result: result),
        const SizedBox(height: 14),
        WhatRaisesYourEstimate(result: result),
        const SizedBox(height: 12),
        DeepCheckAdvice(result: result),
        const SizedBox(height: 18),
        Center(child: button),
      ],
    );
  }
}
