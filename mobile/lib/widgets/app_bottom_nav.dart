// The Home / History / Profile bar at the bottom of 7 mockups.
//
// The SAME widget is used by HomeShell (the three tab pages) and by the
// prediction screens opened from Home, so the bar looks identical everywhere.
// Style B: a frosted bar; the chosen tab sits in a soft teal pill.
import 'dart:math' as math;

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../navigation/app_tabs.dart';
import '../theme/app_theme.dart';

class AppBottomNav extends StatelessWidget {
  const AppBottomNav({super.key, required this.currentIndex});

  /// Which tab is highlighted (AppTabs.home / history / profile).
  final int currentIndex;

  /// The tab shown last time (shared by every bottom bar in the app). Used to
  /// "pop" the icon only when the tab really changes, not when a screen opens.
  static int? _lastIndex;

  @override
  Widget build(BuildContext context) {
    final pop = _lastIndex != null && _lastIndex != currentIndex; // a new tab was chosen
    _lastIndex = currentIndex;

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
        onDestinationSelected: (index) {
          // A light "click" on a phone when switching to another tab
          if (index != currentIndex) {
            HapticFeedback.selectionClick();
          }
          AppTabs.goTo(context, index);
        },
        backgroundColor: AppColors.card,
        elevation: 0,
        height: 72,
        indicatorColor: AppColors.primary.withValues(alpha: 0.12), // the pill behind the icon
        animationDuration: AppTheme.motion(context, AppTheme.medium),
        labelTextStyle: WidgetStateProperty.resolveWith(labelStyle),
        destinations: [
          // To add a tab: add one here AND a page in home_shell.dart.
          NavigationDestination(
            icon: const Icon(Icons.home_outlined, size: 28, color: AppColors.hint),
            selectedIcon: _PopIcon(pop: pop, icon: Icons.home_rounded),
            label: 'Home',
          ),
          NavigationDestination(
            icon: const Icon(Icons.receipt_long_outlined, size: 28, color: AppColors.hint),
            selectedIcon: _PopIcon(pop: pop, icon: Icons.receipt_long_rounded),
            label: 'History',
          ),
          NavigationDestination(
            icon: const Icon(Icons.person_outline_rounded, size: 28, color: AppColors.hint),
            selectedIcon: _PopIcon(pop: pop, icon: Icons.person_rounded),
            label: 'Profile',
          ),
        ],
      ),
    );
  }
}

/// The chosen tab's icon. When [pop] is true it grows a little and comes back
/// once (AppTheme.navPopScale, within AppTheme.navPopTime).
class _PopIcon extends StatelessWidget {
  const _PopIcon({required this.pop, required this.icon});

  final bool pop;
  final IconData icon;

  @override
  Widget build(BuildContext context) {
    // t goes from 0 to 1 once. sin(pi * t) goes 0 -> 1 -> 0, so the size goes
    // 100% -> 118% -> 100%. Without a pop (or with reduced motion) t starts at 1.
    return TweenAnimationBuilder<double>(
      tween: Tween(begin: pop ? 0 : 1, end: 1),
      duration: AppTheme.motion(context, AppTheme.navPopTime),
      builder: (context, t, child) => Transform.scale(
        scale: 1 + (AppTheme.navPopScale - 1) * math.sin(math.pi * t),
        child: child,
      ),
      child: Icon(icon, size: 28, color: AppColors.primary),
    );
  }
}
