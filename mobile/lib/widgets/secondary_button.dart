// The second kind of button: white with a teal edge, e.g. "No, continue
// without it" and "Try again". It has the same float / rise / press feel as
// the main button (Pressable), but no vibration and no glow, so the main
// button stays the most noticeable one.
import 'package:flutter/material.dart';

import '../theme/app_theme.dart';
import 'pressable.dart';

class SecondaryButton extends StatelessWidget {
  const SecondaryButton({super.key, required this.label, required this.onPressed});

  final String label;
  final VoidCallback? onPressed; // null = disabled

  @override
  Widget build(BuildContext context) {
    return Pressable(
      onTap: onPressed,
      decoration: BoxDecoration(
        color: AppColors.card,
        border: Border.all(color: AppColors.primary, width: 1.5),
      ),
      borderRadius: AppTheme.radiusButton, // pill
      shadows: AppTheme.tileShadows,
      pressScale: AppTheme.pressScaleSmall,
      child: Padding(
        padding: const EdgeInsets.symmetric(horizontal: 24, vertical: 12),
        child: Text(
          label,
          textAlign: TextAlign.center,
          style: AppFonts.body(size: 15, weight: FontWeight.w600, color: AppColors.primary),
        ),
      ),
    );
  }
}
