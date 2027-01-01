import 'package:flutter/material.dart';

import '../app_state.dart';
import '../services/repository.dart';
import '../theme.dart';
import '../widgets.dart';

class CatalogueScreen extends StatefulWidget {
  const CatalogueScreen({super.key, required this.state});

  final AppState state;

  @override
  State<CatalogueScreen> createState() => _CatalogueScreenState();
}

class _CatalogueScreenState extends State<CatalogueScreen> {
  CatalogueSearch? _data;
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
      final data = await widget.state.repo.catalogue();
      if (mounted) setState(() => _data = data);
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
            const Text('Materials', style: TextStyle(fontSize: 22, fontWeight: FontWeight.w800, color: AppTheme.ink)),
            const SizedBox(height: 4),
            const Text('Your organization catalogue. Verified regional prices are used in BOQs.',
                style: TextStyle(fontSize: 13, color: AppTheme.muted)),
            const SizedBox(height: 16),
            if (_loading) const LoadingIndicator(),
            ErrorBanner(error: _error, onRetry: _load),
            if (_data != null) ...[
              Text('${_data!.count} materials', style: const TextStyle(fontSize: 13, color: AppTheme.muted)),
              const SizedBox(height: 10),
              if (_data!.items.isEmpty)
                const Card(
                  child: Padding(
                    padding: EdgeInsets.all(20),
                    child: Text('No materials in the catalogue yet.'),
                  ),
                )
              else
                ..._data!.items.map(
                  (item) => Card(
                    color: Colors.white,
                    elevation: 0,
                    shape: RoundedRectangleBorder(
                      borderRadius: BorderRadius.circular(12),
                      side: const BorderSide(color: Color(0xFFE2E8F0)),
                    ),
                    child: ListTile(
                      leading: const Icon(Icons.category_outlined, color: AppTheme.primary),
                      title: Text(item.name, style: const TextStyle(fontWeight: FontWeight.w600)),
                      subtitle: Text('${item.category} · ${item.unit}${item.brand.isNotEmpty ? ' · ${item.brand}' : ''}'),
                    ),
                  ),
                ),
            ],
          ],
        ),
      );
}
