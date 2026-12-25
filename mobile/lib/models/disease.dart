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
///   threshold = the point where the model says "likely", report Table 4.9
///               (quick diabetes: the class-weight rule 1 / (1 + 2.321))
enum RiskCheck {
  quickHeart(average: 9.42, threshold: 19.88,
      intro: 'In the survey data the model learned from,',
      who: 'people had heart disease or a heart attack'),
  quickStroke(average: 4.06, threshold: 11.98,
      intro: 'In the survey data the model learned from,',
      who: 'people had a stroke'),
  quickDiabetes(average: 15.76, threshold: 100 / (1 + 2.321),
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

  /// 30.111 -> 30.1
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

/// One risk factor the person has, e.g. "BMI 30.4" (from the API's
/// "risk_factors" list).
class RiskFactor {
  const RiskFactor({required this.id, required this.label, this.riskIfHealthy});

  final String id;             // "bmi", "high_bp", "age"... (picks the "How to lower your risk" links)
  final String label;          // shown on screen: "BMI 30.4"
  final double? riskIfHealthy; // the model's % if ONLY this reading were healthy (what-if);
                               // null = it can't change (age) or it would not lower the %

  /// {"id": "bmi", "label": "BMI 30.4", "risk_if_healthy": 21.8}
  factory RiskFactor.fromJson(Map<String, dynamic> json) {
    final ifHealthy = json['risk_if_healthy'] as num?;
    return RiskFactor(
      id: json['id'] as String,
      label: json['label'] as String,
      riskIfHealthy: ifHealthy?.toDouble(), // "?." = stays null when it is null
    );
  }
}

/// How common the disease is among people of the same sex and age group in
/// the survey the quick model learned from (BRFSS 2015).
class PeerRate {
  const PeerRate({required this.sex, required this.ageGroup, required this.percent});

  final String sex;      // "male" or "female"
  final String ageGroup; // "50-54" ... "80 and over"
  final double percent;  // % of them who had the disease

  /// {"sex": "male", "age_group": "50-54", "percent": 14.2, "people": 11509}
  factory PeerRate.fromJson(Map<String, dynamic> json) {
    return PeerRate(
      sex: json['sex'] as String,
      ageGroup: json['age_group'] as String,
      percent: (json['percent'] as num).toDouble(),
    );
  }
}

/// The second quick-check model (diabetes card only): the chance that the
/// person's HbA1c (average blood sugar) is 5.7% or above, where the prediabetes
/// range starts. Trained on NHANES 2015-2020, where everyone had an HbA1c test.
class HbA1cEstimate {
  const HbA1cEstimate({required this.percent, required this.higherChance, required this.note});

  final double percent;      // 0-100: chance that HbA1c is 5.7% or above
  final bool higherChance;   // the model's own cut-off decided it (the app adds no number)
  final String note;         // the API's sentence, shown as it is

  /// {"risk_percent": 51.2, "higher_chance": true, "note": "Your answers suggest ..."}
  factory HbA1cEstimate.fromJson(Map<String, dynamic> json) {
    return HbA1cEstimate(
      percent: (json['risk_percent'] as num).toDouble(),
      higherChance: json['higher_chance'] as bool,
      note: json['note'] as String,
    );
  }
}

/// One prediction: which disease, and how likely.
class RiskResult {
  const RiskResult({
    required this.disease,
    required this.percent,
    this.explanation,
    this.withoutStressTest = false,
    this.typicalAngina = false,
    this.quick = false,
    this.riskFactors = const [],
    this.riskFactorTotal = 0,
    this.notes = const [],
    this.peer,
    this.hba1cEstimate,
  });

  final Disease disease;
  final double percent;         // 0-100; the API gives one decimal (e.g. 70.4, 0.2)
  final String? explanation;    // deep checks: the API's notes + disclaimer
  final bool withoutStressTest; // heart only: made by the reduced model (7 readings)
  final bool typicalAngina;     // heart only: the user chose Typical Angina as the chest pain
                                // type (safety note, Section 4.6.5)
  final bool quick;             // true = Quick Prediction, false = Deep Check (and History)

  // ---- added for the SV's feedback (December 2026). All optional: older
  // results (and History, which only saves the notes) simply leave them empty.
  final List<RiskFactor> riskFactors; // the risk factors this person has, in the API's order
  final int riskFactorTotal;          // how many the check looks at (the N in "3 of N"); 0 = unknown
  final List<String> notes;           // the API's longer notes, one per risk factor
  final PeerRate? peer;               // quick checks: people of the same sex and age (null = unknown)
  final HbA1cEstimate? hba1cEstimate; // quick diabetes only: the HbA1c model (null = not sent)

  /// The small note shown for a heart check without a stress test.
  static const noStressTestNote =
      'Check without a stress test: uses 7 readings, slightly less precise.';

  // ---- Typical angina safety note (Section 4.6.5). In the outside test (303
  // patients in Iran) most people with typical angina had heart disease, but
  // the heart models gave them a LOW %, because in the UCI training data this
  // chest pain was often not heart disease. So the app adds a "see a doctor"
  // note instead of changing the %. The definition and the 999 line use the
  // same words as the chest pain guide (assets/tutorials.json).

  /// The value the form sends as "chest_pain_type" for Typical Angina. The form
  /// (deep_check_form.dart) and the prediction service both use this constant.
  static const typicalAnginaValue = 'typical angina';

  static const typicalAnginaTitle = 'Please see a doctor about your chest pain';
  static const typicalAnginaNote =
      'You chose typical angina: pressure or tightness in the chest that comes with effort '
      'or stress and goes away with rest. This is a common sign of narrowed heart arteries, '
      'so please have it checked by a doctor, whatever the percentage above says. The model '
      'learned from hospital records in which this kind of chest pain was often given a '
      'lower risk, so for you the percentage may be too low.';
  static const typicalAnginaEmergency =
      'Severe chest pain, or pain with sweating or shortness of breath, is an emergency. '
      'Call 999 at once.';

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
  String get percentText => formatPercent(percent);

  /// The same writing for any %: 84.0 -> "84", 21.8 -> "21.8".
  static String formatPercent(double p) =>
      p == p.roundToDouble() ? '${p.toInt()}' : p.toStringAsFixed(1);

  /// Why a deep check is recommended (the SV's point: a low-looking % should
  /// not stop people from checking further). An EMPTY list = not recommended.
  /// It is recommended when ANY of these is true:
  ///   1. there are 2 or more risk factors
  ///   2. the result is above people of the same sex and age
  ///   3. the risk level is not low (moderate or high)
  List<String> get deepCheckReasons {
    final reasons = <String>[];
    if (riskFactors.length >= 2) {
      reasons.add('you have ${riskFactors.length} risk factors');
    }
    final peerRate = peer; // a local copy, so Dart knows it can't change
    if (peerRate != null && percent > peerRate.percent) {
      reasons.add('your result is above people your age');
    }
    if (level != RiskLevel.low) {
      reasons.add('your risk level is ${level.word}');
    }
    return reasons;
  }
}
