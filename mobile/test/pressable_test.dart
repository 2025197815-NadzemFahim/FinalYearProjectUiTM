// Tests for Pressable (widgets/pressable.dart): the touch feedback that every
// tappable card and button uses.
//
// How a "press" is measured: tester.getRect gives the box as it is DRAWN on
// screen, including any shrink or rise. So a pressed 200-wide box measures
// 200 x 0.96 = 192 wide, and a raised box has its top 2.5 px higher.
import 'package:chronic_disease_app/theme/app_theme.dart';
import 'package:chronic_disease_app/widgets/pressable.dart';
import 'package:flutter/gestures.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';

const _box = Key('box');

/// A screen with one Pressable in the middle. [reduceMotion] = the phone
/// setting "Remove animations".
Widget _host({VoidCallback? onTap, bool reduceMotion = false, TapHaptic haptic = TapHaptic.none}) {
  return MaterialApp(
    builder: (context, child) => MediaQuery(
      data: MediaQuery.of(context).copyWith(disableAnimations: reduceMotion),
      child: child!,
    ),
    home: Scaffold(
      body: Center(
        child: Pressable(
          onTap: onTap,
          pressScale: AppTheme.pressScaleSmall, // 0.96
          haptic: haptic,
          child: const SizedBox(key: _box, width: 200, height: 100),
        ),
      ),
    ),
  );
}

void main() {
  testWidgets('a tap calls onTap exactly once', (tester) async {
    var taps = 0;
    await tester.pumpWidget(_host(onTap: () => taps++));
    await tester.tap(find.byType(Pressable));
    await tester.pumpAndSettle();
    expect(taps, 1);
  });

  testWidgets('a disabled item (onTap: null) does nothing and does not shrink', (tester) async {
    await tester.pumpWidget(_host(onTap: null));
    final gesture = await tester.startGesture(tester.getCenter(find.byKey(_box)));
    await tester.pumpAndSettle();
    expect(tester.getRect(find.byKey(_box)).width, 200); // not pressed in
    await gesture.up();
    await tester.pumpAndSettle();
    // No onTap to call, and no error was thrown.
    expect(tester.takeException(), isNull);
  });

  testWidgets('held down it is smaller; after release it is full size again', (tester) async {
    var taps = 0;
    await tester.pumpWidget(_host(onTap: () => taps++));
    final gesture = await tester.startGesture(tester.getCenter(find.byKey(_box)));
    await tester.pumpAndSettle(); // let the 100 ms "sink in" finish
    expect(tester.getRect(find.byKey(_box)).width, closeTo(200 * AppTheme.pressScaleSmall, 0.01));

    await gesture.up();
    await tester.pumpAndSettle(); // let the spring-back finish
    expect(tester.getRect(find.byKey(_box)).width, closeTo(200, 0.01));
    expect(taps, 1);
  });

  testWidgets('sliding the finger off cancels the tap', (tester) async {
    var taps = 0;
    await tester.pumpWidget(_host(onTap: () => taps++));
    final gesture = await tester.startGesture(tester.getCenter(find.byKey(_box)));
    await tester.pumpAndSettle();
    await gesture.moveBy(const Offset(0, 300)); // far off the box
    await tester.pumpAndSettle();
    await gesture.up();
    await tester.pumpAndSettle();
    expect(taps, 0);                                                  // nothing happened
    expect(tester.getRect(find.byKey(_box)).width, closeTo(200, 0.01)); // sprang back
  });

  testWidgets('the mouse over it makes it rise', (tester) async {
    await tester.pumpWidget(_host(onTap: () {}));
    final restTop = tester.getRect(find.byKey(_box)).top;
    final mouse = await tester.createGesture(kind: PointerDeviceKind.mouse);
    await mouse.addPointer(location: Offset.zero);
    await mouse.moveTo(tester.getCenter(find.byKey(_box)));
    await tester.pumpAndSettle();
    expect(tester.getRect(find.byKey(_box)).top, closeTo(restTop - AppTheme.hoverLift, 0.01));
    await mouse.removePointer();
  });

  testWidgets('with reduced motion nothing shrinks or moves (but the tap still works)',
      (tester) async {
    var taps = 0;
    await tester.pumpWidget(_host(onTap: () => taps++, reduceMotion: true));
    final rest = tester.getRect(find.byKey(_box));

    // Mouse over it: no rise
    final mouse = await tester.createGesture(kind: PointerDeviceKind.mouse);
    await mouse.addPointer(location: Offset.zero);
    await mouse.moveTo(tester.getCenter(find.byKey(_box)));
    await tester.pump();
    expect(tester.getRect(find.byKey(_box)), rest);
    await mouse.removePointer();

    // Held down: no shrink
    final finger = await tester.startGesture(tester.getCenter(find.byKey(_box)));
    await tester.pump();
    expect(tester.getRect(find.byKey(_box)), rest);
    await finger.up();
    await tester.pump();
    expect(taps, 1);
  });

  testWidgets('vibration: a light tap for a main button, none when disabled', (tester) async {
    // Listen to the messages Flutter sends to the phone's vibration motor.
    final vibrations = <Object?>[];
    tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(SystemChannels.platform,
        (call) async {
      if (call.method == 'HapticFeedback.vibrate') {
        vibrations.add(call.arguments);
      }
      return null;
    });
    addTearDown(() => tester.binding.defaultBinaryMessenger
        .setMockMethodCallHandler(SystemChannels.platform, null));

    await tester.pumpWidget(_host(onTap: () {}, haptic: TapHaptic.light));
    await tester.tap(find.byType(Pressable));
    await tester.pumpAndSettle();
    expect(vibrations, ['HapticFeedbackType.lightImpact']);

    vibrations.clear();
    await tester.pumpWidget(_host(onTap: null, haptic: TapHaptic.light));
    await tester.tap(find.byType(Pressable));
    await tester.pumpAndSettle();
    expect(vibrations, isEmpty);
  });

  testWidgets('scrolling a list over a card: no tap, not stuck pressed, no vibration',
      (tester) async {
    final vibrations = <Object?>[];
    tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(SystemChannels.platform,
        (call) async {
      if (call.method == 'HapticFeedback.vibrate') {
        vibrations.add(call.arguments);
      }
      return null;
    });
    addTearDown(() => tester.binding.defaultBinaryMessenger
        .setMockMethodCallHandler(SystemChannels.platform, null));

    var taps = 0;
    await tester.pumpWidget(MaterialApp(
      home: Scaffold(
        body: ListView(
          children: [
            Pressable(
              onTap: () => taps++,
              haptic: TapHaptic.selection,
              child: const SizedBox(key: _box, width: 200, height: 100),
            ),
            const SizedBox(height: 2000), // something to scroll
          ],
        ),
      ),
    ));
    final width = tester.getRect(find.byKey(_box)).width;

    // Put a finger on the card and drag the list up, like scrolling.
    // 60 px is well past the point where a touch becomes a scroll (18 px).
    await tester.drag(find.byType(Pressable), const Offset(0, -60));
    await tester.pumpAndSettle();

    expect(taps, 0);                                             // the card did not open
    expect(vibrations, isEmpty);                                 // no vibration
    expect(tester.getRect(find.byKey(_box)).width, closeTo(width, 0.01)); // not stuck pressed
  });
}
