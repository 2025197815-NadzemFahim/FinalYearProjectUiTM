// =============================================================================
// LIFESTYLE LINKS: the videos and web pages behind "How to lower your risk"
// (Quick and Deep-Check results), from assets/lifestyle_links.json.
//
//   LifestyleLink    one link: title, source, video or page, url
//   LifestyleLinks   the whole file: the "start simple" tip, the safety line,
//                    and the links for each risk factor (by its id: "bmi"...)
//
// Like the Health guides, the text lives in the JSON file, so links can be
// changed without touching Dart code.
// =============================================================================

class LifestyleLink {
  const LifestyleLink({
    required this.title,
    required this.source,
    required this.isVideo,
    required this.url,
  });

  final String title;  // "10 minute living room workout"
  final String source; // "British Heart Foundation"
  final bool isVideo;  // true = "video" (play icon), false = "page" (open icon)
  final String url;

  /// {"title": ..., "source": ..., "type": "video", "url": ...}
  factory LifestyleLink.fromJson(Map<String, dynamic> json) {
    return LifestyleLink(
      title: json['title'] as String,
      source: json['source'] as String? ?? '',
      isVideo: json['type'] == 'video',
      url: json['url'] as String,
    );
  }
}

class LifestyleLinks {
  const LifestyleLinks({
    required this.startSimpleText,
    required this.startSimpleLinks,
    required this.safety,
    required this.byFactor,
  });

  final String startSimpleText;               // "Start small: a 10-minute walk..."
  final List<LifestyleLink> startSimpleLinks; // the links under that tip
  final String safety;                        // "If your risk is high... see a doctor..."
  final Map<String, List<LifestyleLink>> byFactor; // risk-factor id -> its links

  /// The most links shown at once, so the list stays short and easy to read.
  static const maxLinks = 4;

  /// The whole of assets/lifestyle_links.json.
  factory LifestyleLinks.fromJson(Map<String, dynamic> json) {
    final start = json['start_simple'] as Map<String, dynamic>;
    final byFactorJson = json['by_factor'] as Map<String, dynamic>;
    return LifestyleLinks(
      startSimpleText: start['text'] as String,
      startSimpleLinks: _links(start['links']),
      safety: json['safety'] as String? ?? '',
      byFactor: {
        for (final entry in byFactorJson.entries) entry.key: _links(entry.value),
      },
    );
  }

  /// A JSON list of links -> LifestyleLink objects.
  static List<LifestyleLink> _links(Object? json) => [
        for (final l in json as List? ?? const []) LifestyleLink.fromJson(l as Map<String, dynamic>),
      ];

  /// The links for these risk factors, in the order of [factorIds] (the
  /// biggest effect first, as the API sends them). The same link (same url)
  /// is shown once, and at most [maxLinks]. Ids without links (age) are skipped.
  List<LifestyleLink> linksFor(List<String> factorIds) {
    final chosen = <LifestyleLink>[];
    final seenUrls = <String>{}; // a Set: remembers which urls are already chosen
    for (final id in factorIds) {
      for (final link in byFactor[id] ?? const <LifestyleLink>[]) {
        if (chosen.length >= maxLinks) {
          return chosen;
        }
        // add() on a Set returns false when the url was already there
        if (seenUrls.add(link.url)) {
          chosen.add(link);
        }
      }
    }
    return chosen;
  }
}
