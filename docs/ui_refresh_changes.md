# UI refresh: changes from the Chapter 3 design

For report Section 4.4.4 "Changes from the Chapter 3 Design". Done 2026-12-01.

**What changed:** only the look (colours, font, corners, shadows, icons, gentle motion).
**What did not change:** what the app calculates, sends to the API, saves or shows as text
(risk %, risk labels, explanation sentences, questions and their order, navigation). Every
screen keeps its elements in the same place and order as its figure (Figures 3.15 to 3.24).
The one exception, approved before the work started: on the Deep-Check Result screen a ring
gauge replaces the circle with a tick.

Screenshots (outside the repo): `C:\Users\Nadzem Fahim (NAKA)\FYP\UI_refresh_screenshots\`
`before\`, `after\` and `style_previews\` (the three styles that were compared).

## Why: the chosen style

Three styles were built as previews of the Quick Prediction Result screen: **A. Clean
clinical**, **B. Soft futuristic** and **C. Dark futuristic**. **B was chosen.** It feels modern
and "smart" while staying light and calm, which suits a medical screening app for users aged
21 to 85. C (dark) was rejected because white text on a dark background is harder to read for
many older users, and because it would look very different from the Chapter 3 figures.

The old colours also failed the readability target (WCAG AA, 4.5:1 contrast). The new ones
pass:

| What | Before | Contrast | After | Contrast |
|---|---|---|---|---|
| Buttons, links | green `#1FA672` | 3.1:1 | teal `#0B7470` | 5.6:1 |
| Grey text | `#A0A0A0` | 2.6:1 | `#4A626B` | 5.5:1 or more |
| Moderate risk | orange `#F2994A` | 2.2:1 | `#B45309` | 4.9:1 |
| High risk | red `#EE4A3B` | 3.7:1 | `#C62828` | 5.5:1 |
| Low risk | green `#1FA672` | 3.1:1 | `#167C4B` | 5.1:1 |

## Changes for the whole app

| Change | Why |
|---|---|
| Light mint-to-lavender gradient background on every page | Modern, calm; softer than plain white |
| Frosted white cards (white at 90%, bright edge, soft shadow, 22 px corners) | "Smart", layered look; text stays on near-white, so it is easy to read |
| Main buttons: pill shape, teal-to-indigo gradient, soft glow | Makes the main action obvious; matches the new style |
| One font, Plus Jakarta Sans (was Poppins + Young Serif + Lato) | Cleaner and more modern; one font is easier to read and to maintain |
| All text at least 14 (some was 11 to 13) | Readability for older users |
| Tap targets at least 48 × 48 (buttons were 32 to 34 high, drop-downs 40) | Easier to tap, especially for older users |
| Bottom bar: chosen tab in a soft teal pill, rounded icons | Clearer which tab is open |
| Back arrow in a small white circle | Easier to see and to tap |
| Every risk colour has its word next to it ("Low / Moderate / High risk") | Colour-blind users don't need the colour |
| Short animations (200 to 400 ms), off when the phone asks for reduced motion | Gentle feedback without distraction; accessibility |

## Changes per screen

| Screen (figure) | What changed in the look | Why |
|---|---|---|
| Login (3.15) | Wave in the gradient; bold "Hello"; white pill fields with a teal border when focused; gradient LOG IN pill | New style; clearer focus |
| Create Account (3.16) | Waves in the gradient; Male/Female toggle 48 high with the chosen side in white and teal | New style; tap size |
| Forgot Password (3.17) | Bold heading instead of serif; gradient button; round back arrow | New style |
| Main (3.18) | Header in the gradient with a soft glow; action cards with the icon on a white tile; banners and info cards with rounded corners and darker colours; the page dots are a pill for the current page | New style; white text on the banners now passes 4.5:1 |
| Quick Prediction Input (3.19) | Rounded white boxes (56 high), bold numbers; rounded drop-down; gradient Check pill | New style; readability, tap size |
| Quick Prediction Result (3.20) | Each card shows the % in a small **ring gauge** in the risk colour and a **risk word chip**; the arrow points down when closed and up when open; Deep Check is a gradient pill | The % and its meaning can be read at a glance; the word helps colour-blind users |
| Deep-Check Input (3.21) | As Quick Input; "No, continue without it" is a teal-edged pill; teal (?) buttons | New style; the help is easier to see |
| Deep-Check Result (3.22) | A large **ring gauge** with the % inside **replaces the circle with a tick**; a risk word chip under it; frosted explanation card | Shows the % visually; same %, label and sentences |
| History (3.23) | Bold "History" title; frosted cards; teal round arrow | New style |
| Profile (3.24) | Teal ring with a soft glow around the initials; Edit Profile as a teal-edged pill; frosted menu cards with teal icons | New style |
| No mockup: My details, Medical history, Lifestyle check | Same page layout; answers as rounded rows or pill chips | Match the new style (UI_GUIDE §6.11) |
| No mockup: My Activity | Frosted cards; the latest % per disease now has its risk word under it | The colour keeps its word |
| No mockup: Settings, Privacy & Security, Health guides | Frosted cards, bold headings, teal icons; video box in the teal-to-indigo gradient | Match the new style |

## New widgets (plain words)

| Widget | File | What it does |
|---|---|---|
| `RiskRing` | `mobile/lib/widgets/risk_visuals.dart` | Draws a circle that fills up to the risk % in the risk colour, with the % written inside. It sweeps in once (400 ms), or is drawn full at once with reduced motion. |
| `RiskChip` | `mobile/lib/widgets/risk_visuals.dart` | A small white pill with the risk word ("High risk") in the risk colour. |
| `riskWord()` | `mobile/lib/widgets/risk_visuals.dart` | Turns the level into its words: low -> "Low risk". |
| `_GradientPages` | `mobile/lib/theme/app_theme.dart` | Puts the background gradient behind every page when it opens (one place, not in each screen). |
| `AppTheme.motion()` | `mobile/lib/theme/app_theme.dart` | Gives an animation time, or zero when the phone asks for reduced motion. |
| `AppTheme.cardDecoration()` | `mobile/lib/theme/app_theme.dart` | The frosted card look, shared by every card. |

Changed shared widgets: `ExpandableCard` gained `leading` (e.g. the ring) and `badge` (e.g. the
chip) and its arrow now turns; `InfoRow` gained `valueWord` (the word under a coloured value);
`AppBottomNav` now uses Flutter's `NavigationBar` (the pill behind the chosen tab).

## Touch feedback (follow-up, 2026-12-01)

**What changed:** only the FEEL when something is touched. The app works exactly as before:
same items in the same places, same text, same results. Every number below is in
`mobile/lib/theme/app_theme.dart`.

**Why:** cards and buttons that react to the finger feel "alive" and confirm the tap straight
away, which helps users who are unsure whether a tap worked (especially older users). It stays
calm and gentle because this is a medical app: small movements, one small overshoot at most, no
bouncing, and nothing moves by itself.

### Pressable: one widget for every tappable item

`Pressable` (`mobile/lib/widgets/pressable.dart`) wraps every tappable card, button and tile, so
the feel is the same everywhere. It has three states:

| State | When | What happens | Numbers |
|---|---|---|---|
| 1. Resting | nothing is happening | floats a little above the background | soft two-layer shadow: one wide and faint, one small and close; tinted with the dark text colour (cards) or teal (main buttons), never black |
| 2. Hover / focus | mouse over it (web, desktop), or reached with the Tab key | rises, and its shadow grows and gets softer; the Tab key also shows an indigo ring | rises 2.5 px in 180 ms (`easeOutCubic`); ring 2.5 px |
| 3. Pressed | finger or mouse held down | shrinks a little and its shadow tightens, as if pushed into the surface; a faint teal (or white) tint | buttons and small tiles to 96%, big cards to 98%, in 100 ms (`easeOut`) |
| Released | finger lifted | springs back to resting with one small overshoot, no wobble | 220 ms (`easeOutBack`) |

- **Why 100 ms for the press:** a press must feel instant. It is the one exception to the
  200 to 400 ms rule for animations.
- **Cancel:** if the finger slides off before letting go, or the list starts scrolling, nothing
  happens and the item springs back. Scrolling never vibrates.
- **Disabled** (e.g. a button while it is loading): no rise, no press, no vibration.
- **Only tappable things react.** Text, the ring gauge and the risk chip never move, so users are
  not misled into tapping them.
- **The ripple stays.** Flutter's tap ripple is kept; the press effect comes on top of it.
- **Tap targets stay at least 48 x 48.** A press starts on the full-size item; it shrinks only
  after the touch.
- **Smooth on phones.** Only position, size, shadow and colour change. The blur of the frosted
  cards is never animated, because that is slow on phones.

### Vibration (phones only)

| What is tapped | Vibration |
|---|---|
| Main buttons (`PrimaryButton`: LOG IN, Check, Deep Check, Save...) | `HapticFeedback.lightImpact()`: a light tap |
| Choosing an option: answer chips and rows, YES/NO cells, Male/Female, a drop-down item, a bottom-bar tab, opening or closing a result card | `HapticFeedback.selectionClick()`: a tiny click |
| Anything else, scrolling, typing | none |

Nothing is stronger than a light tap. The vibration uses the phone's own touch-vibration
setting, so a user who turned vibration off in the phone's settings feels nothing. On the web
it simply does nothing.

### Reduced motion

When the phone asks for reduced motion (Android: Settings > Accessibility > Remove animations;
Flutter reads it with `MediaQuery.disableAnimationsOf`), nothing moves or shrinks: no rise, no
press, no pop, no floating in. The shadow and the tint still change instantly, so a tap is still
confirmed. **Why:** moving things can make some users dizzy or distracted (WCAG 2.3.3), and
they asked the phone for stillness.

### Other touches

| Where | What | Numbers |
|---|---|---|
| Input boxes (text boxes, number boxes, drop-downs) | Do **not** shrink (the text must stay still while typing). While focused they rise a little and get a soft teal glow and edge. | rise 1.5 px, 180 ms |
| Bottom bar | The newly chosen tab's icon "pops": a little bigger, then back. Only when the tab really changes, not when a screen opens. | 118%, 250 ms |
| Screen opening (Main, Quick Result, History, Profile, Health guides) | The first cards fade in while drifting up, one after another. Only the first time the screen appears; long lists: only the first 3 cards. | 10 px, 280 ms each, 50 ms apart, all done by 380 ms |

### New and changed widgets (plain words)

| Widget | File | What it does |
|---|---|---|
| `Pressable` | `mobile/lib/widgets/pressable.dart` | The touch feedback above: float, rise, press, spring back, focus ring, vibration, reduced motion. |
| `FocusLift` | `mobile/lib/widgets/pressable.dart` | For input boxes: rises a little and tells the box to glow while it is focused. |
| `FloatIn` | `mobile/lib/widgets/float_in.dart` | Makes a card fade in and drift up when a screen first opens. Remembers (in the page's storage) that it has played, so it never plays again on scrolling or switching tabs. |
| `SecondaryButton` | `mobile/lib/widgets/secondary_button.dart` | The white pill with a teal edge ("No, continue without it", "Try again", "Edit Profile"), with the same feel as the main button but no glow and no vibration. |

Now using `Pressable`: `PrimaryButton`, `SecondaryButton`, the Main screen action cards, banners,
info cards and details banner, Profile menu rows, the result and saved-details card headers,
answer chips and rows, the YES/NO cells, the Male/Female toggle, History cards, Health guide
cards, Settings / Privacy / My Activity rows, the (?) help button and the back arrow. Plain text
links ("Forgot password?", "What do these results mean?", dialog buttons) keep Flutter's own
soft highlight: text that rises would look odd. The show/hide-password eye sits inside an input
box, so it does not move either.

Screenshots (resting, hover, pressed): `C:\Users\Nadzem Fahim (NAKA)\FYP\UI_refresh_screenshots\touch\`.

## Tests

All 83 tests pass and `flutter analyze` reports no issues: the 75 from the refresh plus 8 new
ones in `mobile/test/pressable_test.dart` for the touch feedback (a tap calls onTap exactly once;
a disabled item does nothing; held down it is smaller and full size again after release; sliding
the finger off cancels the tap; the mouse makes it rise; with reduced motion nothing shrinks or
moves; a main button gives a light vibration and a disabled one none; scrolling a list over a
card does not tap it, leave it pressed or vibrate).

In the style refresh, one test was changed:
`auth_flow_test.dart` "closed result card opens; Diabetes deep check uses its own form" now
scrolls to the Diabetes card before tapping it. The cards are taller (ring + risk word), so in
the test's small screen the closed card sat behind the bottom bar and the tap hit the bar.
No test checked an old colour.

No new packages: everything uses Flutter itself and `google_fonts`, which the app already had.
