// Pressable: the ONE widget that makes tappable things feel "alive".
// Every tappable card, button and tile uses it, so the feel is the same
// everywhere. It has three states:
//
//   1. resting   floats a little above the background (soft 2-layer shadow)
//   2. hover     the mouse points at it, or the Tab key focuses it:
//                it rises 2.5 px and its shadow grows (Tab also shows a ring)
//   3. pressed   finger or mouse held down: it shrinks a little and its
//                shadow tightens, as if pushed in. On release it springs back.
//
// Every number (times, curves, scale, lift, shadows) is in theme/app_theme.dart.
//
// Rules it follows:
//   - onTap == null means disabled: no rise, no press, no vibration.
//   - Sliding the finger off, or scrolling, cancels the press (the item springs
//     back and nothing happens). Flutter's tap detector does this for us.
//   - Reduced motion (phone setting): nothing moves or shrinks; only the
//     shadow changes, instantly, so there is still feedback.
//   - The ripple (InkWell splash) is kept; the press effect comes on top of it.
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../theme/app_theme.dart';

/// Which vibration a tap gives (phones only; the web ignores it). It follows
/// the phone's own touch-vibration setting: if that is off, nothing is felt.
enum TapHaptic {
  none,      // no vibration
  light,     // HapticFeedback.lightImpact: main buttons ("Check", "LOG IN")
  selection, // HapticFeedback.selectionClick: choosing an option, opening a card
}

class Pressable extends StatefulWidget {
  const Pressable({
    super.key,
    required this.child,
    required this.onTap,
    this.decoration = const BoxDecoration(),
    this.borderRadius = AppTheme.radiusCard,
    this.shadows = AppTheme.cardShadows,
    this.pressScale = AppTheme.pressScaleCard,
    this.haptic = TapHaptic.none,
    this.isButton = true,
    this.splashColor,
    this.selected,
    this.clip = false,
  });

  final Widget child;
  final VoidCallback? onTap;       // what happens on tap (null = disabled)
  final BoxDecoration decoration;  // colour / gradient / border (shadows are added here)
  final double borderRadius;       // how round the corners are
  final PressShadows shadows;      // shadows for resting / hover / pressed
  final double pressScale;         // size while pressed (AppTheme.pressScaleSmall or ...Card)
  final TapHaptic haptic;          // vibration on tap
  final bool isButton;             // tells screen readers "this is a button"
  final Color? splashColor;        // ripple / pressed tint (null = AppTheme.pressTint)
  final bool? selected;            // for answer options: tells screen readers it is chosen
  final bool clip;                 // true = cut the content off at the rounded corners

  @override
  State<Pressable> createState() => _PressableState();
}

class _PressableState extends State<Pressable> {
  bool _hovered = false; // the mouse is over it
  bool _focused = false; // the Tab key moved focus onto it
  bool _pressed = false; // held down right now

  bool get _enabled => widget.onTap != null;

  void _handleTap() {
    // The vibration comes first, so it is felt at the same moment as the tap.
    if (widget.haptic == TapHaptic.light) {
      HapticFeedback.lightImpact();
    } else if (widget.haptic == TapHaptic.selection) {
      HapticFeedback.selectionClick();
    }
    widget.onTap!();
  }

  @override
  Widget build(BuildContext context) {
    final reduceMotion = MediaQuery.disableAnimationsOf(context);
    // A disabled item never rises or sinks in.
    final pressed = _enabled && _pressed;
    final raised = _enabled && !pressed && (_hovered || _focused);
    // The ring is shown only when focus came from the keyboard (not a tap).
    final showRing = _enabled &&
        _focused &&
        FocusManager.instance.highlightMode == FocusHighlightMode.traditional;

    // How long and with which curve: sinking in is quick; springing back has
    // one small overshoot; rising on hover is smooth.
    final Duration time;
    final Curve curve;
    if (pressed) {
      time = AppTheme.pressIn;
      curve = AppTheme.pressCurve;
    } else if (raised) {
      time = AppTheme.hoverTime;
      curve = AppTheme.hoverCurve;
    } else {
      time = AppTheme.pressRelease;
      curve = AppTheme.releaseCurve;
    }

    // Size and position for this state (always normal with reduced motion).
    final scale = (pressed && !reduceMotion) ? widget.pressScale : 1.0;
    final lift = (raised && !reduceMotion) ? AppTheme.hoverLift : 0.0;
    // The shadow for this state. It changes even with reduced motion, so
    // there is still feedback.
    final List<BoxShadow> shadow;
    if (pressed) {
      shadow = widget.shadows.pressed;
    } else if (raised) {
      shadow = widget.shadows.hover;
    } else {
      shadow = widget.shadows.rest;
    }

    final radius = BorderRadius.circular(widget.borderRadius);
    return Semantics(
      button: widget.isButton,
      enabled: _enabled,
      selected: widget.selected,
      // AnimatedContainer moves smoothly from the old look to the new one
      // whenever the state changes. Only position, size and shadow change:
      // never a blur, which would be slow on phones.
      // Outer one: position and size (this one may overshoot once on release).
      child: AnimatedContainer(
        duration: AppTheme.motion(context, time),
        curve: curve,
        // Matrix4: first move up by "lift", then shrink to "scale" around the centre.
        transform: Matrix4.translationValues(0, -lift, 0)..scaleByDouble(scale, scale, 1.0, 1.0),
        transformAlignment: Alignment.center,
        // Inner one: colour and shadow. It never overshoots (a shadow can't
        // be "less than none"), so it uses the smooth hover curve.
        child: AnimatedContainer(
          duration: AppTheme.motion(context, time),
          curve: pressed ? AppTheme.pressCurve : AppTheme.hoverCurve,
          decoration: widget.decoration.copyWith(borderRadius: radius, boxShadow: shadow),
          clipBehavior: widget.clip ? Clip.antiAlias : Clip.none,
          foregroundDecoration: showRing
              ? BoxDecoration(
                  borderRadius: radius,
                  border: Border.all(color: AppTheme.focusRingColor, width: AppTheme.focusRingWidth),
                )
              : null,
          // Material + InkWell: the ripple, the tap, the mouse and the keyboard.
          // InkWell already cancels a tap when the finger slides off or the
          // list scrolls, and Enter / Space on a focused item count as a tap.
          child: Material(
            type: MaterialType.transparency,
            child: InkWell(
              borderRadius: radius,
              // the ripple and the tint while held down
              splashColor: widget.splashColor ?? AppTheme.pressTint,
              highlightColor: widget.splashColor ?? AppTheme.pressTint,
              onTap: _enabled ? _handleTap : null,
              // true when held down, false when let go / cancelled
              onHighlightChanged: (down) => setState(() => _pressed = down),
              onHover: (over) => setState(() => _hovered = over),
              onFocusChange: (focus) => setState(() => _focused = focus),
              // No grey hover / focus fill: the rise and the ring show it instead.
              hoverColor: Colors.transparent,
              focusColor: Colors.transparent,
              // The tap target stays at least 48 x 48. (A press starts on the
              // full-size item, and the shrink only begins after the touch.)
              child: ConstrainedBox(
                constraints: const BoxConstraints(minWidth: 48, minHeight: 48),
                child: widget.child,
              ),
            ),
          ),
        ),
      ),
    );
  }
}

/// For input boxes (text boxes and drop-downs), which must NOT shrink: the
/// text has to stay still while typing. Instead, while the box is focused
/// (being typed in, or reached with the Tab key) it rises a little, and
/// [builder] is told "focused = true" so the box can show its teal glow
/// (AppTheme.fieldFocusGlow).
class FocusLift extends StatefulWidget {
  const FocusLift({super.key, required this.builder});

  final Widget Function(BuildContext context, bool focused) builder;

  @override
  State<FocusLift> createState() => _FocusLiftState();
}

class _FocusLiftState extends State<FocusLift> {
  bool _focused = false;

  @override
  Widget build(BuildContext context) {
    final reduceMotion = MediaQuery.disableAnimationsOf(context);
    final lift = (_focused && !reduceMotion) ? AppTheme.fieldFocusLift : 0.0;
    // Focus here does not take focus itself (canRequestFocus: false); it only
    // hears when the text box INSIDE it gains or loses focus.
    return Focus(
      canRequestFocus: false,
      skipTraversal: true,
      onFocusChange: (focus) => setState(() => _focused = focus),
      child: AnimatedContainer(
        duration: AppTheme.motion(context, AppTheme.hoverTime),
        curve: AppTheme.hoverCurve,
        transform: Matrix4.translationValues(0, -lift, 0),
        child: widget.builder(context, _focused),
      ),
    );
  }
}
