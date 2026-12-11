// FloatIn: when a screen opens, its first few cards fade in while drifting
// up a little, one after another (a small "floating" touch).
//
//   card 0  starts at   0 ms
//   card 1  starts at  50 ms      each one takes 280 ms,
//   card 2  starts at 100 ms      so all are done by 380 ms
//   card 3+ simply appear (only the first AppTheme.entranceMaxItems take part)
//
// It runs only the FIRST time the screen appears: scrolling back, switching
// tabs or a rebuild never plays it again. With reduced motion it never runs.
// All numbers are in theme/app_theme.dart.
import 'package:flutter/material.dart';

import '../theme/app_theme.dart';

class FloatIn extends StatefulWidget {
  const FloatIn({super.key, required this.group, required this.index, required this.child});

  final String group; // which screen, e.g. 'history' (so screens don't mix up)
  final int index;    // 0 = first card, 1 = second, ...
  final Widget child;

  @override
  State<FloatIn> createState() => _FloatInState();
}

// SingleTickerProviderStateMixin gives the AnimationController its "clock".
class _FloatInState extends State<FloatIn> with SingleTickerProviderStateMixin {
  AnimationController? _controller; // null = no animation, just show the card
  Animation<double>? _progress;     // 0 (hidden, lower) -> 1 (fully shown, in place)
  bool _checked = false;

  // didChangeDependencies (not initState) because reading MediaQuery and
  // PageStorage needs the context. _checked makes it run only once.
  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    if (_checked) {
      return;
    }
    _checked = true;

    // PageStorage remembers values for this screen, even when a card is
    // scrolled away and built again. "Has this card already floated in?"
    final storage = PageStorage.maybeOf(context);
    final id = 'floatIn-${widget.group}-${widget.index}';
    final alreadyShown = storage?.readState(context, identifier: id) == true;
    final reduceMotion = MediaQuery.disableAnimationsOf(context);
    if (alreadyShown || reduceMotion || widget.index >= AppTheme.entranceMaxItems) {
      return; // no animation
    }
    storage?.writeState(context, true, identifier: id);

    // This card waits (index x 50 ms), then takes 280 ms.
    final wait = AppTheme.entranceStagger * widget.index;
    final total = wait + AppTheme.entranceTime;
    final controller = AnimationController(vsync: this, duration: total);
    _controller = controller;
    // Interval: nothing happens during the wait, then 0 -> 1.
    _progress = CurvedAnimation(
      parent: controller,
      curve: Interval(wait.inMilliseconds / total.inMilliseconds, 1.0, curve: AppTheme.entranceCurve),
    );
    controller.forward();
  }

  @override
  void dispose() {
    _controller?.dispose(); // stop the clock when the card is removed
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final progress = _progress;
    if (progress == null) {
      return widget.child;
    }
    // Fade in, and move from 10 px lower up to its place.
    return FadeTransition(
      opacity: progress,
      child: AnimatedBuilder(
        animation: progress,
        builder: (context, child) => Transform.translate(
          offset: Offset(0, AppTheme.entranceDrift * (1 - progress.value)),
          child: child,
        ),
        child: widget.child,
      ),
    );
  }
}
