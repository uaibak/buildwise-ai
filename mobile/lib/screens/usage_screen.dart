import 'package:flutter/material.dart';

import '../app_state.dart';
import '../models/models.dart';
import '../widgets.dart';

class UsageScreen extends StatefulWidget {
  const UsageScreen({super.key, required this.state});

  final AppState state;

  @override
  State<UsageScreen> createState() => _UsageScreenState();
}

class _UsageScreenState extends State<UsageScreen> {
  List<UsageRow> _rows = [];
  Object? _error;
  bool _loading = true;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final rows = await widget.state.repo.usage();
      await widget.state.refreshSummary();
      if (mounted) setState(() => _rows = rows);
    } catch (e) {
      if (mounted) setState(() => _error = e);
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  @override
  Widget build(BuildContext context) => RefreshIndicator(
        onRefresh: _load,
        child: ListView(
          padding: const EdgeInsets.all(16),
          children: [
            const Text('Usage & credits', style: TextStyle(fontSize: 22, fontWeight: FontWeight.w800)),
            const SizedBox(height: 16),
            SectionCard(
              title: 'BuildWise-Managed AI credits',
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text('\$${widget.state.quota?.remainingUsd ?? "—"} remaining',
                      style: const TextStyle(fontSize: 26, fontWeight: FontWeight.w800, color: Color(0xFF4F46E5))),
                  const SizedBox(height: 8),
                  LinearProgressIndicator(value: (widget.state.quota?.usedPercent ?? 0) / 100),
                  const SizedBox(height: 8),
                  Text(
                    'Used \$${widget.state.quota?.usedUsd ?? "0"} of \$${widget.state.quota?.limitUsd ?? "0"} · '
                    '${widget.state.quota?.tokensRemaining ?? 0} tokens remaining',
                    style: const TextStyle(fontSize: 12, color: Color(0xFF64748B)),
                  ),
                ],
              ),
            ),
            const SizedBox(height: 16),
            ErrorBanner(error: _error, onRetry: _load),
            if (_loading) const LoadingIndicator(),
            SectionCard(
              title: 'Usage history',
              child: _rows.isEmpty
                  ? const Text('No AI usage recorded yet.', style: TextStyle(fontSize: 13, color: Color(0xFF64748B)))
                  : Column(
                      children: _rows.map(
                        (r) => ListTile(
                          dense: true,
                          contentPadding: EdgeInsets.zero,
                          title: Text('${r.provider} / ${r.model}'),
                          subtitle: Text('${r.mode} · ${r.totalTokens} tokens'),
                          trailing: Text('\$${r.estimatedCostUsd}',
                              style: const TextStyle(fontWeight: FontWeight.w700)),
                        ),
                      ).toList(),
                    ),
            ),
          ],
        ),
      );
}
