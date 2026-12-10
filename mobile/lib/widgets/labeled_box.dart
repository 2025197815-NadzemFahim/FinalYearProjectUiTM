// The "label above a rounded white box" pattern from the Quick Prediction and
// Deep-Check input mockups, e.g.
//            Age                   Sex
//      [    58     ]          [   Male   ]
//
// Three widgets live here because they share the same look:
//   LabeledNumberBox  - a box you type a number into
//   LabeledChoiceBox  - a box with a small drop-down (Sex)
//   TwoColumnGrid     - lays any boxes out two per row
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../theme/app_theme.dart';
import 'help_button.dart';
import 'pressable.dart';

/// The label above a box, with an optional (?) help button after it.
///
/// It always has the SAME height, even when a long label is shrunk to fit, so
/// two boxes side by side ("Height" and "Household income / month") line up.
class _BoxLabel extends StatelessWidget {
  const _BoxLabel({required this.text, this.onHelp});
  final String text;
  final VoidCallback? onHelp;

  static const double height = 26;

  @override
  Widget build(BuildContext context) {
    return SizedBox(
      height: height,
      child: Row(
        mainAxisAlignment: MainAxisAlignment.center,
        children: [
          // Flexible + FittedBox: shrink a long label to stay on one line.
          Flexible(
            child: FittedBox(
              fit: BoxFit.scaleDown,
              child: Text(text, maxLines: 1, style: AppFonts.body(size: 15)),
            ),
          ),
          if (onHelp != null) HelpButton(onTap: onHelp!),
        ],
      ),
    );
  }
}

/// The white rounded "pill" behind every box. Change the look of ALL boxes here.
class _Pill extends StatelessWidget {
  const _Pill({required this.child});
  final Widget child;

  @override
  Widget build(BuildContext context) {
    // FocusLift: while you type in the box it rises a little and glows teal
    // (it never shrinks, so the number you type stays still).
    return FocusLift(
      // AnimatedContainer = a box you can size, colour, round and shadow,
      // that changes smoothly (here: the shadow becomes the glow).
      builder: (context, focused) => AnimatedContainer(
        duration: AppTheme.motion(context, AppTheme.hoverTime),
        curve: AppTheme.hoverCurve,
        height: 56,                                   // box height (easy to tap)
        alignment: Alignment.center,                  // centre the content inside
        padding: const EdgeInsets.symmetric(horizontal: 12), // space inside the box
        decoration: BoxDecoration(
          color: AppColors.field,                     // box colour
          borderRadius: BorderRadius.circular(AppTheme.radiusField), // corner roundness
          // the soft shadow, or the teal glow while typing
          boxShadow: focused ? AppTheme.fieldFocusGlow : AppTheme.softShadow,
        ),
        // A teal edge while typing (drawn on top, so the text doesn't move)
        foregroundDecoration: BoxDecoration(
          borderRadius: BorderRadius.circular(AppTheme.radiusField),
          border: Border.all(color: focused ? AppColors.primary : Colors.transparent, width: 1.5),
        ),
        child: child,
      ),
    );
  }
}

/// Label + box you type a number into.
class LabeledNumberBox extends StatelessWidget {
  const LabeledNumberBox({
    super.key,
    required this.label,
    required this.controller,
    this.suffix,
    this.decimal = false,
    this.readOnly = false,
    this.onChanged,
    this.min,
    this.max,
    this.onHelp,
  });

  final String label;
  final TextEditingController controller;
  final String? suffix;      // "KG", "CM" - shown after the number
  final bool decimal;        // allow 41.5 (true) or whole numbers only (false)
  final bool readOnly;       // BMI is calculated, not typed
  final ValueChanged<String>? onChanged;
  final num? min, max;       // valid range (the same one the API enforces)
  final VoidCallback? onHelp; // set -> a (?) after the label opens a guide

  /// Empty, not a number, or outside min-max -> an error message under the box.
  String? _validate(String? v) {
    if (v == null || v.trim().isEmpty) {
      return 'Required';
    }

    final n = num.tryParse(v); // null when the text is not a number
    if (n == null) {
      return 'Not a number';
    }

    final tooLow = min != null && n < min!;
    final tooHigh = max != null && n > max!;
    if (tooLow || tooHigh) {
      return '$min-$max';
    }
    return null; // null = no error
  }

  @override
  Widget build(BuildContext context) {
    // Which characters may be typed: digits, a leading minus if the range goes
    // below 0, and one dot with more digits if decimals are allowed.
    // r'...' = raw string: \d stays \d.
    final allowsNegative = min != null && min! < 0;
    final minusPart = allowsNegative ? '-?' : '';
    const digitsPart = r'\d*';
    final decimalPart = decimal ? r'\.?\d*' : '';
    final allowedText = RegExp('^$minusPart$digitsPart$decimalPart');

    // Column stacks its children top to bottom: label, gap, box.
    return Column(
      children: [
        _BoxLabel(text: label, onHelp: onHelp),
        const SizedBox(height: 6), // vertical gap between label and box
        _Pill(
          child: TextFormField(
            controller: controller,
            readOnly: readOnly,
            onChanged: onChanged,
            textAlign: TextAlign.center,
            style: AppFonts.body(size: 16, weight: FontWeight.w600),
            keyboardType: TextInputType.numberWithOptions(decimal: decimal, signed: allowsNegative),
            // Only the characters in allowedText can be typed
            inputFormatters: [FilteringTextInputFormatter.allow(allowedText)],
            // Empty or out of range -> error message when the form is submitted.
            validator: _validate,
            decoration: InputDecoration(
              border: InputBorder.none,           // the pill already draws the box
              isDense: true,
              suffixText: suffix,
              suffixStyle: AppFonts.body(size: 15),
              errorStyle: const TextStyle(height: 0.8, fontSize: 12, color: AppColors.error),
            ),
          ),
        ),
      ],
    );
  }
}

/// Label + box with a drop-down (used for Sex).
class LabeledChoiceBox extends StatelessWidget {
  const LabeledChoiceBox({
    super.key,
    required this.label,
    required this.value,
    required this.options,
    required this.onChanged,
  });

  final String label;
  final String value;
  final List<String> options;
  final ValueChanged<String> onChanged;

  @override
  Widget build(BuildContext context) {
    return Column(
      children: [
        _BoxLabel(text: label),
        const SizedBox(height: 6),
        _Pill(
          child: DropdownButtonHideUnderline(
            child: DropdownButton<String>(
              value: value,
              isExpanded: true,
              alignment: Alignment.center,
              icon: const SizedBox.shrink(), // mockup shows no arrow in this box
              style: AppFonts.body(size: 15),
              // .map turns each option text into a menu item.
              items: options
                  .map((o) => DropdownMenuItem(value: o, alignment: Alignment.center, child: Text(o)))
                  .toList(),
              onChanged: (v) {
                if (v != null) {
                  HapticFeedback.selectionClick(); // a light "click" on a phone
                  onChanged(v);
                }
              },
            ),
          ),
        ),
      ],
    );
  }
}

/// Places widgets two per row, like the mockup's left and right columns.
/// An odd one out (e.g. BMI) sits alone on the left of the last row.
class TwoColumnGrid extends StatelessWidget {
  const TwoColumnGrid({super.key, required this.children, this.gap = 28, this.rowGap = 18});

  final List<Widget> children;
  final double gap;     // space between the two columns
  final double rowGap;  // space between rows

  @override
  Widget build(BuildContext context) {
    final rows = <Widget>[];
    // Two children at a time: children[i] on the left, children[i + 1] on the right
    for (var i = 0; i < children.length; i += 2) {
      final right = i + 1 < children.length ? children[i + 1] : const SizedBox.shrink();
      rows.add(Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          // Expanded = "take an equal share of the row's width".
          Expanded(child: children[i]),
          SizedBox(width: gap),
          Expanded(child: right),
        ],
      ));
      // A gap below every row except the last
      if (i + 2 < children.length) {
        rows.add(SizedBox(height: rowGap));
      }
    }
    return Column(children: rows);
  }
}
