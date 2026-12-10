// The small teal (?) next to a field label, e.g.  "Resting BP (?)".
// Tapping it opens the guide that explains how to get that reading.
// Pressable: it rises a little when pointed at and sinks in when pressed.
import 'package:flutter/material.dart';

import '../theme/app_theme.dart';
import 'pressable.dart';

class HelpButton extends StatelessWidget {
  const HelpButton({super.key, required this.onTap, this.tooltip = 'How to get this reading'});

  final VoidCallback onTap;
  final String tooltip; // shown on long-press, and read out by screen readers

  @override
  Widget build(BuildContext context) {
    return Tooltip(
      message: tooltip,
      // A round area (Pressable keeps it at least 48 x 48, easy to hit with a
      // finger) with the small icon in the middle. No shadow: it is tiny.
      child: Pressable(
        onTap: onTap,
        borderRadius: AppTheme.radiusButton, // round
        shadows: PressShadows.none,
        pressScale: AppTheme.pressScaleSmall,
        child: const Center(
          widthFactor: 1,
          heightFactor: 1,
          child: Icon(Icons.help_outline, size: 18, color: AppColors.primary),
        ),
      ),
    );
  }
}
