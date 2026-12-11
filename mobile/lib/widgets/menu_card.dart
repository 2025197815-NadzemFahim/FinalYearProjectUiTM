// The rounded white cards on the Profile mockup (Figure 3.24):
//
//   ( icon ) My Activity             >
//   ------------------------------------
//   ( icon ) Settings                 >
//
// MenuCard draws the card and the lines between rows; MenuItem is one row.
import 'package:flutter/material.dart';

import '../theme/app_theme.dart';
import 'pressable.dart';

/// One row: grey circle icon, label, chevron. Plain data - MenuCard draws it.
class MenuItem {
  const MenuItem({required this.icon, required this.label, required this.onTap, this.key});
  final IconData icon;
  final String label;
  final VoidCallback onTap;
  final Key? key; // lets tests find this row
}

class MenuCard extends StatelessWidget {
  const MenuCard({super.key, required this.items});

  final List<MenuItem> items;

  @override
  Widget build(BuildContext context) {
    return Container(
      decoration: AppTheme.cardDecoration(), // frosted white card
      // ClipRRect cuts the tap ripple to the rounded corners.
      child: ClipRRect(
        borderRadius: BorderRadius.circular(AppTheme.radiusCard),
        child: Material(
          color: Colors.transparent,
          child: Column(
            children: [
              for (var i = 0; i < items.length; i++) ...[
                if (i > 0) // a divider between rows, not before the first one
                  const Divider(height: 1, indent: 20, endIndent: 20, color: AppColors.divider),
                _MenuRow(item: items[i]),
              ],
            ],
          ),
        ),
      ),
    );
  }
}

class _MenuRow extends StatelessWidget {
  const _MenuRow({required this.item});
  final MenuItem item;

  @override
  Widget build(BuildContext context) {
    // Pressable: the row rises a little when pointed at and sinks in when
    // pressed (widgets/pressable.dart). No shadow of its own: the card has one.
    return Pressable(
      key: item.key,
      onTap: item.onTap,
      borderRadius: AppTheme.radiusSmall,
      shadows: PressShadows.none,
      child: Padding(
        padding: const EdgeInsets.symmetric(horizontal: 20, vertical: 18),
        // Row places its children left to right.
        child: Row(
          children: [
            CircleAvatar(
              radius: 20,
              backgroundColor: AppColors.tileIconBg,
              child: Icon(item.icon, color: AppColors.primary, size: 20),
            ),
            const SizedBox(width: 16),
            // Expanded makes the label take all the space left over,
            // which pushes the chevron to the far right.
            Expanded(child: Text(item.label, style: AppFonts.body(size: 17, weight: FontWeight.w500))),
            const Icon(Icons.chevron_right_rounded, color: AppColors.hint),
          ],
        ),
      ),
    );
  }
}
