import 'package:flutter/material.dart';

import '../app_state.dart';
import '../theme.dart';
import '../widgets.dart';

class ChatEntry {
  final String role;
  String content;
  bool streaming;
  String? confirmationId;

  ChatEntry({required this.role, this.content = '', this.streaming = false, this.confirmationId});
}

class AssistantScreen extends StatefulWidget {
  const AssistantScreen({super.key, required this.state});

  final AppState state;

  @override
  State<AssistantScreen> createState() => _AssistantScreenState();
}

class _AssistantScreenState extends State<AssistantScreen> {
  final _controller = TextEditingController();
  final _entries = <ChatEntry>[];
  Object? _error;
  bool _sending = false;

  static const _suggestions = [
    'What materials do I need for a 10 marla 2-floor house in Lahore?',
    'Explain how a BOQ is structured for a residential project.',
    'How are Pakistani units marla and kanal converted?',
  ];

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  Future<void> _send([String? preset]) async {
    final text = (preset ?? _controller.text).trim();
    if (text.isEmpty || _sending) return;
    _controller.clear();
    setState(() {
      _error = null;
      _sending = true;
      _entries.add(ChatEntry(role: 'user', content: text));
      _entries.add(ChatEntry(role: 'assistant', streaming: true));
    });

    final index = _entries.length - 1;
    try {
      await for (final event in widget.state.repo.streamAsk(text)) {
        if (event.textDelta != null) {
          setState(() => _entries[index].content += event.textDelta!);
        } else if (event.confirmationId != null) {
          setState(() {
            _entries[index].streaming = false;
            _entries[index].confirmationId = event.confirmationId;
          });
        }
      }
      setState(() => _entries[index].streaming = false);
    } catch (e) {
      setState(() {
        _entries.removeAt(index);
        _error = e;
      });
    } finally {
      if (mounted) setState(() => _sending = false);
    }
  }

  Future<void> _confirm(String confirmationId) async {
    setState(() => _error = null);
    try {
      final response = await widget.state.repo.confirmAI(confirmationId);
      setState(() {
        _entries.add(ChatEntry(role: 'assistant', content: response.content));
      });
      await widget.state.refreshSummary();
    } catch (e) {
      setState(() => _error = e);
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
            const Text('Confirm this change', style: TextStyle(fontSize: 18, fontWeight: FontWeight.w700)),
            const SizedBox(height: 8),
            const Text(
              'BuildWise will only update the project BOQ or quotation after you confirm. '
              'Nothing is changed yet.',
              style: TextStyle(fontSize: 14, color: AppTheme.muted),
            ),
            const SizedBox(height: 12),
            SelectableText('Confirmation: $confirmationId', style: const TextStyle(fontSize: 12)),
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
                      _confirm(confirmationId);
                    },
                    child: const Text('Confirm & apply'),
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
  Widget build(BuildContext context) => Column(
        children: [
          Padding(
            padding: const EdgeInsets.fromLTRB(16, 10, 16, 6),
            child: Row(
              children: [
                const Text('Ask BuildWise', style: TextStyle(fontSize: 18, fontWeight: FontWeight.w700)),
                const Spacer(),
                const ClassificationBadge(classification: 'PRELIMINARY'),
              ],
            ),
          ),
          Padding(
            padding: const EdgeInsets.symmetric(horizontal: 16),
            child: Text(
              'Mode: ${widget.state.prefs?.mode ?? "MANAGED"}'
              '${widget.state.prefs?.mode == "BYOAI" ? " · context sent to your provider" : ""}',
              style: const TextStyle(fontSize: 11, color: AppTheme.muted),
            ),
          ),
          Expanded(
            child: ListView(
              padding: const EdgeInsets.all(16),
              children: [
                if (_entries.isEmpty) ...[
                  const Text('Try asking:', style: TextStyle(fontSize: 13, color: AppTheme.muted)),
                  const SizedBox(height: 8),
                  ..._suggestions.map(
                    (s) => Padding(
                      padding: const EdgeInsets.only(bottom: 8),
                      child: ActionChip(
                        label: Text(s, style: const TextStyle(fontSize: 12)),
                        onPressed: () => _send(s),
                      ),
                    ),
                  ),
                  const SizedBox(height: 12),
                  const DisclaimerNote(),
                ],
                ..._entries.map((e) => _Bubble(entry: e, onConfirm: _showConfirmation)),
                ErrorBanner(error: _error, onRetry: () => setState(() => _error = null)),
              ],
            ),
          ),
          const Divider(height: 1),
          Padding(
            padding: const EdgeInsets.fromLTRB(12, 8, 12, 12),
            child: SafeArea(
              child: Row(
                children: [
                  Expanded(
                    child: TextField(
                      controller: _controller,
                      decoration: const InputDecoration(hintText: 'Ask about materials, BOQs, estimates…'),
                      textInputAction: TextInputAction.send,
                      onSubmitted: (_) => _send(),
                    ),
                  ),
                  const SizedBox(width: 8),
                  IconButton.filled(
                    onPressed: _sending ? null : () => _send(),
                    icon: _sending
                        ? const SizedBox(
                            height: 18,
                            width: 18,
                            child: CircularProgressIndicator(strokeWidth: 2, color: Colors.white),
                          )
                        : const Icon(Icons.send_rounded),
                  ),
                ],
              ),
            ),
          ),
        ],
      );
}

class _Bubble extends StatelessWidget {
  const _Bubble({required this.entry, required this.onConfirm});

  final ChatEntry entry;
  final void Function(String) onConfirm;

  @override
  Widget build(BuildContext context) {
    final isUser = entry.role == 'user';
    return Align(
      alignment: isUser ? Alignment.centerRight : Alignment.centerLeft,
      child: Container(
        margin: const EdgeInsets.only(bottom: 12),
        padding: const EdgeInsets.all(14),
        constraints: BoxConstraints(maxWidth: MediaQuery.of(context).size.width * 0.85),
        decoration: BoxDecoration(
          color: isUser ? AppTheme.primary : Colors.white,
          borderRadius: BorderRadius.circular(16),
          border: isUser ? null : Border.all(color: const Color(0xFFE2E8F0)),
        ),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              entry.content + (entry.streaming ? '▌' : ''),
              style: TextStyle(fontSize: 14, height: 1.45, color: isUser ? Colors.white : AppTheme.ink),
            ),
            if (!isUser && !entry.streaming && entry.content.isNotEmpty) ...[
              const SizedBox(height: 10),
              const ClassificationBadge(classification: 'PRELIMINARY'),
              const SizedBox(height: 6),
              const Text(
                'AI estimates are preliminary, not certified engineering assessments.',
                style: TextStyle(fontSize: 11, color: AppTheme.muted),
              ),
            ],
            if (entry.confirmationId != null) ...[
              const SizedBox(height: 10),
              FilledButton.tonal(
                onPressed: () => onConfirm(entry.confirmationId!),
                child: const Text('Review & confirm change'),
              ),
            ],
          ],
        ),
      ),
    );
  }
}
