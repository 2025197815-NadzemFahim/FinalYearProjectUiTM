// =============================================================================
// Turns the user's answers into the EXACT request bodies the API accepts
// (backend/app/schemas.py). Every mapping here was approved at CHECKPOINT 6
// (docs/lifestyle_check_proposal.md). No API or model change is needed.
//
// This is the one place answers become model codes. If a mapping must change,
// change it here and the unit tests in test/api_payloads_test.dart.
// =============================================================================
import 'disease.dart';
import 'user_details.dart';

/// The 5 readings the Quick Prediction screen still asks every time.
class QuickCheckAnswers {
  const QuickCheckAnswers({
    required this.weightKg,
    required this.generalHealth,
    required this.poorMentalDays,
    required this.poorPhysicalDays,
    required this.skippedDoctorCost,
  });

  final double weightKg;
  final int generalHealth;      // 1 excellent ... 5 poor
  final int poorMentalDays;     // 0-30
  final int poorPhysicalDays;   // 0-30
  final bool skippedDoctorCost; // past 12 months
}

/// "In general, would you say your health is..." -> BRFSS GenHlth code 1-5.
const generalHealthOptions = ['Excellent', 'Very good', 'Good', 'Fair', 'Poor'];

class ApiPayloads {
  // ------------------------------------------------------------ small mappings
  /// Body mass index: the weight (kg) divided by the height (m) squared.
  static double bmi(double weightKg, double heightCm) {
    final heightM = heightCm / 100;
    return weightKg / (heightM * heightM);
  }

  /// Table E (education): BRFSS code 1-6. SPM -> 4 (completes secondary school, E1).
  static int educationCode(Education e) => switch (e) {
        Education.none => 1,
        Education.primary => 2,
        Education.someSecondary => 3,
        Education.spm => 4,
        Education.postSecondary => 5,
        Education.degree => 6,
      };

  /// The stroke model's spelling of the work type.
  static String workTypeValue(WorkType w) => switch (w) {
        WorkType.private => 'Private',
        WorkType.selfEmployed => 'Self-employed',
        WorkType.government => 'Govt_job',
        WorkType.neverWorked => 'Never_worked',
      };

  /// The stroke model's spelling of the residence type.
  static String residenceValue(Residence r) => r == Residence.urban ? 'Urban' : 'Rural';

  /// Stroke model smoking_status (the four clear rows; never "Unknown").
  static String strokeSmoking(LifestyleAnswers l) {
    if (l.smokesNow!) {
      return 'smokes';
    } else if (l.smoked100!) {
      return 'formerly smoked';
    } else {
      return 'never smoked';
    }
  }

  /// Diabetes model smoking_history (never "not current", "ever" or "No Info").
  static String diabetesSmoking(LifestyleAnswers l) {
    if (l.smokesNow!) {
      return 'current';
    } else if (l.smoked100!) {
      return 'former';
    } else {
      return 'never';
    }
  }

  // -------------------------------------------------------------------- income
  /// Share of BRFSS households at or below each income band 1..8 (from the training
  /// data; docs/input_readings.md section 8).
  static const brfssCumulativeShare = [0.039, 0.085, 0.148, 0.228, 0.330, 0.473, 0.644, 1.0];

  /// Malaysian households (DOSM Household Income Survey Report 2024, Table 3, monthly
  /// GROSS household income): (RM, share of households at or below it), lowest first.
  /// Each point is the income where the next decile starts:
  ///
  ///   RM  2,890  P10
  ///   RM  3,810  P20
  ///   RM  4,840  P30
  ///   RM  5,860  P40   D1-D4 / D5-D8 boundary (the old B40 / M40)
  ///   RM  7,020  P50   national median (RM 7,017)
  ///   RM  8,600  P60
  ///   RM 10,280  P70
  ///   RM 12,680  P80   D5-D8 / D9-D10 boundary (the old M40 / T20)
  ///   RM 16,520  P90
  ///
  /// Below P10 the line runs straight from RM 0 (approximate). Above P90 the share is
  /// 100%, which is band 8 anyway. When DOSM publishes a newer survey, replace the
  /// nine numbers here; nothing else changes.
  static const dosmIncomePercentiles = <(double, double)>[
    (2890, 0.10),
    (3810, 0.20),
    (4840, 0.30),
    (5860, 0.40),
    (7020, 0.50),
    (8600, 0.60),
    (10280, 0.70),
    (12680, 0.80),
    (16520, 0.90),
  ];

  /// Percentile matching: find the user's position among Malaysian households, then
  /// the BRFSS band that holds the same position.
  ///   RM 6,500 -> 46% of Malaysian households earn this or less -> band 6 (33.0-47.3%)
  static int incomeBand(double monthlyRm) {
    final share = _malaysianShareAtOrBelow(monthlyRm);

    // The first BRFSS band whose share reaches the user's position
    for (var band = 0; band < brfssCumulativeShare.length; band++) {
      if (share <= brfssCumulativeShare[band]) {
        return band + 1; // the list starts at 0, the bands at 1
      }
    }
    return 8;
  }

  /// The share (0-1) of Malaysian households that earn [rm] a month or less.
  static double _malaysianShareAtOrBelow(double rm) {
    // The DOSM point before the current one (starts at RM 0, 0%)
    var prevRm = 0.0;
    var prevShare = 0.0;

    for (final (limitRm, share) in dosmIncomePercentiles) {
      if (rm <= limitRm) {
        // straight line between the two DOSM points around the user's income:
        // t = how far along the line the income is (0 = prevRm, 1 = limitRm)
        final t = limitRm == prevRm ? 1.0 : (rm - prevRm) / (limitRm - prevRm);
        return prevShare + t * (share - prevShare);
      }
      prevRm = limitRm;
      prevShare = share;
    }
    return 1.0; // above the last point (P90)
  }

  // ------------------------------------------------------------ request bodies
  /// POST /predict/quick: all 20 fields of QuickPredictionInput.
  static Map<String, Object> quick(UserDetails d, QuickCheckAnswers c, DateTime now) {
    final p = d.profile;
    final h = d.history;
    final l = d.lifestyle;
    return {
      'age': p.ageOn(now)!,
      'sex': p.sex!,
      'weight_kg': c.weightKg,
      'height_cm': p.heightCm!,
      'high_blood_pressure': h.highBloodPressure!,
      'high_cholesterol': h.highCholesterol!,
      'cholesterol_checked_last_5_years': h.cholesterolChecked5y!,
      'smoked_100_cigarettes': l.smoked100!,
      // any activity in the past 30 days = yes (Active and Semi-active both count)
      'physically_active_last_30_days': l.activity != ActivityAnswer.none,
      'eats_fruit_daily': l.fruit!.daily,
      'eats_vegetables_daily': l.vegetables!.daily,
      'alcohol_drinks_per_week': l.weeklyDrinks, // the API applies the 14/7 heavy rule
      'has_health_coverage': p.healthCoverage!,
      'skipped_doctor_due_to_cost': c.skippedDoctorCost,
      'general_health': c.generalHealth,
      'poor_mental_health_days': c.poorMentalDays,
      'poor_physical_health_days': c.poorPhysicalDays,
      'difficulty_walking': h.difficultyWalking!,
      'education_level': educationCode(p.education!),
      'income_level': incomeBand(p.incomeMonthlyRm!),
    };
  }

  /// POST /predict/deep/{disease}. [form] holds the Deep-Check screen's answers,
  /// keyed as in deep_check_form.dart; the rest comes from the saved details.
  /// Heart without the 3 stress-test keys = the reduced heart model (H1).
  static Map<String, Object> deep(Disease disease, UserDetails d, Map<String, Object> form,
      DateTime now) {
    final p = d.profile;
    final h = d.history;
    final l = d.lifestyle;

    // Every model gets the age and sex
    final base = <String, Object>{'age': p.ageOn(now)!, 'sex': p.sex!};

    // BMI from the weight typed in the form and the saved height. A small local
    // function, so it only runs for stroke and diabetes (the heart form has no weight).
    double bmiFromForm() {
      final weightKg = (form['weight_kg'] as num).toDouble();
      return bmi(weightKg, p.heightCm!);
    }

    return switch (disease) {
      Disease.heart => {
          ...base,
          // every form answer as it is, except the raw sugar number
          for (final e in form.entries)
            if (e.key != 'fasting_blood_sugar_mg_dl') e.key: e.value,
          // the model was trained on "fasting blood sugar > 120 mg/dL", a yes/no
          'fasting_blood_sugar_over_120': (form['fasting_blood_sugar_mg_dl'] as num) > 120,
        },
      Disease.stroke => {
          ...base,
          'hypertension': h.highBloodPressure!,
          'heart_disease': h.heartDisease!,
          'ever_married': p.everMarried!,
          'work_type': workTypeValue(p.workType!),
          'residence_type': residenceValue(p.residence!),
          'avg_glucose_level': form['avg_glucose_level']!,
          'bmi': double.parse(bmiFromForm().toStringAsFixed(1)),
          'smoking_status': strokeSmoking(l),
        },
      Disease.diabetes => {
          ...base,
          'hypertension': h.highBloodPressure!,
          'heart_disease': h.heartDisease!,
          'smoking_history': diabetesSmoking(l),
          'bmi': double.parse(bmiFromForm().toStringAsFixed(1)),
          'hba1c_level': form['hba1c_level']!,
          'blood_glucose_level': form['blood_glucose_level']!,
        },
    };
  }
}
