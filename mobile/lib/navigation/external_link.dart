// Opening a web page or a YouTube video OUTSIDE the app (the phone's browser or
// the YouTube app), with the url_launcher package. Used by the "How to lower
// your risk" links and the videos in the Health guides.
import 'package:flutter/material.dart';
import 'package:url_launcher/url_launcher.dart';

/// Opens [url] in another app. If that is not possible (no browser, no
/// internet...), a short message says so instead of nothing happening.
Future<void> openExternalLink(BuildContext context, String url) async {
  // Remember the message bar now: after the "await" the screen may be gone.
  final messenger = ScaffoldMessenger.of(context);

  bool opened;
  try {
    // externalApplication = open it in the browser / YouTube app, not inside ours
    opened = await launchUrl(Uri.parse(url), mode: LaunchMode.externalApplication);
  } catch (e) {
    opened = false; // e.g. no app on the phone can open links
  }

  if (!opened) {
    messenger.showSnackBar(
      const SnackBar(content: Text('Could not open the link. Please try again later.')),
    );
  }
}
