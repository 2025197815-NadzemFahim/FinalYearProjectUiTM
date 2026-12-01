// The Home / History / Profile bar at the bottom of 7 mockups.
//
// The SAME widget is used by HomeShell (the three tab pages) and by the
// prediction screens opened from Home, so the bar looks identical everywhere.
// Style B: a frosted bar; the chosen tab sits in a soft teal pill.
import 'package:flutter/material.dart';

import '../navigation/app_tabs.dart';
import '../theme/app_theme.dart';

class AppBottomNav extends StatelessWidget {
  const AppBottomNav({super.key, required this.currentIndex});

  /// Which tab is highlighted (AppTabs.home / history / profile).
  final int currentIndex;

  @override
  Widget build(BuildContext context) {
    // Label style: bold and teal for the chosen tab, grey for the others.
    TextStyle labelStyle(Set<WidgetState> states) {
      if (states.contains(WidgetState.selected)) {
        return AppFonts.body(size: 14, weight: FontWeight.w700, color: AppColors.primary);
      } else {
        return AppFonts.body(size: 14, weight: FontWeight.w500, color: AppColors.hint);
      }
    }

    return DecoratedBox(
      // The thin line along the top of the bar in the mockup.
      decoration: const BoxDecoration(
        border: Border(top: BorderSide(color: AppColors.divider)),
      ),
      child: NavigationBar(
        selectedIndex: currentIndex,
        // What happens on tap: switch to that tab (closing any pushed screens).
        onDestinationSelected: (index) => AppTabs.goTo(context, index),
        backgroundColor: AppColors.card,
        elevation: 0,
        height: 72,
        indicatorColor: AppColors.primary.withValues(alpha: 0.12), // the pill behind the icon
        animationDuration: AppTheme.motion(context, AppTheme.medium),
        labelTextStyle: WidgetStateProperty.resolveWith(labelStyle),
        destinations: const [
          // To add a tab: add one here AND a page in home_shell.dart.
          NavigationDestination(
            icon: Icon(Icons.home_outlined, size: 28, color: AppColors.hint),
            selectedIcon: Icon(Icons.home_rounded, size: 28, color: AppColors.primary),
            label: 'Home',
          ),
          NavigationDestination(
            icon: Icon(Icons.receipt_long_outlined, size: 28, color: AppColors.hint),
            selectedIcon: Icon(Icons.receipt_long_rounded, size: 28, color: AppColors.primary),
            label: 'History',
          ),
          NavigationDestination(
            icon: Icon(Icons.person_outline_rounded, size: 28, color: AppColors.hint),
            selectedIcon: Icon(Icons.person_rounded, size: 28, color: AppColors.primary),
            label: 'Profile',
          ),
        ],
      ),
    );
  }
}
