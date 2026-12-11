// The card that opens and closes, from Figures 3.20 and 3.22:
//
//   | (ring) Heart Disease                   v |   <- header (tap to open/close)
//   |        [ High risk ]                     |      leading + badge are optional
//   |------------------------------------------|   <- thin line (only when open)
//   |  Your responses indicate ...             |   <- body (only when open)
//   |             [ Deep Check ]               |
//
// It is a StatefulWidget because "open or closed" changes while it is on screen.
import 'package:flutter/material.dart';

import '../theme/app_theme.dart';
import 'pressable.dart';

class ExpandableCard extends StatefulWidget {
  const ExpandableCard({
    super.key,
    required this.title,
    required this.child,
    this.trailingText,
    this.leading,
    this.badge,
    this.initiallyExpanded = false,
  });

  final String title;          // "Heart Disease"
  final String? trailingText;  // grey text after the title, e.g. "updated 1/10/2026"
  final Widget? leading;       // left of the title, e.g. a RiskRing
  final Widget? badge;         // under the title, e.g. a RiskChip
  final Widget child;          // what appears when the card is open
  final bool initiallyExpanded;

  @override
  State<ExpandableCard> createState() => _ExpandableCardState();
}

class _ExpandableCardState extends State<ExpandableCard> {
  // "late" = given a value before first use (in initState below).
  late bool _expanded;

  @override
  void initState() {
    super.initState();
    _expanded = widget.initiallyExpanded; // "widget." reads the constructor values
  }

  @override
  Widget build(BuildContext context) {
    return Container(
      margin: const EdgeInsets.only(bottom: 14), // space BELOW the card (outside it)
      decoration: AppTheme.cardDecoration(),     // frosted white card (theme)
      child: Column(
        children: [
          // Pressable makes the header tappable: it rises a little when pointed
          // at, sinks in when pressed (with a ripple) and gives a light "click"
          // on a phone. No shadow of its own: the card already has one.
          Pressable(
            // setState changes the value AND redraws the card.
            onTap: () => setState(() => _expanded = !_expanded),
            shadows: PressShadows.none,
            haptic: TapHaptic.selection,
            child: Padding(
              padding: const EdgeInsets.fromLTRB(18, 16, 12, 16), // left, top, right, bottom
              child: Row(
                children: [
                  if (widget.leading != null) ...[widget.leading!, const SizedBox(width: 14)],
                  // Expanded: the texts take all the space left of the arrow.
                  Expanded(child: _titleBlock()),
                  // The arrow points down when closed and turns up when open.
                  AnimatedRotation(
                    turns: _expanded ? 0.5 : 0,
                    duration: AppTheme.motion(context, AppTheme.fast),
                    child: const Icon(Icons.keyboard_arrow_down_rounded,
                        size: 30, color: AppColors.hint),
                  ),
                ],
              ),
            ),
          ),
          // AnimatedSize smoothly grows/shrinks the card when the body appears.
          // Open: a thin line, then the body. Closed: nothing below the header.
          AnimatedSize(
            duration: AppTheme.motion(context, AppTheme.medium),
            curve: Curves.easeOutCubic,
            child: _expanded
                ? Column(children: [
                    const Divider(height: 1, thickness: 1, color: AppColors.divider),
                    Padding(
                        padding: const EdgeInsets.fromLTRB(22, 20, 22, 20), child: widget.child),
                  ])
                : const SizedBox(width: double.infinity),
          ),
        ],
      ),
    );
  }

  /// The title, the grey text after it and the badge under it.
  Widget _titleBlock() {
    // Wrap: if the title and the grey text don't fit on one line (a narrow
    // phone), the grey text moves under the title instead of being cut off.
    final titleLine = Wrap(
      spacing: 8, // gap between the title and the grey text
      crossAxisAlignment: WrapCrossAlignment.center,
      children: [
        Text(widget.title, style: AppFonts.heading(size: 17)),
        if (widget.trailingText != null)
          Text(widget.trailingText!, style: AppFonts.body(size: 14, color: AppColors.hint)),
      ],
    );
    if (widget.badge == null) {
      return titleLine;
    } else {
      return Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [titleLine, const SizedBox(height: 6), widget.badge!],
      );
    }
  }
}
