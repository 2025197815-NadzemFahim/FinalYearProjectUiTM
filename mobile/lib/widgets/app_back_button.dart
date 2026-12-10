// The "<-" arrow at the top-left of Forgot Password, the Quick Prediction
// screens and the Deep-Check Input screen. Style B: the arrow sits in a small
// frosted circle (48 x 48, easy to tap) that floats, rises when pointed at
// and sinks in when pressed (Pressable).
import 'package:flutter/material.dart';

import '../theme/app_theme.dart';
import 'pressable.dart';

class AppBackButton extends StatelessWidget {
  const AppBackButton({super.key});

  @override
  Widget build(BuildContext context) {
    return Tooltip(
      message: 'Back',
      child: Pressable(
        // Navigator.pop closes the current screen and shows the one underneath.
        onTap: () => Navigator.of(context).pop(),
        decoration: const BoxDecoration(color: AppColors.card),
        borderRadius: AppTheme.radiusButton, // round
        shadows: AppTheme.tileShadows,
        pressScale: AppTheme.pressScaleSmall,
        child: const SizedBox(
          width: 48,
          height: 48,
          child: Icon(Icons.arrow_back_rounded, size: 26, color: AppColors.text),
        ),
      ),
    );
  }
}
