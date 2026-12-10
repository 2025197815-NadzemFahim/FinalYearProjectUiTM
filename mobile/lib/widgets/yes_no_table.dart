// The YES/NO radio table from the Quick Prediction and Deep-Check mockups:
//                                      NO   YES
//   High Blood Pressure?               ( )  (o)
//   High Cholesterol?                  ( )  (o)
import 'package:flutter/material.dart';

import '../theme/app_theme.dart';
import 'help_button.dart';
import 'pressable.dart';

class YesNoTable extends StatelessWidget {
  const YesNoTable({
    super.key,
    required this.answers,
    required this.onChanged,
    this.help = const {},
  });

  /// Question -> current answer (true = YES). The parent screen owns this map.
  final Map<String, bool> answers;

  /// Called with (question, newAnswer) when a radio is tapped.
  final void Function(String question, bool value) onChanged;

  /// Question -> what its (?) button does. Questions not in here get no (?).
  final Map<String, VoidCallback> help;

  static const double _answerColumnWidth = 56; // width of the NO and YES columns (>= 48: easy to tap)

  @override
  Widget build(BuildContext context) {
    final header = AppFonts.body(size: 14, weight: FontWeight.w700, color: AppColors.hint);
    return Column(
      children: [
        // Header row: empty space on the left, then "NO" and "YES".
        Row(
          children: [
            const Spacer(), // Spacer pushes the next widgets to the right
            SizedBox(width: _answerColumnWidth, child: Center(child: Text('NO', style: header))),
            SizedBox(width: _answerColumnWidth, child: Center(child: Text('YES', style: header))),
          ],
        ),
        // One row per question. "for ... in" inside a list repeats the widget.
        for (final question in answers.keys)
          // RadioGroup gives both radios in the row a shared value: picking one
          // un-picks the other.
          RadioGroup<bool>(
            groupValue: answers[question],
            onChanged: (v) {
              if (v != null) {
                onChanged(question, v);
              }
            },
            child: Row(
              children: [
                Expanded(
                  child: Row(
                    children: [
                      Flexible(child: Text(question, style: AppFonts.body(size: 15, weight: FontWeight.w600))),
                      if (help[question] != null) HelpButton(onTap: help[question]!),
                    ],
                  ),
                ),
                _AnswerCell(question: question, value: false, answers: answers, onChanged: onChanged),
                _AnswerCell(question: question, value: true, answers: answers, onChanged: onChanged),
              ],
            ),
          ),
      ],
    );
  }
}

/// One NO or YES cell. Pressable makes the whole 56-wide cell the tap area:
/// it rises a little when pointed at, sinks in when pressed and gives a light
/// "click" on a phone. The Radio inside only DRAWS the circle (IgnorePointer),
/// so there is exactly one thing that reacts to the tap.
class _AnswerCell extends StatelessWidget {
  const _AnswerCell({
    required this.question,
    required this.value,
    required this.answers,
    required this.onChanged,
  });

  final String question;
  final bool value; // false = the NO column, true = the YES column
  final Map<String, bool> answers;
  final void Function(String question, bool value) onChanged;

  @override
  Widget build(BuildContext context) {
    return SizedBox(
      width: YesNoTable._answerColumnWidth,
      // Semantics: a screen reader says e.g. "Yes, selected, button".
      child: Semantics(
        label: value ? 'Yes' : 'No',
        child: Pressable(
          onTap: () => onChanged(question, value),
          selected: answers[question] == value,
          borderRadius: AppTheme.radiusButton, // round
          shadows: PressShadows.none,
          pressScale: AppTheme.pressScaleSmall,
          haptic: TapHaptic.selection,
          child: IgnorePointer(child: Radio<bool>(value: value)),
        ),
      ),
    );
  }
}
