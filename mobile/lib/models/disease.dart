// =============================================================================
// MODELS: plain data classes. No widgets here, just information.
// (In MVC terms this is the "M". Screens are the "V", services the "C".)
// =============================================================================
import 'package:flutter/material.dart';

import '../theme/app_theme.dart';

/// The three diseases the app screens for (report Section 1.6).
/// An enum is a fixed list of choices, so a typo like "hart" is impossible.
enum Disease {
  heart('Heart Disease', Icons.favorite),
  diabetes('Diabetes Mellitus', Icons.bloodtype),
  stroke('Stroke', Icons.psychology);

  const Disease(this.label, this.icon);

  /// The name shown on screen.
  final String label;

  /// The icon used for this disease (e.g. on My Activity).
  final IconData icon;
}

/// Which AI model made a result. There are 7: the quick check has one per
/// disease, the deep check one per disease plus heart without a stress test.
/// Each one has its own two numbers, so each one gets its own colour cut-offs.
///
/// Where the numbers come from (in %):
///   average   = the share of people WITH the disease in that model's training
///               data (e.g. 9.42 = about 9 in 100 people in the BRFSS survey)
///   threshold = the point where the model says "likely", report Table 4.6
///               (quick diabetes: the class-weight rule 1 / (1 + 2.61))
enum RiskCheck {
  quickHeart(average: 9.42, threshold: 20.29,
      intro: 'In the survey data the model learned from,',
      who: 'people had heart disease or a heart attack'),
  quickStroke(average: 4.06, threshold: 11.36,
      intro: 'In the survey data the model learned from,',
      who: 'people had a stroke'),
  quickDiabetes(average: 15.76, threshold: 100 / (1 + 2.61),
      intro: 'In the survey data the model learned from,',
      who: 'people had prediabetes or diabetes'),
  deepHeart(average: 55.3, threshold: 41.72,
      intro: 'Among the hospital patients the model learned from (people sent for heart tests),',
      who: 'had heart disease'),
  deepHeartNoStressTest(average: 55.3, threshold: 36.8,
      intro: 'Among the hospital patients the model learned from (people sent for heart tests),',
      who: 'had heart disease'),
  deepStroke(average: 4.9, threshold: 12.23,
      intro: 'In the data the model learned from,',
      who: 'people had a stroke'),
  deepDiabetes(average: 8.8, threshold: 42.59,
      intro: 'In the data the model learned from,',
      who: 'people had diabetes');

  const RiskCheck({
    required this.average,
    required this.threshold,
    required this.intro,
    required this.who,
  });

  final double average;   // % of people with the disease in the training data
  final double threshold; // % where the model judges the disease likely
  final String intro;     // start of the "about N in 100" sentence
  final String who;       // end of it, after "about N in 100"

  /// Below this = low (green). The smaller of the two numbers, rounded to one
  /// decimal like the percentages the API sends (9.42 -> 9.4).
  double get lowBelow => _oneDecimal(average < threshold ? average : threshold);

  /// From this up = high (red). The bigger of the two numbers, rounded the same way.
  double get highFrom => _oneDecimal(average > threshold ? average : threshold);

  /// The average as the app compares it with a result (one decimal, like the result).
  double get averageRounded => _oneDecimal(average);

  /// 27.701 -> 27.7
  static double _oneDecimal(double x) => (x * 10).roundToDouble() / 10;
}

/// Low / moderate / high, worked out from a percentage.
enum RiskLevel {
  low('low', AppColors.riskLow),
  moderate('moderate', AppColors.riskModerate),
  high('high', AppColors.riskHigh);

  const RiskLevel(this.word, this.color);
  final String word;
  final Color color;

  /// Low below the smaller of (average, threshold), high from the bigger one,
  /// moderate in between. Each check has its own numbers (see RiskCheck).
  static RiskLevel fromPercent(double percent, RiskCheck check) {
    if (percent >= check.highFrom) {
      return RiskLevel.high;
    } else if (percent >= check.lowBelow) {
      return RiskLevel.moderate;
    } else {
      return RiskLevel.low;
    }
  }
}

/// One prediction: which disease, and how likely.
class RiskResult {
  const RiskResult({
    required this.disease,
    required this.percent,
    this.explanation,
    this.withoutStressTest = false,
    this.quick = false,
  });

  final Disease disease;
  final double percent;         // 0-100; the API gives one decimal (e.g. 70.4, 0.2)
  final String? explanation;    // deep checks: the API's notes + disclaimer
  final bool withoutStressTest; // heart only: made by the reduced model (7 readings)
  final bool quick;             // true = Quick Prediction, false = Deep Check (and History)

  /// The small note shown for a heart check without a stress test.
  static const noStressTestNote =
      'Check without a stress test: uses 7 readings, slightly less precise.';

  /// Which of the 7 models made this result (it decides the colour cut-offs).
  RiskCheck get check {
    if (quick) {
      return switch (disease) {
        Disease.heart => RiskCheck.quickHeart,
        Disease.stroke => RiskCheck.quickStroke,
        Disease.diabetes => RiskCheck.quickDiabetes,
      };
    } else if (withoutStressTest) {
      return RiskCheck.deepHeartNoStressTest;
    } else {
      return switch (disease) {
        Disease.heart => RiskCheck.deepHeart,
        Disease.stroke => RiskCheck.deepStroke,
        Disease.diabetes => RiskCheck.deepDiabetes,
      };
    }
  }

  /// Low / moderate / high: what the screens use for the colour.
  RiskLevel get level => RiskLevel.fromPercent(percent, check);

  /// "50" for 50.0, "70.4" for 70.4: whole numbers without ".0", like the mockups.
  String get percentText =>
      percent == percent.roundToDouble() ? '${percent.toInt()}' : percent.toStringAsFixed(1);
}
