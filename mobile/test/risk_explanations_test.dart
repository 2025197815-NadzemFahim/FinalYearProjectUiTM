// Tests for the risk explanations added after the SV meeting (December 2026):
// the deep-check recommendation rule, the same-age sentence, the "How to lower
// your risk" links, and the Quick Result card that shows them.
//
// Run only these:  flutter test test/risk_explanations_test.dart
import 'dart:convert';
import 'dart:io';

import 'package:chronic_disease_app/models/disease.dart';
import 'package:chronic_disease_app/models/lifestyle_links.dart';
import 'package:chronic_disease_app/screens/deep_check_result_screen.dart';
import 'package:chronic_disease_app/screens/quick_prediction_result_screen.dart';
import 'package:chronic_disease_app/services/app_services.dart';
import 'package:chronic_disease_app/services/prediction_service.dart';
import 'package:chronic_disease_app/theme/app_theme.dart';
import 'package:chronic_disease_app/widgets/risk_details.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'auth_flow_test.dart' show FakeAuthService;
import 'guides_and_profile_test.dart' show diskGuides;

/// Men aged 50-54 in the survey (the API's "peer"), with [percent] who had the disease.
PeerRate men50(double percent) => PeerRate(sex: 'male', ageGroup: '50-54', percent: percent);

/// [n] made-up risk factors (with a what-if number each).
List<RiskFactor> factors(int n) => [
      for (var i = 0; i < n; i++) RiskFactor(id: 'f$i', label: 'Factor $i', riskIfHealthy: 1),
    ];

/// A quick HEART result (green below 9.4%, red from 19.9%).
RiskResult quickHeart(double percent, {int factorCount = 0, PeerRate? peer}) => RiskResult(
    disease: Disease.heart, percent: percent, quick: true,
    riskFactors: factors(factorCount), riskFactorTotal: 8, peer: peer);

void main() {
  // --------------------------------------------------- deep check recommended?
  group('deepCheckReasons (when a deep check is recommended)', () {
    test('low risk, 0 or 1 factor, below people of the same age -> not recommended', () {
      expect(quickHeart(5, factorCount: 0, peer: men50(6.7)).deepCheckReasons, isEmpty);
      expect(quickHeart(5, factorCount: 1, peer: men50(6.7)).deepCheckReasons, isEmpty);
    });

    test('2 or more risk factors alone -> recommended', () {
      expect(quickHeart(5, factorCount: 2, peer: men50(6.7)).deepCheckReasons,
          ['you have 2 risk factors']);
    });

    test('above people of the same age alone -> recommended', () {
      // 8% is still low (below 9.4%), but above the 6.7% of men aged 50-54
      expect(quickHeart(8, factorCount: 1, peer: men50(6.7)).deepCheckReasons,
          ['your result is above people your age']);
    });

    test('a moderate or high level alone -> recommended', () {
      expect(quickHeart(15, peer: men50(20)).deepCheckReasons, ['your risk level is moderate']);
      expect(quickHeart(25, peer: men50(30)).deepCheckReasons, ['your risk level is high']);
    });

    test('no same-age rate (demo / History) does not count as "above"', () {
      expect(quickHeart(5).deepCheckReasons, isEmpty);
    });

    test('the reasons as one sentence', () {
      expect(PredictionService.deepCheckAdvice(['you have 3 risk factors']),
          'You have 3 risk factors.');
      expect(
          PredictionService.deepCheckAdvice(
              ['you have 3 risk factors', 'your result is above people your age']),
          'You have 3 risk factors and your result is above people your age.');
      expect(
          PredictionService.deepCheckAdvice([
            'you have 3 risk factors',
            'your result is above people your age',
            'your risk level is high',
          ]),
          'You have 3 risk factors, your result is above people your age and '
          'your risk level is high.');
    });
  });

  // ------------------------------------------------- the same-age sentence
  group('peerComparison (people of the same sex and age)', () {
    test('diabetes example: "about 14 in 100 ... about 3 times that"', () {
      final r = RiskResult(disease: Disease.diabetes, percent: 40, quick: true, peer: men50(14.2));
      expect(PredictionService.peerComparison(r),
          'Among men aged 50-54 in the survey, about 14 in 100 had prediabetes or diabetes. '
          'Your result is about 3 times that.');
    });

    test('a group under 1%: "fewer than 1 in 100", and no "times"', () {
      // 3% is 5 times 0.6%, but a ratio on such a small group would mislead
      const r = RiskResult(disease: Disease.stroke, percent: 3, quick: true,
          peer: PeerRate(sex: 'female', ageGroup: '25-29', percent: 0.6));
      final text = PredictionService.peerComparison(r)!;
      expect(text, 'Among women aged 25-29 in the survey, fewer than 1 in 100 had a stroke. '
          'Your result is above that.');
      expect(text, isNot(contains('times')));
    });

    test('below, above, and the oldest group', () {
      expect(PredictionService.peerComparison(quickHeart(5, peer: men50(6.7))),
          endsWith('had heart disease or a heart attack. Your result is below that.'));
      expect(PredictionService.peerComparison(quickHeart(10, peer: men50(6.7))),
          endsWith('Your result is above that.')); // 1.5 times: "above", not "2 times"
      const old = RiskResult(disease: Disease.heart, percent: 30, quick: true,
          peer: PeerRate(sex: 'male', ageGroup: '80 and over', percent: 31.5));
      expect(PredictionService.peerComparison(old), startsWith('Among men aged 80 and over'));
    });

    test('no same-age rate -> null, and the summary falls back to the whole survey', () {
      final r = quickHeart(50);
      expect(PredictionService.peerComparison(r), isNull);
      expect(PredictionService.quickSummary(r), contains('In the survey data the model learned from'));
    });

    test('the quick summary uses it, and keeps the diabetes "(40% = ...)" part', () {
      final r = RiskResult(disease: Disease.diabetes, percent: 40, quick: true, peer: men50(14.2));
      final text = PredictionService.quickSummary(r);
      expect(text, contains('(40% = your chance of prediabetes or diabetes)'));
      expect(text, contains('Among men aged 50-54 in the survey'));
      expect(text, isNot(contains('In the survey data the model learned from')));
    });
  });

  // ------------------------------------------------- the lifestyle links
  group('lifestyle links (assets/lifestyle_links.json)', () {
    final links = LifestyleLinks.fromJson(
        jsonDecode(File('assets/lifestyle_links.json').readAsStringSync()) as Map<String, dynamic>);

    test('every risk factor the API can send has links, except age', () {
      const ids = ['high_bp', 'high_chol', 'bmi', 'smoking', 'inactive', 'diet', 'alcohol',
          'glucose', 'hba1c', 'high_sugar', 'heart_disease', 'ecg', 'max_heart_rate',
          'exercise_angina', 'st_depression'];
      for (final id in ids) {
        expect(links.byFactor[id], isNotEmpty, reason: id);
      }
      expect(links.byFactor['age'], isNull);
      expect(links.linksFor(['age']), isEmpty);
    });

    test('at most 4, in the order given, the same link only once', () {
      // bmi and diet share the "Diet, exercise and your heart" video
      final chosen = links.linksFor(['bmi', 'diet', 'high_bp', 'smoking']);
      expect(chosen, hasLength(LifestyleLinks.maxLinks));
      expect(chosen.first.title, 'Diet, exercise and your heart'); // bmi's first link
      expect({for (final l in chosen) l.url}, hasLength(chosen.length)); // no duplicates
    });
  });

  // ------------------------------------------------- the Quick Result card
  group('Quick Result card', () {
    setUp(() => AppFonts.useGoogleFonts = false);

    // The example from the API: 4 factors (the first two with a what-if), 7 checked
    const result = RiskResult(
      disease: Disease.diabetes,
      percent: 37.8,
      quick: true,
      riskFactorTotal: 7,
      riskFactors: [
        RiskFactor(id: 'bmi', label: 'BMI 30.4', riskIfHealthy: 21.8),
        RiskFactor(id: 'high_chol', label: 'High cholesterol', riskIfHealthy: 23.8),
        RiskFactor(id: 'age', label: 'Age 52'),
      ],
      notes: ['BMI 30.4 is in the obese range for Asian adults.', 'You are 52.'],
      peer: PeerRate(sex: 'male', ageGroup: '50-54', percent: 14.2),
    );
    // A second result with more factors, so there are more than 4 links to choose from
    const other = RiskResult(
      disease: Disease.heart,
      percent: 18.4,
      quick: true,
      riskFactorTotal: 8,
      riskFactors: [
        RiskFactor(id: 'high_bp', label: 'High blood pressure', riskIfHealthy: 9.5),
        RiskFactor(id: 'smoking', label: 'Smoking', riskIfHealthy: 10.7),
        RiskFactor(id: 'alcohol', label: 'Alcohol', riskIfHealthy: 18),
      ],
    );

    Future<void> openScreen(WidgetTester tester) async {
      final services = AppServices(auth: FakeAuthService(), tutorials: diskGuides());
      await tester.pumpWidget(MaterialApp(
        home: QuickPredictionResultScreen(services: services, results: const [result, other]),
      ));
      await tester.pumpAndSettle();
    }

    testWidgets('shows "Risk factors: 3 of 7", what raises it, and the recommendation',
        (tester) async {
      await openScreen(tester);
      expect(find.text('Risk factors: 3 of 7'), findsOneWidget);
      expect(find.text('BMI 30.4'), findsOneWidget); // a chip
      expect(find.text('BMI 30.4: about 21.8% if this were healthy'), findsOneWidget);
      expect(find.text('Age 52: about'), findsNothing); // no what-if line for age
      expect(find.byKey(const Key('whatIfCaveat')), findsOneWidget); // under the what-if lines
      expect(find.text('Deep check recommended'), findsOneWidget);
      // 37.8% is also "high" on the quick diabetes cut-off (30.1%): three reasons
      expect(
          find.text('You have 3 risk factors, your result is above people your age and '
              'your risk level is high.'),
          findsOneWidget);
    });

    testWidgets('"More details" opens all the notes', (tester) async {
      await openScreen(tester);
      await tester.ensureVisible(find.byKey(const Key('moreDetails'))); // the test screen is short
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const Key('moreDetails')));
      await tester.pumpAndSettle();
      expect(find.text('Why your estimate is this high'), findsOneWidget);
      expect(find.text('BMI 30.4 is in the obese range for Asian adults.'), findsOneWidget);
    });

    testWidgets('"How to lower your risk" shows at most 4 links', (tester) async {
      await openScreen(tester);
      await tester.scrollUntilVisible(find.byKey(const Key('lowerYourRisk')), 200,
          scrollable: find.byType(Scrollable).first);
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('startSimple')), findsOneWidget);
      expect(find.byKey(const Key('lifestyleLink-3')), findsOneWidget);
      expect(find.byKey(const Key('lifestyleLink-4')), findsNothing); // never a 5th
    });
  });

  // ----------------------- Deep Result: "How to lower your risk" heading
  group('Deep-Check Result: "How to lower your risk"', () {
    setUp(() => AppFonts.useGoogleFonts = false);

    /// Opens a new deep stroke result (riskFactorTotal > 0, so it has parts)
    /// with the given risk factors.
    Future<void> openResult(WidgetTester tester, List<RiskFactor> riskFactors) async {
      final services = AppServices(auth: FakeAuthService(), tutorials: diskGuides());
      final result = RiskResult(disease: Disease.stroke, percent: 12,
          riskFactors: riskFactors, riskFactorTotal: 6);
      await tester.pumpWidget(MaterialApp(
        home: DeepCheckResultScreen(services: services, result: result),
      ));
      await tester.pumpAndSettle();
    }

    testWidgets('only age (no links): no empty heading', (tester) async {
      await openResult(tester, const [RiskFactor(id: 'age', label: 'Age 70')]);
      expect(find.text('Age 70'), findsOneWidget); // the chip is still there
      expect(find.text('How to lower your risk'), findsNothing);
      expect(find.byKey(const Key('lifestyleLink-0')), findsNothing);
    });

    testWidgets('a factor with links: heading and links', (tester) async {
      await openResult(tester, const [
        RiskFactor(id: 'age', label: 'Age 70'),
        RiskFactor(id: 'high_bp', label: 'High blood pressure', riskIfHealthy: 8),
      ]);
      expect(find.text('How to lower your risk'), findsOneWidget);
      expect(find.byKey(const Key('lifestyleLink-0')), findsOneWidget);
    });
  });

  // ------------- the HbA1c estimate (second quick model) on the diabetes card
  group('Quick Result card: HbA1c estimate', () {
    setUp(() => AppFonts.useGoogleFonts = false);

    const higher = HbA1cEstimate(percent: 51.2, higherChance: true,
        note: 'Your answers suggest a higher chance that your HbA1c is 5.7% or above.');

    /// The quick result screen with a diabetes result (given [estimate]), heart and stroke,
    /// with every card opened (a closed card does not build its contents).
    Future<void> openAll(WidgetTester tester, HbA1cEstimate? estimate) async {
      // A tall test screen, so all three opened cards are built at the same time
      // (a list only builds what is on screen)
      tester.view.physicalSize = const Size(800, 4000);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.reset);

      final services = AppServices(auth: FakeAuthService(), tutorials: diskGuides());
      final results = [
        RiskResult(disease: Disease.diabetes, percent: 40, quick: true, hba1cEstimate: estimate),
        const RiskResult(disease: Disease.heart, percent: 30, quick: true),
        const RiskResult(disease: Disease.stroke, percent: 10, quick: true),
      ];
      await tester.pumpWidget(MaterialApp(
        home: QuickPredictionResultScreen(services: services, results: results),
      ));
      await tester.pumpAndSettle();
      // The first card starts open; open the other two
      for (final label in [Disease.heart.label, Disease.stroke.label]) {
        await tester.tap(find.text(label));
        await tester.pumpAndSettle();
      }
    }

    /// The HbA1c section inside one disease's card.
    Finder estimateIn(Disease disease) => find.descendant(
        of: find.byKey(Key('quickResult-${disease.name}')),
        matching: find.byKey(const Key('hba1cEstimate')));

    testWidgets('diabetes card shows the estimate; heart and stroke never do', (tester) async {
      await openAll(tester, higher);
      expect(estimateIn(Disease.diabetes), findsOneWidget);
      expect(find.text('Blood sugar (HbA1c) estimate'), findsOneWidget);
      expect(find.text('About 51.2% chance that your HbA1c is 5.7% or above.'), findsOneWidget);
      expect(find.text(higher.note), findsOneWidget); // the API's note, as it is
      // heart and stroke are open (their buttons are built) but have no estimate
      expect(find.byKey(const Key('deepCheck-heart')), findsOneWidget);
      expect(find.byKey(const Key('deepCheck-stroke')), findsOneWidget);
      expect(estimateIn(Disease.heart), findsNothing);
      expect(estimateIn(Disease.stroke), findsNothing);
      // the Deep Check button is still there on the diabetes card
      expect(find.byKey(const Key('deepCheck-diabetes')), findsOneWidget);
    });

    testWidgets('no estimate (null or older API): no section, button still there', (tester) async {
      await openAll(tester, null);
      expect(find.byKey(const Key('hba1cEstimate')), findsNothing);
      expect(find.text('Blood sugar (HbA1c) estimate'), findsNothing);
      expect(find.byKey(const Key('deepCheck-diabetes')), findsOneWidget);
    });
  });

  // --------------- the "not the effect of a treatment" note under the what-ifs
  group('What-if caveat', () {
    setUp(() => AppFonts.useGoogleFonts = false);

    /// Opens a new deep stroke result with these factors and one note each.
    Future<void> openDeep(WidgetTester tester, List<RiskFactor> riskFactors) async {
      final services = AppServices(auth: FakeAuthService(), tutorials: diskGuides());
      final result = RiskResult(disease: Disease.stroke, percent: 12,
          riskFactors: riskFactors, riskFactorTotal: 6,
          notes: [for (final f in riskFactors) 'Note for ${f.label}.']);
      await tester.pumpWidget(MaterialApp(
        home: DeepCheckResultScreen(services: services, result: result),
      ));
      await tester.pumpAndSettle();
    }

    testWidgets('deep result with a what-if number: note shown', (tester) async {
      await openDeep(tester, const [
        RiskFactor(id: 'age', label: 'Age 70'),
        RiskFactor(id: 'high_bp', label: 'High blood pressure', riskIfHealthy: 8),
      ]);
      expect(find.text('Why your estimate is this high'), findsOneWidget);
      expect(find.text(WhatIfCaveat.text), findsOneWidget);
    });

    testWidgets('deep result with only age (no what-if number): no note', (tester) async {
      await openDeep(tester, const [RiskFactor(id: 'age', label: 'Age 70')]);
      expect(find.text('Why your estimate is this high'), findsOneWidget); // notes still shown
      expect(find.byKey(const Key('whatIfCaveat')), findsNothing);
    });

    testWidgets('quick card with no what-if number: no note', (tester) async {
      final services = AppServices(auth: FakeAuthService(), tutorials: diskGuides());
      const ageOnly = RiskResult(disease: Disease.stroke, percent: 3, quick: true,
          riskFactorTotal: 7, riskFactors: [RiskFactor(id: 'age', label: 'Age 70')]);
      await tester.pumpWidget(MaterialApp(
        home: QuickPredictionResultScreen(services: services, results: const [ageOnly]),
      ));
      await tester.pumpAndSettle();
      expect(find.text('What raises your estimate the most'), findsNothing);
      expect(find.byKey(const Key('whatIfCaveat')), findsNothing);
    });
  });

  // ------------------------------- typical angina safety note (Section 4.6.5)
  group('Deep-Check Result: typical angina note', () {
    setUp(() => AppFonts.useGoogleFonts = false);

    Future<void> openResult(WidgetTester tester, {required bool typicalAngina}) async {
      final services = AppServices(auth: FakeAuthService(), tutorials: diskGuides());
      // 12% heart without the stress test = green (low), where the note matters most
      final result = RiskResult(disease: Disease.heart, percent: 12,
          withoutStressTest: true, typicalAngina: typicalAngina);
      await tester.pumpWidget(MaterialApp(
        home: DeepCheckResultScreen(services: services, result: result),
      ));
      await tester.pumpAndSettle();
    }

    testWidgets('shown for typical angina, even when the result is low (green)', (tester) async {
      await openResult(tester, typicalAngina: true);
      expect(find.text('Low risk'), findsOneWidget); // the % and colour do not change
      expect(find.byKey(const Key('typicalAnginaNote')), findsOneWidget);
      expect(find.text(RiskResult.typicalAnginaTitle), findsOneWidget);
      expect(find.text(RiskResult.typicalAnginaEmergency), findsOneWidget);
    });

    testWidgets('not shown for other chest pain', (tester) async {
      await openResult(tester, typicalAngina: false);
      expect(find.byKey(const Key('typicalAnginaNote')), findsNothing);
    });
  });
}
