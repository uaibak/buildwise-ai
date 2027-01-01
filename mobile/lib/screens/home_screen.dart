import 'package:flutter/material.dart';

import '../app_state.dart';
import '../theme.dart';
import '../widgets.dart';

class HomeScreen extends StatelessWidget {
  const HomeScreen({super.key, required this.state, required this.onNavigate});

  final AppState state;
  final void Function(int index) onNavigate;

  @override
  Widget build(BuildContext context) => RefreshIndicator(
        onRefresh: state.refreshSummary,
        child: ListView(
          padding: const EdgeInsets.all(16),
          children: [
            const Text('Good to see you', style: TextStyle(fontSize: 22, fontWeight: FontWeight.w800, color: AppTheme.ink)),
            const SizedBox(height: 4),
            const Text('What are we building today?', style: TextStyle(fontSize: 14, color: AppTheme.muted)),
            const SizedBox(height: 18),
            Card(
              color: AppTheme.primary,
              elevation: 0,
              shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(18)),
              child: Padding(
                padding: const EdgeInsets.all(20),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    const Text('BuildWise AI credits', style: TextStyle(color: Colors.white70, fontSize: 13)),
                    const SizedBox(height: 6),
                    Text(
                      '\$${state.quota?.remainingUsd ?? "—"}',
                      style: const TextStyle(color: Colors.white, fontSize: 34, fontWeight: FontWeight.w800),
                    ),
                    const SizedBox(height: 10),
                    ClipRRect(
                      borderRadius: BorderRadius.circular(6),
                      child: LinearProgressIndicator(
                        value: (state.quota?.usedPercent ?? 0) / 100,
                        backgroundColor: Colors.white24,
                        color: Colors.white,
                        minHeight: 7,
                      ),
                    ),
                    const SizedBox(height: 8),
                    Text(
                      'AI mode: ${state.prefs?.mode ?? "MANAGED"}  ·  Used \$${state.quota?.usedUsd ?? "0"} of \$${state.quota?.limitUsd ?? "0"}',
                      style: TextStyle(color: Colors.white.withValues(alpha: 0.8), fontSize: 12),
                    ),
                  ],
                ),
              ),
            ),
            const SizedBox(height: 18),
            GridView.count(
              shrinkWrap: true,
              physics: const NeverScrollableScrollPhysics(),
              crossAxisCount: 2,
              mainAxisSpacing: 12,
              crossAxisSpacing: 12,
              childAspectRatio: 1.15,
              children: [
                _ActionTile(
                  icon: Icons.chat_bubble_outline,
                  title: 'Ask BuildWise',
                  subtitle: 'Materials, BOQs & advice',
                  onTap: () => onNavigate(1),
                ),
                _ActionTile(
                  icon: Icons.calculate_outlined,
                  title: 'New estimate',
                  subtitle: 'Quantities & BOQ',
                  onTap: () => onNavigate(2),
                ),
                _ActionTile(
                  icon: Icons.inventory_2_outlined,
                  title: 'Materials',
                  subtitle: 'Catalogue & pricing',
                  onTap: () => onNavigate(4),
                ),
                _ActionTile(
                  icon: Icons.bar_chart_outlined,
                  title: 'My usage',
                  subtitle: 'Credits & history',
                  onTap: () => onNavigate(3),
                ),
              ],
            ),
            const SizedBox(height: 16),
            const DisclaimerNote(),
          ],
        ),
      );
}

class _ActionTile extends StatelessWidget {
  const _ActionTile({
    required this.icon,
    required this.title,
    required this.subtitle,
    required this.onTap,
  });

  final IconData icon;
  final String title;
  final String subtitle;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) => InkWell(
        onTap: onTap,
        borderRadius: BorderRadius.circular(16),
        child: Container(
          padding: const EdgeInsets.all(16),
          decoration: BoxDecoration(
            color: Colors.white,
            borderRadius: BorderRadius.circular(16),
            border: Border.all(color: const Color(0xFFE2E8F0)),
          ),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            mainAxisAlignment: MainAxisAlignment.spaceBetween,
            children: [
              Icon(icon, color: AppTheme.primary, size: 28),
              Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(title, style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 15, color: AppTheme.ink)),
                  const SizedBox(height: 2),
                  Text(subtitle, style: const TextStyle(fontSize: 11, color: AppTheme.muted)),
                ],
              ),
            ],
          ),
        ),
      );
}
