// =============================================================================
// TUTORIAL SERVICE: loads the Health guides from assets/tutorials.json, and
// the "How to lower your risk" links from assets/lifestyle_links.json.
//
// The file is part of the app (an "asset", listed in pubspec.yaml), so it works
// offline. It is read once, the first time a guide is needed, and then kept.
//
//   topics()        all guides, in the order of the file
//   topic('id')     one guide, or null if there is no guide with that id
//   lifestyleLinks() the videos and pages for each risk factor
// =============================================================================
import 'dart:convert';

import 'package:flutter/services.dart';

import '../models/lifestyle_links.dart';
import '../models/tutorial.dart';

class TutorialService {
  /// [bundle]: where to read the file from. Leave it out (the app's own assets);
  /// tests can pass a different one.
  TutorialService({AssetBundle? bundle}) : _bundle = bundle ?? rootBundle;

  static const assetPath = 'assets/tutorials.json';
  static const linksPath = 'assets/lifestyle_links.json';

  final AssetBundle _bundle;
  Future<List<TutorialTopic>>? _topics; // the loaded guides (null = not loaded yet)
  Future<LifestyleLinks>? _links;       // the loaded links (null = not loaded yet)

  /// The "How to lower your risk" links, read once like the guides.
  Future<LifestyleLinks> lifestyleLinks() => _links ??= _loadLinks();

  /// Read assets/lifestyle_links.json.
  Future<LifestyleLinks> _loadLinks() async {
    try {
      final text = await _bundle.loadString(linksPath);
      return LifestyleLinks.fromJson(jsonDecode(text) as Map<String, dynamic>);
    } catch (e) {
      _links = null; // forget the failure, so the next screen tries again
      rethrow;
    }
  }

  /// All guides. "??=" = only load the first time; later calls reuse the result.
  Future<List<TutorialTopic>> topics() => _topics ??= _load();

  /// The guide with this [id], e.g. 'blood-pressure' (null if there is none).
  Future<TutorialTopic?> topic(String id) async {
    final all = await topics();
    for (final t in all) {
      if (t.id == id) {
        return t;
      }
    }
    return null;
  }

  /// Read the file and turn each entry of its "topics" list into a TutorialTopic.
  Future<List<TutorialTopic>> _load() async {
    try {
      final text = await _bundle.loadString(assetPath);
      final json = jsonDecode(text) as Map<String, dynamic>;
      final topicList = json['topics'] as List;
      return [
        for (final t in topicList) TutorialTopic.fromJson(t as Map<String, dynamic>),
      ];
    } catch (e) {
      _topics = null; // forget the failure, so "Try again" really tries again
      rethrow;
    }
  }
}
