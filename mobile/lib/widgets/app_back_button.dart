// The "<-" arrow at the top-left of Forgot Password, the Quick Prediction
// screens and the Deep-Check Input screen. Style B: the arrow sits in a small
// frosted circle (48 x 48, easy to tap).
import 'package:flutter/material.dart';

import '../theme/app_theme.dart';

class AppBackButton extends StatelessWidget {
  const AppBackButton({super.key});

  @override
  Widget build(BuildContext context) {
    return IconButton(
      tooltip: 'Back',
      style: IconButton.styleFrom(
        backgroundColor: AppColors.card,
        minimumSize: const Size(48, 48),
      ),
      icon: const Icon(Icons.arrow_back_rounded, size: 26, color: AppColors.text),
      // Navigator.pop closes the current screen and shows the one underneath.
      onPressed: () => Navigator.of(context).pop(),
    );
  }
}
