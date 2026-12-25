// Tests for the REAL prediction service (services/prediction_service.dart), using a
// fake server (MockClient): it checks what the app sends and how it reads the
// API's answers and failures, without running the backend. Run: flutter test
import 'dart:convert';

import 'package:chronic_disease_app/models/disease.dart';
import 'package:chronic_disease_app/services/prediction_service.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

/// A service talking to a fake server that answers with [handler].
ApiPredictionService serviceWith(Future<http.Response> Function(http.Request) handler,
        {String? token = 'tok123'}) =>
    ApiPredictionService(
        baseUrl: 'http://api.test', idToken: () async => token, client: MockClient(handler));

/// The fake server's answer: [body] as JSON, with status 200 unless another is given.
http.Response json(Object body, [int status = 200]) =>
    http.Response(jsonEncode(body), status, headers: {'content-type': 'application/json'});

void main() {
  test('quick: posts JSON to /predict/quick and reads decimals, highest risk first', () async {
    late http.Request sent;
    final s = serviceWith((req) async {
      sent = req;
      return json({'results': [
        {'disease': 'diabetes', 'risk_percent': 70.4,
         'breakdown': {'prediabetes': 3.3, 'diabetes': 67.1}},
        {'disease': 'heart_disease', 'risk_percent': 49.1},
        {'disease': 'stroke', 'risk_percent': 0.2},
      ], 'disclaimer': '...'});
    });
    final results = await s.quickPredict({'age': 64});
    expect(sent.url.toString(), 'http://api.test/predict/quick');
    expect(sent.headers['Content-Type'], startsWith('application/json'));
    expect(jsonDecode(sent.body), {'age': 64});
    expect([for (final r in results) r.disease], [Disease.diabetes, Disease.heart, Disease.stroke]);
    expect([for (final r in results) r.percentText], ['70.4', '49.1', '0.2']); // not rounded to 0
  });

  test('deep: sends the login token and shows the API notes + disclaimer', () async {
    late http.Request sent;
    final s = serviceWith((req) async {
      sent = req;
      return json({'disease': 'heart', 'risk_percent': 84.0,
          'explanation': ['Resting blood pressure is in the hypertensive range (>= 140 mmHg).'],
          'disclaimer': 'This is a screening estimate, not a medical diagnosis.',
          'result_id': 'r1'});
    });
    final r = await s.deepCheck(Disease.heart, {'max_heart_rate': 132});
    expect(sent.url.path, '/predict/deep/heart');
    expect(sent.headers['Authorization'], 'Bearer tok123'); // -> saved to History by the backend
    expect(r.percentText, '84');
    expect(r.explanation, contains('an 84% likelihood of heart disease'));
    expect(r.explanation, contains('• Resting blood pressure'));
    expect(r.explanation, contains('not a medical diagnosis'));
  });

  test('deep: signed out -> no Authorization header (still works, just not saved)', () async {
    late http.Request sent;
    final s = serviceWith((req) async {
      sent = req;
      return json({'risk_percent': 12.9, 'explanation': [], 'disclaimer': 'd'});
    }, token: null);
    await s.deepCheck(Disease.stroke, {'bmi': 41.5});
    expect(sent.url.path, '/predict/deep/stroke');
    expect(sent.headers.containsKey('Authorization'), isFalse);
  });

  test('heart without stress-test readings: sent to the reduced model, marked as such', () async {
    late http.Request sent;
    final s = serviceWith((req) async {
      sent = req;
      return json({'disease': 'heart', 'risk_percent': 41.2,
          'explanation': ['Resting blood pressure is in the hypertensive range (>= 140 mmHg).'],
          'disclaimer': 'd', 'result_id': 'r2'});
    });
    final r = await s.deepCheck(Disease.heart, {'resting_bp': 146});
    expect(sent.url.path, '/predict/deep/heart-reduced');
    expect(sent.headers['Authorization'], 'Bearer tok123'); // still saved to History
    expect(jsonDecode(sent.body), {'resting_bp': 146});
    expect(r.percentText, '41.2');
    expect(r.withoutStressTest, isTrue);
    expect(r.explanation, contains('• Resting blood pressure'));
  });

  test('heart WITH stress-test readings: full model, not marked', () async {
    late http.Request sent;
    final s = serviceWith((req) async {
      sent = req;
      return json({'risk_percent': 60.0, 'explanation': [], 'disclaimer': 'd'});
    });
    final r = await s.deepCheck(Disease.heart, {'max_heart_rate': 150});
    expect(sent.url.path, '/predict/deep/heart');
    expect(r.withoutStressTest, isFalse);
  });

  test('a reading the API rejects (422) names the field', () async {
    final s = serviceWith((req) async => json({'detail': [
          {'loc': ['body', 'age'], 'msg': 'Input should be greater than or equal to 18'}
        ]}, 422));
    await expectLater(
        s.quickPredict({'age': 10}),
        throwsA(isA<PredictionFailure>().having((e) => e.message, 'message',
            'Some readings were not accepted: age: Input should be greater than or equal to 18')));
  });

  test('server not running -> "Is the API running?"', () async {
    final s = serviceWith((req) async => throw http.ClientException('Connection refused'));
    await expectLater(
        s.quickPredict({}),
        throwsA(isA<PredictionFailure>()
            .having((e) => e.message, 'message', contains('Is the API running?'))));
  });

  test('model missing on the server (503) is explained', () async {
    final s = serviceWith(
        (req) async => json({'detail': "Model 'layer1_general' is not trained yet."}, 503));
    await expectLater(
        s.quickPredict({}),
        throwsA(isA<PredictionFailure>()
            .having((e) => e.message, 'message', contains('not trained yet'))));
  });

  // ---------------------------------------- new fields (SV feedback, Dec 2026)
  test('quick: reads risk factors, the notes and the same-age rate', () async {
    final s = serviceWith((req) async => json({'results': [
          {'disease': 'diabetes', 'risk_percent': 37.8,
           'risk_factors': {'total': 7, 'present': [
             {'id': 'bmi', 'label': 'BMI 30.4', 'risk_if_healthy': 21.8},
             {'id': 'high_chol', 'label': 'High cholesterol', 'risk_if_healthy': 23.8},
             {'id': 'age', 'label': 'Age 52', 'risk_if_healthy': null},
             {'id': 'smoking', 'label': 'Smoking', 'risk_if_healthy': null},
           ]},
           'explanation': ['BMI 30.4 is in the obese range for Asian adults.', 'You are 52.'],
           'peer': {'sex': 'male', 'age_group': '50-54', 'percent': 14.2, 'people': 11509}},
        ], 'disclaimer': 'd'}));
    final r = (await s.quickPredict({})).single;

    expect(r.riskFactorTotal, 7);
    expect([for (final f in r.riskFactors) f.id], ['bmi', 'high_chol', 'age', 'smoking']);
    expect(r.riskFactors.first.label, 'BMI 30.4');
    expect(r.riskFactors.first.riskIfHealthy, 21.8);
    expect(r.riskFactors[2].riskIfHealthy, isNull); // age can't change
    expect(r.notes, hasLength(2));
    expect(r.peer!.sex, 'male');
    expect(r.peer!.ageGroup, '50-54');
    expect(r.peer!.percent, 14.2);
  });

  test('deep: reads risk factors and keeps the notes as a list', () async {
    final s = serviceWith((req) async => json({'disease': 'heart', 'risk_percent': 90.1,
          'explanation': ['ST depression of 2 mm during the stress test is abnormal.',
                          'You are 52.'],
          'disclaimer': 'd', 'result_id': null,
          'risk_factors': {'total': 8, 'present': [
            {'id': 'st_depression', 'label': 'ST depression 2 mm', 'risk_if_healthy': 78.5},
            {'id': 'age', 'label': 'Age 52', 'risk_if_healthy': null},
          ]}}));
    final r = await s.deepCheck(Disease.heart, {'max_heart_rate': 120});

    expect(r.riskFactorTotal, 8);
    expect([for (final f in r.riskFactors) f.label], ['ST depression 2 mm', 'Age 52']);
    expect(r.riskFactors.first.riskIfHealthy, 78.5);
    expect(r.notes.first, startsWith('ST depression'));
    expect(r.explanation, contains('• ST depression')); // still saved to History as before
    expect(r.peer, isNull); // only the quick check has a same-age rate
  });

  test('an answer without the new fields gives the defaults (nothing extra shown)', () async {
    final quick = serviceWith((req) async => json({'results': [
          {'disease': 'stroke', 'risk_percent': 4.2},
        ]}));
    final q = (await quick.quickPredict({})).single;
    expect(q.riskFactors, isEmpty);
    expect(q.riskFactorTotal, 0);
    expect(q.notes, isEmpty);
    expect(q.peer, isNull);

    final deep = serviceWith((req) async =>
        json({'risk_percent': 12.9, 'explanation': [], 'disclaimer': 'd'}));
    final d = await deep.deepCheck(Disease.stroke, {'bmi': 30});
    expect(d.riskFactors, isEmpty);
    expect(d.riskFactorTotal, 0);
  });

  // ----------------------- HbA1c estimate (second quick model, diabetes only)
  group('HbA1c estimate', () {
    /// The quick answer with the diabetes item given [extra] keys.
    ApiPredictionService quickWith(Map<String, Object?> extra) =>
        serviceWith((req) async => json({'results': [
              {'disease': 'diabetes', 'risk_percent': 37.8, ...extra},
              {'disease': 'heart_disease', 'risk_percent': 18.4},
            ]}));

    test('sent -> read into the diabetes result only', () async {
      final results = await quickWith({
        'hba1c_estimate': {'risk_percent': 51.2, 'higher_chance': true, 'note': 'Higher note.'},
      }).quickPredict({});
      final diabetes = results.firstWhere((r) => r.disease == Disease.diabetes);
      final heart = results.firstWhere((r) => r.disease == Disease.heart);
      expect(diabetes.hba1cEstimate!.percent, 51.2);
      expect(diabetes.hba1cEstimate!.higherChance, isTrue);
      expect(diabetes.hba1cEstimate!.note, 'Higher note.');
      expect(heart.hba1cEstimate, isNull);
    });

    test('a lower chance is read as false', () async {
      final results = await quickWith({
        'hba1c_estimate': {'risk_percent': 12.0, 'higher_chance': false, 'note': 'Lower note.'},
      }).quickPredict({});
      expect(results.first.hba1cEstimate!.higherChance, isFalse);
    });

    test('null (no model on the server) -> null', () async {
      final results = await quickWith({'hba1c_estimate': null}).quickPredict({});
      expect(results.first.hba1cEstimate, isNull);
    });

    test('missing key (an older backend) -> null', () async {
      final results = await quickWith({}).quickPredict({});
      expect(results.first.hba1cEstimate, isNull);
    });

    test('the demo diabetes result has the estimate, the others do not', () async {
      final results = await DemoPredictionService().quickPredict({});
      for (final r in results) {
        if (r.disease == Disease.diabetes) {
          expect(r.hba1cEstimate!.percent, 51.2);
          expect(r.hba1cEstimate!.higherChance, isTrue);
        } else {
          expect(r.hba1cEstimate, isNull);
        }
      }
    });
  });

  // ------------------------------- typical angina safety note (Section 4.6.5)
  group('typical angina', () {
    // Any heart answer will do: the flag comes from the request, not the answer
    ApiPredictionService heartApi() => serviceWith((req) async =>
        json({'risk_percent': 12.0, 'explanation': [], 'disclaimer': 'd'}));

    test('heart WITH the stress test (/predict/deep/heart) -> typicalAngina', () async {
      final r = await heartApi().deepCheck(Disease.heart,
          {'chest_pain_type': 'typical angina', 'max_heart_rate': 150});
      expect(r.withoutStressTest, isFalse);
      expect(r.typicalAngina, isTrue);
    });

    test('heart WITHOUT the stress test (/predict/deep/heart-reduced) -> typicalAngina', () async {
      final r = await heartApi().deepCheck(Disease.heart, {'chest_pain_type': 'typical angina'});
      expect(r.withoutStressTest, isTrue);
      expect(r.typicalAngina, isTrue);
    });

    test('the other chest pain types give false', () async {
      for (final type in ['atypical angina', 'non-anginal', 'asymptomatic']) {
        final r = await heartApi().deepCheck(Disease.heart, {'chest_pain_type': type});
        expect(r.typicalAngina, isFalse, reason: type);
      }
    });

    test('stroke and diabetes give false', () async {
      for (final disease in [Disease.stroke, Disease.diabetes]) {
        final r = await heartApi().deepCheck(disease, {'chest_pain_type': 'typical angina'});
        expect(r.typicalAngina, isFalse, reason: disease.name);
      }
    });

    test('the demo service sets it the same way', () async {
      final demo = DemoPredictionService();
      final yes = await demo.deepCheck(Disease.heart, {'chest_pain_type': 'typical angina'});
      final no = await demo.deepCheck(Disease.heart, {'chest_pain_type': 'asymptomatic'});
      expect(yes.typicalAngina, isTrue);
      expect(no.typicalAngina, isFalse);
    });
  });
}
