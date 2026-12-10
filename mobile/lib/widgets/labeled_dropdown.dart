// The drop-downs from the mockups: "Smoking Status", "General Health Self
// Rating", "Chest Pain Type". Bold label above, a white rounded box with a thin
// border, small arrow on the right.
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../theme/app_theme.dart';
import 'help_button.dart';
import 'pressable.dart';

class LabeledDropdown extends StatelessWidget {
  const LabeledDropdown({
    super.key,
    required this.label,
    required this.value,
    required this.options,
    required this.onChanged,
    this.onHelp,
  });

  final String label;
  final String value;
  final List<String> options;
  final ValueChanged<String> onChanged;
  final VoidCallback? onHelp; // set -> a (?) after the label opens a guide

  @override
  Widget build(BuildContext context) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start, // left-align label and box
      children: [
        // Fixed height, so the box sits at the same place with or without the (?).
        SizedBox(
          height: 26,
          child: Row(
            children: [
              Flexible(child: Text(label, style: AppFonts.heading(size: 15))),
              if (onHelp != null) HelpButton(onTap: onHelp!),
            ],
          ),
        ),
        const SizedBox(height: 4),
        // FocusLift: reached with the Tab key, the box rises a little and glows
        // teal. It never shrinks (it is an input box, not a button).
        FocusLift(
          builder: (context, focused) => AnimatedContainer(
            duration: AppTheme.motion(context, AppTheme.hoverTime),
            curve: AppTheme.hoverCurve,
            height: 52, // at least 48: easy to tap
            padding: const EdgeInsets.symmetric(horizontal: 16),
            decoration: BoxDecoration(
              color: AppColors.field,
              // thin border, teal while focused
              border: Border.all(color: focused ? AppColors.primary : AppColors.divider, width: 1.2),
              borderRadius: BorderRadius.circular(AppTheme.radiusField),          // rounded corners
              boxShadow: focused ? AppTheme.fieldFocusGlow : AppTheme.softShadow, // shadow or glow
            ),
            child: DropdownButtonHideUnderline(
              child: DropdownButton<String>(
                value: value,
                isExpanded: true,
                icon: const Icon(Icons.keyboard_arrow_down_rounded, color: AppColors.primary),
                style: AppFonts.body(size: 15),
                borderRadius: BorderRadius.circular(AppTheme.radiusField), // the opened list
                dropdownColor: AppColors.field,
                items: options.map((o) => DropdownMenuItem(value: o, child: Text(o))).toList(),
                onChanged: (v) {
                  // null = nothing picked (the menu was closed): ignore it
                  if (v != null) {
                    HapticFeedback.selectionClick(); // a light "click" on a phone
                    onChanged(v);
                  }
                },
              ),
            ),
          ),
        ),
      ],
    );
  }
}
