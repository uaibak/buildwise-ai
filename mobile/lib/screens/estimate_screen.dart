import 'package:flutter/material.dart';

import '../app_state.dart';
import '../theme.dart';
import '../widgets.dart';

class ProjectInfo {
  final String id;
  final String name;

  const ProjectInfo({required this.id, required this.name});

  factory ProjectInfo.fromJson(Map<String, dynamic> json) =>
      ProjectInfo(id: json['id'] as String, name: json['name'] as String? ?? 'Project');
}

class EstimateScreen extends StatefulWidget {
  const EstimateScreen({super.key, required this.state});

  final AppState state;

  @override
  State<EstimateScreen> createState() => _EstimateScreenState();
}

class _EstimateScreenState extends State<EstimateScreen> {
  final _area = TextEditingController(text: '10');
  final _floors = TextEditingController(text: '2');
  final _region = TextEditingController(text: 'Lahore');
  final _projectName = TextEditingController();
  String _unit = 'marla';
  List<ProjectInfo> _projects = [];
  String? _projectId;
  Object? _error;
  Map<String, dynamic>? _result;
  String? _confirmationId;
  bool _busy = false;

  @override
  void initState() {
    super.initState();
    _loadProjects();
  }

  @override
  void dispose() {
    _area.dispose();
    _floors.dispose();
    _region.dispose();
    _projectName.dispose();
    super.dispose();
  }

  Future<void> _loadProjects() async {
    try {
      final data = (await widget.state.repo.client.get('/projects') as List?) ?? [];
      final items = data.whereType<Map<String, dynamic>>().map(ProjectInfo.fromJson).toList();
      if (mounted) {
        setState(() {
          _projects = items;
          if (_projectId == null && items.isNotEmpty) _projectId = items.first.id;
        });
      }
    } catch (e) {
      if (mounted) setState(() => _error = e);
    }
  }

  Future<void> _createProject() async {
    final name = _projectName.text.trim();
    if (name.isEmpty) return;
    setState(() => _busy = true);
    try {
      final data = await widget.state.repo.client.post('/projects', {
        'name': name, 'region': _region.text.trim(),
      }) as Map<String, dynamic>;
      _projectName.clear();
      await _loadProjects();
      if (mounted) setState(() => _projectId = data['id'] as String);
    } catch (e) {
      if (mounted) setState(() => _error = e);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Map<String, dynamic> get _args => {
        'area': double.tryParse(_area.text) ?? 0,
        'area_unit': _unit,
        'floors': int.tryParse(_floors.text) ?? 1,
        'region': _region.text.trim(),
        'currency': 'PKR',
        'project_id': _projectId,
      };

  Future<void> _run(String tool, {String? confirmationId}) async {
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final result = await widget.state.repo.callTool(tool, _args, confirmationId: confirmationId);
      setState(() {
        _result = result.data;
        _confirmationId = result.confirmationId;
        if (_confirmationId != null) {
          _showConfirmation(_confirmationId!);
        }
      });
    } catch (e) {
      if (mounted) setState(() => _error = e);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  void _showConfirmation(String confirmationId) {
    showModalBottomSheet(
      context: context,
      isScrollControlled: true,
      shape: const RoundedRectangleBorder(
        borderRadius: BorderRadius.vertical(top: Radius.circular(20)),
      ),
      builder: (context) => Padding(
        padding: const EdgeInsets.all(24),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            const Text('Save this BOQ?', style: TextStyle(fontSize: 18, fontWeight: FontWeight.w700)),
            const SizedBox(height: 8),
            const Text(
              'Generating a saved BOQ changes your project data. Confirm to persist it; '
              'prices not verified in your region will be shown as unavailable, never invented.',
              style: TextStyle(fontSize: 14, color: AppTheme.muted),
            ),
            const SizedBox(height: 20),
            Row(
              children: [
                Expanded(
                  child: OutlinedButton(
                    onPressed: () => Navigator.pop(context),
                    child: const Text('Cancel'),
                  ),
                ),
                const SizedBox(width: 12),
                Expanded(
                  child: FilledButton(
                    onPressed: () {
                      Navigator.pop(context);
                      _run('generate_boq', confirmationId: confirmationId);
                    },
                    child: const Text('Confirm & save'),
                  ),
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) => RefreshIndicator(
        onRefresh: _loadProjects,
        child: ListView(
          padding: const EdgeInsets.all(16),
          children: [
            const Text('New estimate', style: TextStyle(fontSize: 22, fontWeight: FontWeight.w800, color: AppTheme.ink)),
            const SizedBox(height: 4),
            const Text('Deterministic quantities and BOQ, calculated on BuildWise servers.',
                style: TextStyle(fontSize: 13, color: AppTheme.muted)),
            const SizedBox(height: 16),
            ErrorBanner(error: _error, onRetry: () => setState(() => _error = null)),
            if (_error != null) const SizedBox(height: 12),
            SectionCard(
              title: 'Project details',
              child: Column(
                children: [
                  if (_projects.isNotEmpty)
                    DropdownButtonFormField<String>(
                      initialValue: _projectId,
                      decoration: const InputDecoration(labelText: 'Project'),
                      items: _projects
                          .map((p) => DropdownMenuItem(value: p.id, child: Text(p.name)))
                          .toList(),
                      onChanged: (v) => setState(() => _projectId = v),
                    )
                  else ...[
                    TextField(
                      controller: _projectName,
                      decoration: const InputDecoration(labelText: 'New project name'),
                    ),
                    const SizedBox(height: 8),
                    Align(
                      alignment: Alignment.centerRight,
                      child: TextButton.icon(
                        onPressed: _busy ? null : _createProject,
                        icon: const Icon(Icons.add, size: 18),
                        label: const Text('Create project'),
                      ),
                    ),
                  ],
                  const SizedBox(height: 12),
                  Row(
                    children: [
                      Expanded(
                        child: TextField(
                          controller: _area,
                          keyboardType: TextInputType.number,
                          decoration: const InputDecoration(labelText: 'Area'),
                        ),
                      ),
                      const SizedBox(width: 10),
                      Expanded(
                        child: DropdownButtonFormField<String>(
                          initialValue: _unit,
                          decoration: const InputDecoration(labelText: 'Unit'),
                          items: const [
                            DropdownMenuItem(value: 'marla', child: Text('Marla')),
                            DropdownMenuItem(value: 'kanal', child: Text('Kanal')),
                            DropdownMenuItem(value: 'sq_ft', child: Text('Sq ft')),
                            DropdownMenuItem(value: 'sq_m', child: Text('Sq m')),
                          ],
                          onChanged: (v) => setState(() => _unit = v ?? 'marla'),
                        ),
                      ),
                    ],
                  ),
                  const SizedBox(height: 12),
                  Row(
                    children: [
                      Expanded(
                        child: TextField(
                          controller: _floors,
                          keyboardType: TextInputType.number,
                          decoration: const InputDecoration(labelText: 'Floors'),
                        ),
                      ),
                      const SizedBox(width: 10),
                      Expanded(
                        child: TextField(
                          controller: _region,
                          decoration: const InputDecoration(labelText: 'Region'),
                        ),
                      ),
                    ],
                  ),
                  const SizedBox(height: 16),
                  Row(
                    children: [
                      Expanded(
                        child: OutlinedButton(
                          onPressed: _busy ? null : () => _run('calculate_construction_quantities'),
                          child: const Text('Quantities'),
                        ),
                      ),
                      const SizedBox(width: 10),
                      Expanded(
                        child: FilledButton(
                          onPressed: _busy || _projectId == null ? null : () => _run('generate_boq'),
                          child: const Text('Generate BOQ'),
                        ),
                      ),
                    ],
                  ),
                ],
              ),
            ),
            const SizedBox(height: 16),
            if (_result != null) _ResultView(result: _result!),
            const SizedBox(height: 16),
            const DisclaimerNote(),
          ],
        ),
      );
}

class _ResultView extends StatelessWidget {
  const _ResultView({required this.result});

  final Map<String, dynamic> result;

  @override
  Widget build(BuildContext context) {
    final totals = result['totals'] as Map<String, dynamic>?;
    final lines = (result['lines'] as List?) ?? [];
    final pricingComplete = totals?['pricing_complete'] as bool?;
    final unavailable = (totals?['unavailable_items'] as List?) ?? const [];
    final stale = (totals?['stale_items'] as List?) ?? const [];

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Row(
          children: [
            const Text('Results', style: TextStyle(fontSize: 17, fontWeight: FontWeight.w700)),
            const Spacer(),
            const ClassificationBadge(classification: 'PRELIMINARY'),
          ],
        ),
        const SizedBox(height: 10),
        if (result.containsKey('total_covered_area_sq_ft')) ...[
          SectionCard(
            title: 'Covered area',
            child: Text('${result['total_covered_area_sq_ft']} sq ft',
                style: const TextStyle(fontSize: 22, fontWeight: FontWeight.bold)),
          ),
          const SizedBox(height: 12),
        ],
        if (totals != null) ...[
          SectionCard(
            title: 'Totals (PKR)',
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                _Row('Direct cost', totals['direct_cost']),
                _Row('Overhead', totals['overhead']),
                _Row('Grand total', totals['grand_total'], bold: true),
                const SizedBox(height: 8),
                Text(
                  pricingComplete == true
                      ? 'All verified material prices found.'
                      : 'Some material prices are unavailable or stale — no prices were fabricated.',
                  style: TextStyle(fontSize: 12, color: pricingComplete == true ? Colors.green.shade800 : Colors.amber.shade900),
                ),
                if (unavailable.isNotEmpty)
                  Text('Unavailable: ${unavailable.join(', ')}', style: const TextStyle(fontSize: 12, color: AppTheme.muted)),
                if (stale.isNotEmpty)
                  Text('Stale: ${stale.join(', ')}', style: const TextStyle(fontSize: 12, color: AppTheme.muted)),
              ],
            ),
          ),
          const SizedBox(height: 12),
        ],
        if (lines.isNotEmpty)
          SectionCard(
            title: 'Quantity breakdown (${lines.length})',
            child: Column(
              children: lines.take(20).map((raw) {
                final line = (raw as Map<String, dynamic>?) ?? {};
                return Padding(
                  padding: const EdgeInsets.symmetric(vertical: 5),
                  child: Row(
                    children: [
                      Expanded(child: Text('${line['key'] ?? ''}', style: const TextStyle(fontSize: 13))),
                      Text('${line['quantity'] ?? ''} ${line['unit'] ?? ''}',
                          style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w600)),
                    ],
                  ),
                );
              }).toList(),
            ),
          ),
      ],
    );
  }
}

class _Row extends StatelessWidget {
  const _Row(this.label, this.value, {this.bold = false});

  final String label;
  final dynamic value;
  final bool bold;

  @override
  Widget build(BuildContext context) => Padding(
        padding: const EdgeInsets.symmetric(vertical: 4),
        child: Row(
          children: [
            Expanded(child: Text(label, style: TextStyle(fontWeight: bold ? FontWeight.w700 : FontWeight.normal))),
            Text('${value ?? '—'}', style: TextStyle(fontWeight: bold ? FontWeight.w800 : FontWeight.w600)),
          ],
        ),
      );
}
