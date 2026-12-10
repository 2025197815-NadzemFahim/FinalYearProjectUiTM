// =============================================================================
// 6. QUICK PREDICTION RESULT INTERFACE (Figure 3.20)
//
//   <-
//   | (50%) Heart Disease                ^ |   <- opened (highest risk)
//   |       [ High risk ]                  |      ring + risk word (UI refresh)
//   |   Your responses indicate ...        |
//   |          [ Deep Check ]              |
//   | (40%) Diabetes Mellitus            v |   <- closed, tap to open
//   | (20%) Stroke                       v |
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
import '../widgets/phone_width.dart';
import '../widgets/primary_button.dart';
import '../widgets/risk_visuals.dart';
import 'deep_check_input_screen.dart';

class QuickPredictionResultScreen extends StatelessWidget {
  const QuickPredictionResultScreen({super.key, required this.services, required this.results});

  final AppServices services;
  final List<RiskResult> results;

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

/// What appears inside an opened card: the sentence and the Deep Check button.
class _CardBody extends StatelessWidget {
  const _CardBody({required this.services, required this.result});

  final AppServices services;
  final RiskResult result;

  @override
  Widget build(BuildContext context) {
    return Column(
      children: [
        Text(
          PredictionService.quickSummary(result),
          textAlign: TextAlign.center,
          style: AppFonts.body(size: 15),
        ),
        const SizedBox(height: 20),
        PrimaryButton(
          key: Key('deepCheck-${result.disease.name}'),
          label: 'Deep Check',
          width: 180,
          onPressed: () => Navigator.of(context).push(MaterialPageRoute(
            builder: (_) => DeepCheckInputScreen(services: services, disease: result.disease),
          )),
        ),
      ],
    );
  }
}
