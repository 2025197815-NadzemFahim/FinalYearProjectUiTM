// "How to lower your risk": videos and pages for the risk factors a person
// has (assets/lifestyle_links.json, models/lifestyle_links.dart).
//
//   How to lower your risk                    <- the heading, only on Deep Result
//   [ Start small: a 10-minute walk ... ]     <- only on Quick Result
//   (>) 10 minute living room workout          <- one tile per link (at most 4)
//       British Heart Foundation
//   (^) High blood pressure
//       NHS
//   If your risk is high ... see a doctor ...   <- the safety line
//
// Tapping a tile opens the link in the browser or the YouTube app.
// When there is nothing to show (e.g. the only risk factor is age), the whole
// section is hidden, heading included, so no empty heading is left behind.
import 'package:flutter/material.dart';

import '../models/lifestyle_links.dart';
import '../navigation/external_link.dart';
import '../services/tutorial_service.dart';
import '../theme/app_theme.dart';
import 'pressable.dart';

class LowerYourRiskSection extends StatelessWidget {
  const LowerYourRiskSection({
    super.key,
    required this.guides,
    required this.factorIds,
    this.showStartSimple = false,
    this.title,
  });

  final TutorialService guides;  // reads assets/lifestyle_links.json
  final List<String> factorIds;  // the risk factors, biggest effect first ("bmi", "high_bp"...)
  final bool showStartSimple;    // true = the "Start small" tip on top (Quick Result)
  final String? title;           // a heading drawn above the links (Deep Result); null = none

  @override
  Widget build(BuildContext context) {
    // FutureBuilder: draws nothing until the file is read, then the links.
    return FutureBuilder<LifestyleLinks>(
      future: guides.lifestyleLinks(),
      builder: (context, snapshot) {
        final links = snapshot.data;
        if (links == null) {
          return const SizedBox.shrink(); // still reading, or the file is missing
        }

        final chosen = links.linksFor(factorIds); // no duplicates, at most 4
        if (chosen.isEmpty && !showStartSimple) {
          return const SizedBox.shrink(); // e.g. only "Age": nothing to change
        }

        final heading = title;
        return Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            // the heading is part of the section, so it is hidden together with it
            if (heading != null) ...[
              const SizedBox(height: 10),
              Text(heading, style: AppFonts.heading(size: 16)),
              const SizedBox(height: 10),
            ],
            if (showStartSimple) ...[
              _StartSimple(links: links),
              const SizedBox(height: 12),
            ],
            for (var i = 0; i < chosen.length; i++) ...[
              _LinkTile(key: Key('lifestyleLink-$i'), link: chosen[i]),
              const SizedBox(height: 8),
            ],
            const SizedBox(height: 4),
            Text(links.safety, style: AppFonts.body(size: 14, color: AppColors.hint)),
          ],
        );
      },
    );
  }
}

/// The "Start small" tip with its own two links, on a soft mint card.
class _StartSimple extends StatelessWidget {
  const _StartSimple({required this.links});
  final LifestyleLinks links;

  @override
  Widget build(BuildContext context) {
    return Container(
      key: const Key('startSimple'),
      padding: const EdgeInsets.all(14),
      decoration: BoxDecoration(
        color: AppColors.mintCard,
        borderRadius: BorderRadius.circular(AppTheme.radiusSmall),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(links.startSimpleText, style: AppFonts.body(size: 15, weight: FontWeight.w600)),
          const SizedBox(height: 10),
          for (var i = 0; i < links.startSimpleLinks.length; i++) ...[
            _LinkTile(key: Key('startLink-$i'), link: links.startSimpleLinks[i]),
            if (i < links.startSimpleLinks.length - 1) const SizedBox(height: 8),
          ],
        ],
      ),
    );
  }
}

/// One link: a play icon (video) or an "open" icon (web page), the title and
/// who made it. It floats and presses like every other tappable item.
class _LinkTile extends StatelessWidget {
  const _LinkTile({super.key, required this.link});
  final LifestyleLink link;

  @override
  Widget build(BuildContext context) {
    return Pressable(
      onTap: () => openExternalLink(context, link.url),
      decoration: const BoxDecoration(color: AppColors.field),
      borderRadius: AppTheme.radiusSmall,
      shadows: AppTheme.tileShadows,
      pressScale: AppTheme.pressScaleSmall,
      child: Padding(
        padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
        child: Row(
          children: [
            Icon(link.isVideo ? Icons.play_circle : Icons.open_in_new,
                color: AppColors.primary, size: link.isVideo ? 30 : 24),
            const SizedBox(width: 12),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(link.title, style: AppFonts.body(size: 15, weight: FontWeight.w600)),
                  Text(link.source, style: AppFonts.body(size: 14, color: AppColors.hint)),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }
}
