// The main button used on almost every mockup:
// LOG IN, Create Account, Reset Password, Check, Deep Check.
// Style B: a pill with the teal-to-indigo gradient and a soft glow under it.
// It rises when pointed at, sinks in when pressed and gives a light vibration
// on a phone (Pressable).
import 'package:flutter/material.dart';

import '../theme/app_theme.dart';
import 'pressable.dart';

class PrimaryButton extends StatelessWidget {
  const PrimaryButton({
    super.key,
    required this.label,
    required this.onPressed,
    this.loading = false,
    this.width = 166,    // most mockup buttons are about this wide
    this.height = 52,
    this.uppercase = false,
    this.fontSize = 16,
  });

  final String label;
  final VoidCallback? onPressed; // the function that runs on tap (null = disabled)
  final bool loading;            // shows a spinner instead of the label
  final double width;
  final double height;           // never less than 48 on screen (easy to tap)
  final bool uppercase;          // "LOG IN" is all caps in the mockup
  final double fontSize;         // label text size

  @override
  Widget build(BuildContext context) {
    final enabled = onPressed != null && !loading;
    final tapHeight = height < 48 ? 48.0 : height; // the smallest comfortable tap target

    // SizedBox fixes the button's size. Change width/height to resize it.
    return SizedBox(
      width: width,
      height: tapHeight,
      child: AnimatedOpacity(
        opacity: enabled ? 1 : 0.6, // faded while loading or disabled
        duration: AppTheme.motion(context, AppTheme.fast),
        // Pressable gives the float / rise / press feel and the light vibration
        // (widgets/pressable.dart). The gradient pill is its decoration.
        child: Pressable(
          // While loading, pass null so the button is disabled (no double taps).
          onTap: enabled ? onPressed : null,
          decoration: const BoxDecoration(gradient: AppTheme.primaryGradient),
          borderRadius: AppTheme.radiusButton,
          shadows: enabled ? AppTheme.buttonShadows : PressShadows.none, // no glow when disabled
          pressScale: AppTheme.pressScaleSmall,
          haptic: TapHaptic.light,
          splashColor: AppTheme.pressTintOnColour, // a white ripple on the gradient
          child: Padding(
            padding: const EdgeInsets.symmetric(horizontal: 16),
            child: Center(
              child: loading
                  ? const SizedBox(
                      width: 22,
                      height: 22,
                      child: CircularProgressIndicator(strokeWidth: 2.5, color: AppColors.onPrimary),
                    )
                  // FittedBox shrinks the label if the button is too narrow for it,
                  // so it never wraps onto a second line.
                  : FittedBox(
                      fit: BoxFit.scaleDown,
                      child: Text(
                        uppercase ? label.toUpperCase() : label,
                        maxLines: 1,
                        style: AppFonts.body(
                            size: fontSize, weight: FontWeight.w700, color: AppColors.onPrimary),
                      ),
                    ),
            ),
          ),
        ),
      ),
    );
  }
}
