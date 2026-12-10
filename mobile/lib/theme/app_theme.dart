// =============================================================================
// THEME: every colour, font, corner, shadow and animation time in the app.
//
// Style "B. Soft futuristic" (UI refresh, docs/ui_refresh_changes.md): a light
// mint-to-lavender background, frosted white cards, a teal-to-indigo gradient
// on the main buttons with a soft glow, and ring gauges for the risk %.
//
// Why one file? If the supervisor asks for a different colour, you change ONE
// line here and every screen follows. Screens say "AppColors.primary", never
// "Color(0xFF0B7470)" directly.
//
// Readability (users are 21 to 85): every text colour below has a contrast of
// at least 4.5:1 on the cards and the background (WCAG AA).
// =============================================================================
import 'package:flutter/material.dart';
import 'package:google_fonts/google_fonts.dart';

/// All the colours. In brackets: the contrast on the white cards.
class AppColors {
  // A Color is written as 0xAARRGGBB: AA = opacity (FF = solid), then red, green, blue.

  // ---- main colours
  static const primary = Color(0xFF0B7470);     // teal: buttons, links, selected tab (5.6:1)
  static const primaryDark = Color(0xFF075955); // darker teal: profile ring, pressed states
  static const accent = Color(0xFF4F46E5);      // indigo: end of the gradient, YES/NO radios
  static const onPrimary = Colors.white;        // text on teal / the gradient

  // ---- text and lines
  static const text = Color(0xFF102A33);        // normal text and headings (14:1)
  static const heading = text;                  // "Hello" on the login screen
  static const hint = Color(0xFF4A626B);        // grey subtitles, dates, placeholders (6.0:1)
  static const iconGrey = Color(0xFF5B7078);    // icons inside input fields
  static const divider = Color(0xFFDCE7EA);     // thin lines inside cards

  // ---- surfaces
  static const backgroundTop = Color(0xFFE6F3F2);    // background gradient: mint at the top...
  static const backgroundBottom = Color(0xFFEEECFA); // ...to lavender at the bottom
  static const card = Color(0xE6FFFFFF);        // frosted card: white at 90%
  static const cardBorder = Color(0xFFFFFFFF);  // the bright edge of a frosted card
  static const field = Colors.white;            // input boxes stay solid white (easy to read)
  static const tileIconBg = Color(0xFFE3F0EF);  // soft circle behind profile / menu icons
  static const segmentTrack = Color(0xFFE3ECEE); // Male/Female toggle background
  static const lavenderCard = Color(0xFFECEBFD); // "Predict a Disease" card (Main)
  static const mintCard = Color(0xFFDFF2EF);    // "View Prediction History" card (Main)
  static const errorCard = Color(0xFFFDECEC);   // light red banner ("could not load")

  // ---- risk colours: green = low, orange = moderate, red = high. Always shown
  // with their word ("Low risk"...) so colour-blind users don't need the colour.
  static const riskLow = Color(0xFF167C4B);      // (5.2:1)
  static const riskModerate = Color(0xFFB45309); // (5.0:1)
  static const riskHigh = Color(0xFFC62828);     // (5.6:1)
  static const error = riskHigh;                 // red error text under a field

  // ---- Main screen banners and info cards (white text on them: 4.5:1 or more)
  static const bannerHeart = [Color(0xFFC73E33), Color(0xFFA61E1E)];
  static const bannerBlue = [Color(0xFF3563D6), Color(0xFF1E3A9F)];
  static const bannerPurple = [Color(0xFF7C3AED), Color(0xFF5B21B6)];
  static const infoBlue = Color(0xFF2B55D0);
  static const infoRed = Color(0xFFC2352B);
  static const videoBox = [primaryDark, accent]; // "Video coming soon" box in a guide
}

/// Fonts: Plus Jakarta Sans everywhere (a clean, modern font that stays easy to
/// read at small sizes). Headings use the same font, only bolder.
///
/// google_fonts downloads the font the first time it is used (needs internet
/// once), then caches it. Tests switch this off with [useGoogleFonts] = false
/// so they don't need the internet.
class AppFonts {
  static bool useGoogleFonts = true;

  /// The smallest text size in the app (readability for older users).
  static const minSize = 14.0;

  /// Normal text.
  static TextStyle body({double size = 15, FontWeight weight = FontWeight.w400, Color? color}) {
    return _jakarta(size, weight, color ?? AppColors.text, height: 1.4);
  }

  /// Headings, card titles and questions (bold).
  static TextStyle heading({double size = 18, FontWeight weight = FontWeight.w700, Color? color}) {
    return _jakarta(size, weight, color ?? AppColors.text, letterSpacing: -0.2);
  }

  /// The big "Hello" / "Create account" titles (extra bold).
  static TextStyle title({double size = 30, FontWeight weight = FontWeight.w800, Color? color}) {
    return _jakarta(size, weight, color ?? AppColors.text, letterSpacing: -0.5);
  }

  /// One place that builds every text style.
  static TextStyle _jakarta(double size, FontWeight weight, Color color,
      {double? height, double letterSpacing = 0}) {
    final style = TextStyle(
      fontSize: size,
      fontWeight: weight,
      color: color,
      height: height,
      letterSpacing: letterSpacing,
    );
    return useGoogleFonts ? GoogleFonts.plusJakartaSans(textStyle: style) : style;
  }
}

/// Shared shapes, shadows, gradients and animation times.
class AppTheme {
  // ---- corners (how round)
  static const double radiusCard = 22;    // cards
  static const double radiusField = 16;   // input boxes and drop-downs
  static const double radiusButton = 28;  // pill-shaped buttons
  static const double radiusSmall = 12;   // small tiles and chips

  // ---- animation times (kept short: 200 to 400 ms)
  static const fast = Duration(milliseconds: 200);   // arrows, small changes
  static const medium = Duration(milliseconds: 300); // cards opening, tabs
  static const slow = Duration(milliseconds: 400);   // the ring gauge filling up

  /// The animation time to use, or zero when the phone asks for reduced motion
  /// (Settings > Accessibility > Remove animations).
  static Duration motion(BuildContext context, Duration d) =>
      MediaQuery.disableAnimationsOf(context) ? Duration.zero : d;

  /// Soft shadow under cards and fields ("floating" look).
  /// blurRadius = how soft the edge is; offset = (x, y) - y: 8 pushes it downwards.
  static const List<BoxShadow> softShadow = [
    BoxShadow(color: Color(0x14102A33), blurRadius: 24, offset: Offset(0, 8)),
  ];

  /// The soft teal glow under the main buttons.
  static const List<BoxShadow> glow = [
    BoxShadow(color: Color(0x590B7470), blurRadius: 18, offset: Offset(0, 6)),
  ];

  // ===========================================================================
  // TOUCH FEEDBACK (used by widgets/pressable.dart)
  // Tappable things float a little: they rise when pointed at, sink in when
  // pressed, and spring back up when let go. Only tappable things do this.
  // ===========================================================================

  // ---- how long each move takes
  static const pressIn = Duration(milliseconds: 100);      // sinking in: feels instant (the one exception to 200-400 ms)
  static const pressRelease = Duration(milliseconds: 220); // springing back up after letting go
  static const hoverTime = Duration(milliseconds: 180);    // rising when the mouse points at it

  // ---- the shape of each move (a "curve" = fast at first, then slow, etc.)
  static const pressCurve = Curves.easeOut;          // sinks in quickly, then settles
  static const releaseCurve = Curves.easeOutBack;    // springs back with ONE small overshoot, no wobble
  static const hoverCurve = Curves.easeOutCubic;     // rises smoothly

  // ---- how far it moves
  static const double pressScaleSmall = 0.96; // buttons and small tiles shrink to 96% when pressed
  static const double pressScaleCard = 0.98;  // big cards shrink to 98% (less, because they are big)
  static const double hoverLift = 2.5;        // rises 2.5 px when pointed at or focused

  // ---- keyboard focus ring (Tab key): a clear indigo outline, for accessibility
  static const focusRingColor = AppColors.accent;
  static const double focusRingWidth = 2.5;

  /// The faint teal tint (and ripple) over an item while it is held down.
  /// It also gives feedback when the phone asks for reduced motion.
  static const pressTint = Color(0x0F0B7470); // teal at 6% (ripple + tint together stay soft)
  /// The same, in white, for coloured items (main buttons, Main screen banners).
  static const pressTintOnColour = Color(0x14FFFFFF); // white at 8%

  /// Card shadows in the three states. Two layers each: one wide and faint
  /// (the "floating" feel) and one small and close (the edge). Tinted with the
  /// dark text colour, never pure black.
  static const cardShadows = PressShadows(
    rest: [
      BoxShadow(color: Color(0x14102A33), blurRadius: 24, offset: Offset(0, 8)),
      BoxShadow(color: Color(0x0F102A33), blurRadius: 4, offset: Offset(0, 1)),
    ],
    // Pointed at: higher up, so the shadow is bigger, further away and softer
    hover: [
      BoxShadow(color: Color(0x1A102A33), blurRadius: 32, offset: Offset(0, 14)),
      BoxShadow(color: Color(0x0A102A33), blurRadius: 6, offset: Offset(0, 2)),
    ],
    // Pressed: pushed into the surface, so the shadow is small and tight
    pressed: [
      BoxShadow(color: Color(0x10102A33), blurRadius: 10, offset: Offset(0, 3)),
      BoxShadow(color: Color(0x14102A33), blurRadius: 2, offset: Offset(0, 1)),
    ],
  );

  /// The teal glow under the main buttons, in the same three states.
  static const buttonShadows = PressShadows(
    rest: [
      BoxShadow(color: Color(0x590B7470), blurRadius: 18, offset: Offset(0, 6)),
      BoxShadow(color: Color(0x260B7470), blurRadius: 4, offset: Offset(0, 1)),
    ],
    hover: [
      BoxShadow(color: Color(0x660B7470), blurRadius: 26, offset: Offset(0, 10)),
      BoxShadow(color: Color(0x1F0B7470), blurRadius: 6, offset: Offset(0, 2)),
    ],
    pressed: [
      BoxShadow(color: Color(0x400B7470), blurRadius: 8, offset: Offset(0, 2)),
      BoxShadow(color: Color(0x330B7470), blurRadius: 2, offset: Offset(0, 1)),
    ],
  );

  /// Lighter shadows for small tiles (answer options, the back arrow, the
  /// Male/Female toggle): many of them sit close together, so they float less.
  static const tileShadows = PressShadows(
    rest: [
      BoxShadow(color: Color(0x0D102A33), blurRadius: 8, offset: Offset(0, 2)),
      BoxShadow(color: Color(0x0A102A33), blurRadius: 2, offset: Offset(0, 1)),
    ],
    hover: [
      BoxShadow(color: Color(0x14102A33), blurRadius: 14, offset: Offset(0, 5)),
      BoxShadow(color: Color(0x0A102A33), blurRadius: 3, offset: Offset(0, 1)),
    ],
    pressed: [
      BoxShadow(color: Color(0x0A102A33), blurRadius: 3, offset: Offset(0, 1)),
      BoxShadow(color: Color(0x0F102A33), blurRadius: 1, offset: Offset(0, 0.5)),
    ],
  );

  // ---- input boxes: they do NOT shrink (the text must stay still while
  // typing). When focused they rise a little and get a soft teal glow.
  static const double fieldFocusLift = 1.5; // rises 1.5 px while typing in it
  static const List<BoxShadow> fieldFocusGlow = [
    BoxShadow(color: Color(0x330B7470), blurRadius: 14, spreadRadius: 1, offset: Offset(0, 4)),
    BoxShadow(color: Color(0x1A0B7470), blurRadius: 3, offset: Offset(0, 1)),
  ];

  // ---- bottom bar: the newly chosen tab's icon "pops" (a little bigger, then back)
  static const double navPopScale = 1.18;                  // grows to 118%...
  static const navPopTime = Duration(milliseconds: 250);   // ...and is back to normal after 250 ms

  // ---- screen opening: cards fade in while drifting up, one after another
  static const double entranceDrift = 10;                   // starts 10 px lower
  static const entranceTime = Duration(milliseconds: 280);  // each card's fade-in
  static const entranceStagger = Duration(milliseconds: 50); // the next card starts 50 ms later
  static const int entranceMaxItems = 3;                    // only the first 3 items take part
  static const entranceCurve = Curves.easeOutCubic;
  // (Item 3 starts at 2 x 50 = 100 ms and ends at 100 + 280 = 380 ms: under 400.)

  /// Teal -> indigo, on the main buttons, the header wave and the selected tab.
  static const primaryGradient = LinearGradient(
    begin: Alignment.centerLeft,
    end: Alignment.centerRight,
    colors: [AppColors.primary, AppColors.accent],
  );

  /// The page background: mint at the top-left to lavender at the bottom-right.
  static const backgroundGradient = LinearGradient(
    begin: Alignment.topLeft,
    end: Alignment.bottomRight,
    colors: [AppColors.backgroundTop, AppColors.backgroundBottom],
  );

  /// A frosted card: white at 90%, a bright edge and the soft shadow.
  static BoxDecoration cardDecoration({double radius = radiusCard}) => BoxDecoration(
        color: AppColors.card,
        borderRadius: BorderRadius.circular(radius),
        border: Border.all(color: AppColors.cardBorder),
        boxShadow: softShadow,
      );

  /// The frosted card look WITHOUT its shadow, for tappable cards: Pressable
  /// adds the shadow itself (AppTheme.cardShadows), so it can change on touch.
  static const frostedSurface = BoxDecoration(
    color: AppColors.card,
    border: Border.fromBorderSide(BorderSide(color: AppColors.cardBorder)),
  );

  /// The app-wide Material theme. Widgets that aren't given a style use these.
  static ThemeData light() {
    final base = ThemeData(
      useMaterial3: true,
      colorScheme: ColorScheme.fromSeed(
        seedColor: AppColors.primary,
        primary: AppColors.primary,
        secondary: AppColors.accent,
        error: AppColors.error,
      ),
      // See-through, so the gradient behind every page shows (_GradientPages).
      scaffoldBackgroundColor: Colors.transparent,
      pageTransitionsTheme: const PageTransitionsTheme(builders: {
        TargetPlatform.android: _GradientPages(),
        TargetPlatform.iOS: _GradientPages(),
        TargetPlatform.windows: _GradientPages(),
        TargetPlatform.macOS: _GradientPages(),
        TargetPlatform.linux: _GradientPages(),
        TargetPlatform.fuchsia: _GradientPages(),
      }),
      // Radio buttons: indigo when chosen
      radioTheme: RadioThemeData(
        fillColor: WidgetStateProperty.resolveWith((states) =>
            states.contains(WidgetState.selected) ? AppColors.accent : AppColors.iconGrey),
      ),
      // Text buttons (links like "What does this result mean?"): teal, at least 48 high
      textButtonTheme: TextButtonThemeData(
        style: TextButton.styleFrom(
          foregroundColor: AppColors.primary,
          minimumSize: const Size(48, 48),
          textStyle: AppFonts.body(size: 15, weight: FontWeight.w600),
        ),
      ),
      // Outlined buttons ("No, continue without it"): pill shape, teal edge
      outlinedButtonTheme: OutlinedButtonThemeData(
        style: OutlinedButton.styleFrom(
          foregroundColor: AppColors.primary,
          backgroundColor: AppColors.card,
          minimumSize: const Size(48, 48),
          padding: const EdgeInsets.symmetric(horizontal: 24),
          side: const BorderSide(color: AppColors.primary, width: 1.5),
          shape: const StadiumBorder(),
          textStyle: AppFonts.body(size: 15, weight: FontWeight.w600),
        ),
      ),
      // Pop-up messages (error dialogs, "Log out?"): rounded, white
      dialogTheme: DialogThemeData(
        backgroundColor: Colors.white,
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(radiusCard)),
        titleTextStyle: AppFonts.heading(size: 20),
        contentTextStyle: AppFonts.body(size: 15),
      ),
      // The small message bar at the bottom ("Link sent to ...")
      snackBarTheme: SnackBarThemeData(
        behavior: SnackBarBehavior.floating,
        backgroundColor: AppColors.text,
        contentTextStyle: AppFonts.body(size: 15, color: Colors.white),
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(radiusSmall)),
      ),
      progressIndicatorTheme: const ProgressIndicatorThemeData(color: AppColors.primary),
    );
    if (!AppFonts.useGoogleFonts) {
      return base; // tests: keep the built-in font
    }
    // Every Text without its own style uses Plus Jakarta Sans. (We pass the
    // font NAME: google_fonts 9 builds its TextTheme from the separate
    // material_ui package, which the Flutter SDK's ThemeData does not accept.)
    final jakarta = GoogleFonts.plusJakartaSans().fontFamily;
    return base.copyWith(
      textTheme: base.textTheme.apply(
        fontFamily: jakarta,
        bodyColor: AppColors.text,
        displayColor: AppColors.text,
      ),
    );
  }
}

/// The shadows of one tappable thing in its three states (see Pressable).
class PressShadows {
  const PressShadows({required this.rest, required this.hover, required this.pressed});

  final List<BoxShadow> rest;    // resting: floating a little
  final List<BoxShadow> hover;   // pointed at or focused: risen a little
  final List<BoxShadow> pressed; // held down: pushed in

  /// No shadow at all (for example a disabled button).
  static const none = PressShadows(rest: [], hover: [], pressed: []);
}

/// How one page replaces another. Every page gets the gradient background
/// behind it here (one place, instead of in every screen), then the standard
/// zoom-and-fade. With reduced motion the new page simply appears.
class _GradientPages extends PageTransitionsBuilder {
  const _GradientPages();

  @override
  Widget buildTransitions<T>(PageRoute<T> route, BuildContext context,
      Animation<double> animation, Animation<double> secondaryAnimation, Widget child) {
    final page = DecoratedBox(
      decoration: const BoxDecoration(gradient: AppTheme.backgroundGradient),
      child: child,
    );
    if (MediaQuery.disableAnimationsOf(context)) {
      return page;
    } else {
      return const ZoomPageTransitionsBuilder()
          .buildTransitions(route, context, animation, secondaryAnimation, page);
    }
  }
}
