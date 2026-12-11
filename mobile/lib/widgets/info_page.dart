// The shared layout of the Profile pages that only SHOW information
// (My Activity, Settings, Privacy & Security). Same look as DetailsPage
// (the form pages), without the Save button:
//
//   <-
//   My Activity                       <- bold title
//   Your checks and your details.     <- grey subtitle
//   +-------------------------------+
//   | Your deep checks              |  <- InfoCard (frosted white, rounded)
//   | (icon) Heart Disease    72.4% |  <- InfoRow
//   |        2 checks, latest Today |
//   +-------------------------------+
//
// Four widgets live here: InfoPage, InfoCard, InfoRow and Bullet.
import 'package:flutter/material.dart';

import '../theme/app_theme.dart';
import 'app_back_button.dart';
import 'phone_width.dart';
import 'pressable.dart';

/// Back arrow, title, subtitle, then the [children] (usually InfoCards).
class InfoPage extends StatelessWidget {
  const InfoPage({
    super.key,
    required this.title,
    required this.subtitle,
    required this.children,
  });

  final String title;
  final String subtitle;
  final List<Widget> children;

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      body: SafeArea(
        child: PhoneWidth(
          child: ListView(
            padding: const EdgeInsets.fromLTRB(24, 8, 24, 32),
            children: [
              const Align(alignment: Alignment.centerLeft, child: AppBackButton()),
              Text(title, style: AppFonts.heading(size: 30)),
              const SizedBox(height: 4),
              Text(subtitle, style: AppFonts.body(size: 14, color: AppColors.hint)),
              const SizedBox(height: 24),
              ...children,
            ],
          ),
        ),
      ),
    );
  }
}

/// A white rounded card with an optional heading, e.g. "Your deep checks".
class InfoCard extends StatelessWidget {
  const InfoCard({super.key, this.title, required this.children});

  final String? title;
  final List<Widget> children;

  @override
  Widget build(BuildContext context) {
    return Container(
      width: double.infinity,
      margin: const EdgeInsets.only(bottom: 16), // space between cards
      padding: const EdgeInsets.fromLTRB(16, 14, 16, 12),
      decoration: AppTheme.cardDecoration(),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          if (title != null) ...[
            Text(title!, style: AppFonts.heading(size: 17)),
            const SizedBox(height: 8),
          ],
          ...children,
        ],
      ),
    );
  }
}

/// One line inside an InfoCard:
///
///   (icon)  Label                 value   >     <- ">" only when it can be tapped
///           a small grey note
class InfoRow extends StatelessWidget {
  const InfoRow({
    super.key,
    required this.icon,
    required this.label,
    this.value,
    this.valueColor,
    this.valueWord,
    this.note,
    this.onTap,
  });

  final IconData icon;
  final String label;
  final String? value;       // shown on the right, e.g. "72.4%" or "Up to date"
  final Color? valueColor;   // e.g. the risk colour
  final String? valueWord;   // shown under the value in the same colour, e.g. "High risk"
  final String? note;        // the grey line under the label
  final VoidCallback? onTap; // null = just information, no chevron

  @override
  Widget build(BuildContext context) {
    final row = Padding(
      padding: const EdgeInsets.symmetric(vertical: 8),
      child: Row(
        children: [
          CircleAvatar(
            radius: 18,
            backgroundColor: AppColors.tileIconBg,
            child: Icon(icon, size: 18, color: AppColors.primary),
          ),
          const SizedBox(width: 12),

          // The label (and note) take the space left over.
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(label, style: AppFonts.body(size: 15)),
                if (note != null)
                  Text(note!, style: AppFonts.body(size: 14, color: AppColors.hint)),
              ],
            ),
          ),

          if (value != null) ...[
            const SizedBox(width: 8),
            Column(
              crossAxisAlignment: CrossAxisAlignment.end,
              children: [
                Text(
                  value!,
                  style: AppFonts.body(size: 15, weight: FontWeight.w700, color: valueColor),
                ),
                // The word next to the colour (for colour-blind users)
                if (valueWord != null)
                  Text(valueWord!,
                      style: AppFonts.body(size: 14, weight: FontWeight.w600, color: valueColor)),
              ],
            ),
          ],
          if (onTap != null) const Icon(Icons.chevron_right_rounded, color: AppColors.hint),
        ],
      ),
    );

    // Nothing happens on tap: just the row
    if (onTap == null) {
      return row;
    }

    // Pressable: the row rises a little when pointed at and sinks in when
    // pressed, with a ripple. No shadow of its own: the card already has one.
    return Pressable(
      onTap: onTap,
      borderRadius: AppTheme.radiusSmall,
      shadows: PressShadows.none,
      child: row,
    );
  }
}

/// One bullet point:  "•  Log out when you use a shared phone."
class Bullet extends StatelessWidget {
  const Bullet(this.text, {super.key});

  final String text;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.only(bottom: 6),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start, // the dot stays at the first line
        children: [
          Text('•  ', style: AppFonts.body(size: 14)),
          Expanded(child: Text(text, style: AppFonts.body(size: 14))),
        ],
      ),
    );
  }
}
