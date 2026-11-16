// Opening one Health guide by its id (assets/tutorials.json), from anywhere:
// the (?) icons next to form fields, the banners and cards on Main.
//
//   openGuide(context, services, Guides.bloodPressure);
import 'package:flutter/material.dart';

import '../screens/guide_screen.dart';
import '../services/app_services.dart';

export '../models/tutorial.dart' show Guides; // so callers get the ids with openGuide

/// Open the guide with this [id] on top of the current screen.
Future<void> openGuide(BuildContext context, AppServices services, String id) async {
  final topic = await services.tutorials.topic(id);
  // The screen closed while the guides were loading: nothing to open it on
  if (!context.mounted) {
    return;
  }

  // No guide with that id: say so in a small message at the bottom
  if (topic == null) {
    final messenger = ScaffoldMessenger.of(context);
    messenger.hideCurrentSnackBar();
    messenger.showSnackBar(const SnackBar(content: Text('This guide is not available.')));
    return;
  }

  await Navigator.of(context).push(MaterialPageRoute(builder: (_) => GuideScreen(topic: topic)));
}
