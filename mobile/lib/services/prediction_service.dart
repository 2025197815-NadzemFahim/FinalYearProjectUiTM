// =============================================================================
// PREDICTION SERVICE: how the app gets risk percentages (task U0).
//
//   PredictionService      what every version must do (the screens only see this)
//   ApiPredictionService   the REAL AI: calls the FastAPI backend
//                          POST /predict/quick and POST /predict/deep/{disease}
//   DemoPredictionService  sample numbers from the mockups, no backend needed
//                          (used by the tests, and by
//                          flutter run --dart-define=USE_DEMO_PREDICTIONS=true)
//
// The request bodies are built in models/api_payloads.dart; this file only
// sends them and turns the answers (or failures) into what the screens show.
// =============================================================================
import 'dart:async';
import 'dart:convert';

import 'package:http/http.dart' as http;

import '../models/disease.dart';

/// A prediction that couldn't be made. [message] is shown to the user as is.
class PredictionFailure implements Exception {
  const PredictionFailure(this.message);
  final String message;

  @override
  String toString() => message;
}

abstract class PredictionService {
  /// Quick Prediction (Model 1). All three diseases, highest risk first
  /// (report Section 1.6: "display the list ... highest to the lowest").
  Future<List<RiskResult>> quickPredict(Map<String, Object> request);

  /// Deep Check (Model 2) for one disease. The result's [RiskResult.explanation]
  /// holds the model's notes and the disclaimer.
  Future<RiskResult> deepCheck(Disease disease, Map<String, Object> request);

  /// Short text for the Quick Prediction Result cards (Figure 3.20): the risk
  /// level, how the result compares with the average, and the next step.
  static String quickSummary(RiskResult r) {
    // Quick diabetes: the API's % is 1 - P(no diabetes), so it covers both
    final String whatThePercentIs;
    if (r.disease == Disease.diabetes) {
      whatThePercentIs = ' (${r.percentText}% = your chance of prediabetes or diabetes)';
    } else {
      whatThePercentIs = '';
    }
    // People of the same sex and age when the API sent them, else the whole
    // survey (demo / offline)
    final comparison = peerComparison(r) ?? comparedWithAverage(r);
    return 'Your responses indicate a ${r.level.word} risk of '
        '${r.disease.label.toLowerCase()}$whatThePercentIs. $comparison '
        'Continue to the deep check for a more detailed evaluation.';
  }

  /// Two sentences comparing the result with people of the same sex and age
  /// group in the survey (null when the API sent no peer rate):
  ///   "Among men aged 50-54 in the survey, about 14 in 100 had prediabetes or
  ///    diabetes. Your result is about 3 times that."
  static String? peerComparison(RiskResult r) {
    final peer = r.peer;
    if (peer == null) {
      return null;
    }

    // "men aged 50-54" / "women aged 80 and over"
    final people = peer.sex == 'female' ? 'women' : 'men';
    // RiskCheck.who is "people had a stroke": here we only need "had a stroke"
    final who = r.check.who.replaceFirst('people ', '');

    // Sentence A: how many in 100 of them had the disease
    final String inHundred;
    if (peer.percent < 1) {
      inHundred = 'fewer than 1 in 100';
    } else {
      inHundred = 'about ${peer.percent.round()} in 100';
    }
    final sentenceA = 'Among $people aged ${peer.ageGroup} in the survey, $inHundred $who.';

    // Sentence B: below / above / "N times". "N times" only when the group's
    // rate is at least 1%: a tiny rate would give silly ratios like "40 times".
    final ratio = r.percent / peer.percent;
    final String sentenceB;
    if (r.percent < peer.percent) {
      sentenceB = 'Your result is below that.';
    } else if (ratio < 2 || peer.percent < 1) {
      sentenceB = 'Your result is above that.';
    } else {
      sentenceB = 'Your result is about ${ratio.round()} times that.';
    }
    return '$sentenceA $sentenceB';
  }

  /// The reasons from RiskResult.deepCheckReasons as one sentence:
  /// ["you have 3 risk factors", "your result is above people your age"]
  ///   -> "You have 3 risk factors and your result is above people your age."
  static String deepCheckAdvice(List<String> reasons) {
    if (reasons.isEmpty) {
      return '';
    }
    // "a", "a and b", "a, b and c"
    final String joined;
    if (reasons.length == 1) {
      joined = reasons.first;
    } else {
      final allButLast = reasons.sublist(0, reasons.length - 1).join(', ');
      joined = '$allButLast and ${reasons.last}';
    }
    // Capital letter at the start, full stop at the end
    return '${joined[0].toUpperCase()}${joined.substring(1)}.';
  }

  /// Two sentences: (A) how many people in the training data had the disease,
  /// (B) whether this result is below, above or several times that.
  static String comparedWithAverage(RiskResult r) {
    final check = r.check;

    // Sentence A: "about 9 in 100" (from the exact average, 9.42)
    final inHundred = check.average.round();
    final sentenceA = '${check.intro} about $inHundred in 100 ${check.who}.';

    // Sentence B: compare with the average, rounded like the result (9.42 -> 9.4),
    // so the words agree with the colour; "N times" uses the exact average
    final ratio = r.percent / check.average;
    final String sentenceB;
    if (r.percent < check.averageRounded) {
      sentenceB = 'Your result is below that.';
    } else if (ratio < 2) {
      sentenceB = 'Your result is above that.';
    } else {
      sentenceB = 'Your result is about ${ratio.round()} times that.';
    }
    return '$sentenceA $sentenceB';
  }

  /// The readings each deep-check model weighs most, in plain words (only what
  /// the form or the saved details really give it: models/deep_check_form.dart).
  static String _keyReadings(RiskResult r) {
    if (r.disease == Disease.heart && r.withoutStressTest) {
      return 'chest pain, blood pressure and cholesterol';
    } else {
      return switch (r.disease) {
        Disease.heart => 'chest pain, blood pressure, cholesterol and your stress-test results',
        Disease.diabetes => 'HbA1c, blood glucose, BMI and age',
        Disease.stroke => 'age, blood pressure, heart disease, blood glucose, BMI and smoking',
      };
    }
  }

  /// Paragraph for the Deep-Check Result screen (Figure 3.22), ending with the
  /// disclaimer the report requires ("a screening estimate, not a diagnosis").
  static String deepExplanation(RiskResult r) =>
      'Based on your deep check responses, the model estimates ${_article(r.percent)} '
      '${r.percentText}% likelihood of elevated ${r.disease.label.toLowerCase()} risk, '
      'reflecting patterns across key indicators such as ${_keyReadings(r)}. '
      '${comparedWithAverage(r)} This is a screening estimate, not a diagnosis. We recommend '
      'consulting a healthcare professional for further evaluation.';

  /// The same disclaimer the API sends (backend/app/main.py DISCLAIMER).
  static const disclaimer = 'This is a screening estimate, not a medical diagnosis. '
      'Please consult a healthcare professional.';

  /// Paragraph for a REAL deep-check result: the risk, the model's notes as
  /// bullet points, then the disclaimer. Used for a new result from the API and
  /// for saved results read back from the database (History).
  static String explainWithNotes(
    RiskResult r,
    List<String> notes, {
    String disclaimer = PredictionService.disclaimer,
  }) {
    final risk = riskParagraph(r);

    // One "bullet + note" line per note
    final bulletLines = [for (final note in notes) '• $note'];
    final bullets = bulletLines.join('\n');

    // Paragraphs separated by an empty line; no empty paragraph when there are no notes.
    return [risk, if (bullets.isNotEmpty) bullets, disclaimer].join('\n\n');
  }

  /// Did the person choose Typical Angina in a HEART deep check? (Both heart
  /// models: with and without the stress test.) Used by the real and the demo
  /// service, so the rule is written once.
  static bool choseTypicalAngina(Disease disease, Map<String, Object> request) =>
      disease == Disease.heart && request['chest_pain_type'] == RiskResult.typicalAnginaValue;

  /// The first paragraph of a deep-check result: the % and how it compares.
  /// (The Deep-Check Result screen shows it above the risk factors and notes.)
  static String riskParagraph(RiskResult r) =>
      'The model estimates ${_article(r.percent)} ${r.percentText}% likelihood of '
      '${r.disease.label.toLowerCase()}. ${comparedWithAverage(r)}';

  /// "an 80%", "an 8.5%", "an 11%", "an 18%" but "a 50%" (by how the number sounds).
  static String _article(double percent) {
    final p = percent.floor();
    // the numbers that start with a vowel sound: eight, eleven, eighteen, eighty...
    final soundsLikeVowel = p == 8 || p == 11 || p == 18 || (p >= 80 && p <= 89);
    return soundsLikeVowel ? 'an' : 'a';
  }
}

// =============================================================================
// The REAL AI
// =============================================================================
class ApiPredictionService implements PredictionService {
  ApiPredictionService({required this.baseUrl, required this.idToken, http.Client? client})
      : _client = client ?? http.Client();

  final String baseUrl;                     // config/api_config.dart: apiBaseUrl()
  final Future<String?> Function() idToken; // the login token (AuthService.idToken)
  final http.Client _client;

  static const _timeout = Duration(seconds: 30);

  /// The API's disease names -> the app's.
  static const _diseases = {
    'heart_disease': Disease.heart, 'heart': Disease.heart,
    'diabetes': Disease.diabetes,
    'stroke': Disease.stroke,
  };

  @override
  Future<List<RiskResult>> quickPredict(Map<String, Object> request) async {
    final body = await _post('/predict/quick', request);

    // One RiskResult per disease in the answer
    final answers = body['results'] as List;
    final results = [
      for (final r in answers) _quickResult(r as Map<String, dynamic>),
    ];
    results.sort((a, b) => b.percent.compareTo(a.percent)); // already sorted; kept to be safe
    return results;
  }

  /// One item of the quick answer's "results" list -> a RiskResult.
  RiskResult _quickResult(Map<String, dynamic> r) {
    final (factors, total) = parseRiskFactors(r['risk_factors']);
    final peer = r['peer'];
    final hba1c = r['hba1c_estimate']; // diabetes only; null or missing = hide the section
    return RiskResult(
      disease: _diseases[r['disease']]!,
      percent: (r['risk_percent'] as num).toDouble(),
      quick: true, // Quick Prediction: uses the quick models' cut-offs
      riskFactors: factors,
      riskFactorTotal: total,
      notes: [for (final note in r['explanation'] as List? ?? const []) '$note'],
      peer: peer is Map<String, dynamic> ? PeerRate.fromJson(peer) : null,
      hba1cEstimate: hba1c is Map<String, dynamic> ? HbA1cEstimate.fromJson(hba1c) : null,
    );
  }

  /// The API's "risk_factors": {"total": 7, "present": [...]} -> (the list, 7).
  /// Missing (an older API) -> (empty list, 0), so the screens hide that part.
  static (List<RiskFactor>, int) parseRiskFactors(Object? json) {
    if (json is! Map<String, dynamic>) {
      return (const <RiskFactor>[], 0);
    }
    final factors = [
      for (final f in json['present'] as List? ?? const [])
        RiskFactor.fromJson(f as Map<String, dynamic>),
    ];
    final total = (json['total'] as num?)?.toInt() ?? 0;
    return (factors, total);
  }

  @override
  Future<RiskResult> deepCheck(Disease disease, Map<String, Object> request) async {
    // Heart without the stress-test readings = the reduced model (task H1),
    // which has its own endpoint: /predict/deep/heart-reduced (7 readings)
    final withoutStressTest =
        disease == Disease.heart && !request.containsKey('max_heart_rate');
    // Typical angina chosen -> the result screen adds a "see a doctor" note
    final typicalAngina = PredictionService.choseTypicalAngina(disease, request);

    final String path;
    if (withoutStressTest) {
      path = 'heart-reduced';
    } else {
      path = switch (disease) {
        Disease.heart => 'heart',
        Disease.stroke => 'stroke',
        Disease.diabetes => 'diabetes',
      };
    }
    // Signed in -> send the login token, so the backend saves the result to the
    // user's history in Firestore (FR-10). Without it the check still works.
    final token = await idToken();
    final body = await _post('/predict/deep/$path', request, token: token);

    // The model's notes as text, and the risk
    final notes = [for (final note in body['explanation'] as List) '$note'];
    final percent = (body['risk_percent'] as num).toDouble();
    final result =
        RiskResult(disease: disease, percent: percent, withoutStressTest: withoutStressTest);

    // The API's own disclaimer, or ours if it sent none
    final disclaimer = body['disclaimer'] as String? ?? PredictionService.disclaimer;

    // The risk factors this person has (and how many the check looks at)
    final (factors, total) = parseRiskFactors(body['risk_factors']);

    return RiskResult(
      disease: disease,
      percent: result.percent,
      explanation: PredictionService.explainWithNotes(result, notes, disclaimer: disclaimer),
      withoutStressTest: withoutStressTest,
      typicalAngina: typicalAngina,
      riskFactors: factors,
      riskFactorTotal: total,
      notes: notes, // the same notes, kept as a list for the result screen's bullets
    );
  }

  /// POST [request] as JSON; return the JSON answer, or throw a PredictionFailure
  /// with a message a user (and you, while testing) can act on.
  Future<Map<String, dynamic>> _post(String path, Map<String, Object> request,
      {String? token}) async {
    // The headers: JSON, plus the login token when there is one
    final headers = {
      'Content-Type': 'application/json',
      if (token != null) 'Authorization': 'Bearer $token',
    };

    final http.Response res;
    try {
      final url = Uri.parse('$baseUrl$path');
      final sending = _client.post(url, headers: headers, body: jsonEncode(request));
      res = await sending.timeout(_timeout);
    } on TimeoutException {
      throw const PredictionFailure('The prediction server took too long to answer. '
          'Please try again.');
    } on http.ClientException {
      // No connection at all: wrong address, server not running, or (in Chrome) CORS
      throw PredictionFailure("Can't reach the prediction server at $baseUrl. "
          'Is the API running?');
    }

    // The answer as JSON (an empty answer counts as an empty map)
    final body = res.body.isEmpty ? <String, dynamic>{} : jsonDecode(res.body);
    if (res.statusCode == 200) {
      return body as Map<String, dynamic>;
    }

    // FastAPI's error answers have a "detail" field
    final detail = body is Map ? body['detail'] : null;
    throw PredictionFailure(switch (res.statusCode) {
      // 422: a reading outside the API's valid range (the forms should prevent this)
      422 => 'Some readings were not accepted: ${_describe422(detail)}',
      503 => 'The AI model is not available on the server: $detail',
      _ => 'The prediction server returned an error (${res.statusCode}).',
    });
  }

  /// FastAPI 422 detail: [{"loc": ["body", "age"], "msg": "..."}] -> "age: ...".
  static String _describe422(Object? detail) {
    // Not the usual list: show it as it is
    if (detail is! List) {
      return '$detail';
    }

    // One "field: message" per problem; the field is the last part of "loc"
    final problems = <String>[];
    for (final e in detail) {
      final field = (e['loc'] as List).last;
      problems.add('$field: ${e['msg']}');
    }
    return problems.join('; ');
  }
}

// =============================================================================
// Sample numbers (no backend): the mockups' values
// =============================================================================
class DemoPredictionService implements PredictionService {
  // Sample risk factors, notes and same-age rates in the shape the real API
  // sends (risk_factors / explanation / peer), for a man aged 52 with BMI 27.3.
  static const _heartFactors = [
    RiskFactor(id: 'high_bp', label: 'High blood pressure', riskIfHealthy: 38),
    RiskFactor(id: 'bmi', label: 'BMI 27.3', riskIfHealthy: 45),
    RiskFactor(id: 'age', label: 'Age 52'),
  ];
  static const _diabetesFactors = [
    RiskFactor(id: 'bmi', label: 'BMI 27.3', riskIfHealthy: 31.5),
    RiskFactor(id: 'high_chol', label: 'High cholesterol', riskIfHealthy: 34.2),
    RiskFactor(id: 'age', label: 'Age 52'),
  ];
  static const _strokeFactors = [
    RiskFactor(id: 'high_bp', label: 'High blood pressure', riskIfHealthy: 12),
    RiskFactor(id: 'smoking', label: 'Smoking', riskIfHealthy: 16.4),
  ];
  static const _heartNotes = [
    'You have been told you have high blood pressure. High blood pressure strains the heart '
        'and damages blood vessels over time. Without high blood pressure, the model\'s '
        'estimate would be 38% instead of 50%.',
    'BMI 27.3 is in the overweight range for Asian adults (23 to 27.4); a healthy BMI is 18.5 '
        'to 22.9. With a BMI of 22, the model\'s estimate would be 45% instead of 50%.',
    'You are 52. The risk of heart disease rises from age 45 in men and 55 in women.',
  ];
  static const _diabetesNotes = [
    'BMI 27.3 is in the overweight range for Asian adults (23 to 27.4); a healthy BMI is 18.5 '
        'to 22.9. With a BMI of 22, the model\'s estimate would be 31.5% instead of 40%.',
    'You have been told you have high cholesterol. Without high cholesterol, the model\'s '
        'estimate would be 34.2% instead of 40%.',
    'You are 52. Type 2 diabetes becomes more common from age 45.',
  ];
  static const _strokeNotes = [
    'You have been told you have high blood pressure. Without high blood pressure, the '
        'model\'s estimate would be 12% instead of 20%.',
    'You have smoked at least 100 cigarettes in your life. If you had never smoked, the '
        'model\'s estimate would be 16.4% instead of 20%.',
  ];

  // What the backend's HbA1c model returns for the same 52-year-old test person
  static const _diabetesHbA1c = HbA1cEstimate(
    percent: 51.2,
    higherChance: true,
    note: 'Your answers suggest a higher chance that your HbA1c (average blood sugar) is 5.7% '
        'or above, where the prediabetes range starts. Only a blood test can confirm it, so '
        'consider asking for an HbA1c test.',
  );

  @override
  Future<List<RiskResult>> quickPredict(Map<String, Object> request) async {
    await Future.delayed(const Duration(milliseconds: 600)); // pretend network delay
    final results = [
      // Sample values from Figure 3.20; the same-age rates are BRFSS men aged 50-54
      const RiskResult(disease: Disease.heart, percent: 50, quick: true,
          riskFactors: _heartFactors, riskFactorTotal: 8, notes: _heartNotes,
          peer: PeerRate(sex: 'male', ageGroup: '50-54', percent: 6.7)),
      const RiskResult(disease: Disease.diabetes, percent: 40, quick: true,
          riskFactors: _diabetesFactors, riskFactorTotal: 7, notes: _diabetesNotes,
          peer: PeerRate(sex: 'male', ageGroup: '50-54', percent: 14.2),
          hba1cEstimate: _diabetesHbA1c),
      const RiskResult(disease: Disease.stroke, percent: 20, quick: true,
          riskFactors: _strokeFactors, riskFactorTotal: 8, notes: _strokeNotes,
          peer: PeerRate(sex: 'male', ageGroup: '50-54', percent: 2.6)),
    ];
    results.sort((a, b) => b.percent.compareTo(a.percent)); // highest first
    return results;
  }

  @override
  Future<RiskResult> deepCheck(Disease disease, Map<String, Object> request) async {
    await Future.delayed(const Duration(milliseconds: 600));
    // Sample values: 80% for heart comes from Figure 3.22; the others are made up.
    final double percent = switch (disease) {
      Disease.heart => 80,
      Disease.diabetes => 62,
      Disease.stroke => 35,
    };
    // Sample risk factors and notes (the deep checks look at 8, 7 and 8 factors)
    final (factors, total, notes) = switch (disease) {
      Disease.heart => (_heartFactors, 8, _heartNotes),
      Disease.diabetes => (_diabetesFactors, 7, _diabetesNotes),
      Disease.stroke => (_strokeFactors, 8, _strokeNotes),
    };
    // Heart without the stress-test readings: marked like the real reduced check
    final withoutStressTest =
        disease == Disease.heart && !request.containsKey('max_heart_rate');
    // Typical angina chosen: the demo shows the safety note too
    final typicalAngina = PredictionService.choseTypicalAngina(disease, request);
    return RiskResult(disease: disease, percent: percent, withoutStressTest: withoutStressTest,
        typicalAngina: typicalAngina,
        riskFactors: factors, riskFactorTotal: total, notes: notes);
  }
}
