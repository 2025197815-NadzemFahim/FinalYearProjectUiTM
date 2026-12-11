// The risk colours (models/disease.dart: RiskCheck + RiskLevel) and the
// "compared with the average" sentences (services/prediction_service.dart).
// Plain unit tests, no screens:
//   flutter test test/risk_labels_test.dart
import 'package:chronic_disease_app/models/disease.dart';
import 'package:chronic_disease_app/services/prediction_service.dart';
import 'package:flutter_test/flutter_test.dart';

/// A result from the given check (quick or deep, with or without a stress test).
RiskResult resultOf(RiskCheck check, double percent) {
  final disease = switch (check) {
    RiskCheck.quickHeart || RiskCheck.deepHeart || RiskCheck.deepHeartNoStressTest =>
      Disease.heart,
    RiskCheck.quickStroke || RiskCheck.deepStroke => Disease.stroke,
    RiskCheck.quickDiabetes || RiskCheck.deepDiabetes => Disease.diabetes,
  };
  return RiskResult(
    disease: disease,
    percent: percent,
    quick: check.name.startsWith('quick'),
    withoutStressTest: check == RiskCheck.deepHeartNoStressTest,
  );
}

void main() {
  group('colour cut-offs, one pair per check', () {
    // (check, low below, high from): the numbers in the task table
    const table = [
      (RiskCheck.quickHeart, 9.4, 20.3),
      (RiskCheck.quickStroke, 4.1, 11.4),
      (RiskCheck.quickDiabetes, 15.8, 27.7),
      (RiskCheck.deepHeart, 41.7, 55.3),
      (RiskCheck.deepHeartNoStressTest, 36.8, 55.3),
      (RiskCheck.deepStroke, 4.9, 12.2),
      (RiskCheck.deepDiabetes, 8.8, 42.6),
    ];

    for (final (check, low, high) in table) {
      test('${check.name}: low below $low, high from $high', () {
        // the result really comes from this check
        expect(resultOf(check, 1).check, check);
        expect((check.lowBelow, check.highFrom), (low, high));

        // four points: just below Low, exactly Low, just below High, exactly High
        expect(resultOf(check, low - 0.1).level, RiskLevel.low);
        expect(resultOf(check, low).level, RiskLevel.moderate);
        expect(resultOf(check, high - 0.1).level, RiskLevel.moderate);
        expect(resultOf(check, high).level, RiskLevel.high);
      });
    }

    test('History entries are deep checks (quick defaults to false)', () {
      const r = RiskResult(disease: Disease.stroke, percent: 12.2);
      expect(r.check, RiskCheck.deepStroke);
      expect(r.level, RiskLevel.high);
    });
  });

  group('compared with the average', () {
    test('below: deep heart 45% (moderate)', () {
      final r = resultOf(RiskCheck.deepHeart, 45);
      expect(r.level, RiskLevel.moderate);
      expect(PredictionService.comparedWithAverage(r),
          'Among the hospital patients the model learned from (people sent for heart tests), '
          'about 55 in 100 had heart disease. Your result is below that.');
    });

    test('heart without a stress test uses the same hospital wording', () {
      final r = resultOf(RiskCheck.deepHeartNoStressTest, 60);
      expect(PredictionService.comparedWithAverage(r),
          contains('Among the hospital patients the model learned from'));
      expect(PredictionService.comparedWithAverage(r), endsWith('Your result is above that.'));
    });

    test('above: quick heart 15% (under 2 times 9.42)', () {
      final r = resultOf(RiskCheck.quickHeart, 15);
      expect(PredictionService.comparedWithAverage(r),
          'In the survey data the model learned from, about 9 in 100 people had heart disease '
          'or a heart attack. Your result is above that.');
    });

    test('about N times: quick stroke 12% (high, about 3 times 4.06)', () {
      final r = resultOf(RiskCheck.quickStroke, 12);
      expect(r.level, RiskLevel.high);
      expect(PredictionService.comparedWithAverage(r),
          'In the survey data the model learned from, about 4 in 100 people had a stroke. '
          'Your result is about 3 times that.');
    });

    test('about 2 times from the ratio 2 up (deep stroke, average 4.9)', () {
      expect(PredictionService.comparedWithAverage(resultOf(RiskCheck.deepStroke, 9.7)),
          endsWith('Your result is above that.'));
      expect(PredictionService.comparedWithAverage(resultOf(RiskCheck.deepStroke, 9.9)),
          endsWith('Your result is about 2 times that.'));
    });

    test('deep diabetes 5% is low and below the average', () {
      final r = resultOf(RiskCheck.deepDiabetes, 5);
      expect(r.level, RiskLevel.low);
      expect(PredictionService.comparedWithAverage(r),
          'In the data the model learned from, about 9 in 100 people had diabetes. '
          'Your result is below that.');
    });

    test('quick diabetes card says "prediabetes or diabetes"', () {
      final text = PredictionService.quickSummary(resultOf(RiskCheck.quickDiabetes, 40));
      expect(text, contains('high risk of diabetes mellitus'));
      expect(text, contains('40% = your chance of prediabetes or diabetes'));
      expect(text, contains('about 16 in 100 people had prediabetes or diabetes'));
      expect(text, contains('Your result is about 3 times that.'));
    });

    test('deep paragraph names the readings of THAT disease, before the disclaimer', () {
      final diabetes = PredictionService.deepExplanation(resultOf(RiskCheck.deepDiabetes, 5));
      expect(diabetes, contains('HbA1c, blood glucose, BMI and age'));
      expect(diabetes.indexOf('below that'), lessThan(diabetes.indexOf('not a diagnosis')));

      final heart = PredictionService.deepExplanation(resultOf(RiskCheck.deepHeartNoStressTest, 50));
      expect(heart, contains('chest pain, blood pressure and cholesterol.'));
      expect(heart, isNot(contains('stress-test results')));
    });

    test('saved results (explainWithNotes) get the sentences before the notes', () {
      final text = PredictionService.explainWithNotes(
          resultOf(RiskCheck.deepHeart, 45), ['Resting blood pressure is high.']);
      expect(text.indexOf('Your result is below that.'), lessThan(text.indexOf('• Resting')));
    });
  });
}
