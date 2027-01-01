import 'package:flutter/material.dart';

import 'config.dart';
import 'services/api_client.dart';
import 'theme.dart';

class ClassificationBadge extends StatelessWidget {
  final String classification;

  const ClassificationBadge({super.key, required this.classification});

  @override
  Widget build(BuildContext context) {
    final color = classification == 'PROFESSIONALLY_REVIEWED'
        ? Colors.green
        : classification == 'DETAILED'
            ? Colors.blue
            : Colors.amber;
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
      decoration: BoxDecoration(
        color: color.withValues(alpha: 0.12),
        borderRadius: BorderRadius.circular(999),
        border: Border.all(color: color.withValues(alpha: 0.4)),
      ),
      child: Text(
        classification.replaceAll('_', ' '),
        style: TextStyle(fontSize: 11, fontWeight: FontWeight.w700, color: color.shade800),
      ),
    );
  }
}

class DisclaimerNote extends StatelessWidget {
  const DisclaimerNote({super.key});

  @override
  Widget build(BuildContext context) => Container(
        padding: const EdgeInsets.all(12),
        decoration: BoxDecoration(
          color: Colors.amber.shade50,
          borderRadius: BorderRadius.circular(10),
          border: Border.all(color: Colors.amber.shade200),
        ),
        child: Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Icon(Icons.info_outline, size: 18, color: Colors.amber.shade900),
            const SizedBox(width: 8),
            const Expanded(
              child: Text(
                AppConfig.disclaimer,
                style: TextStyle(fontSize: 12, color: Color(0xFF78350F), height: 1.4),
              ),
            ),
          ],
        ),
      );
}

class ErrorBanner extends StatelessWidget {
  final Object? error;
  final VoidCallback? onRetry;

  const ErrorBanner({super.key, this.error, this.onRetry});

  @override
  Widget build(BuildContext context) {
    if (error == null) return const SizedBox.shrink();
    final ApiException? apiError = error is ApiException ? error as ApiException : null;
    final title = apiError?.code.replaceAll('_', ' ') ?? 'Something went wrong';
    final message = apiError?.message ?? error.toString();
    final recovery = apiError?.recovery ?? 'Please try again.';
    return Container(
      width: double.infinity,
      padding: const EdgeInsets.all(14),
      decoration: BoxDecoration(
        color: Colors.red.shade50,
        borderRadius: BorderRadius.circular(12),
        border: Border.all(color: Colors.red.shade200),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(title, style: TextStyle(fontWeight: FontWeight.w700, color: Colors.red.shade900)),
          const SizedBox(height: 4),
          Text(message, style: TextStyle(fontSize: 13, color: Colors.red.shade900)),
          const SizedBox(height: 6),
          Text(recovery, style: TextStyle(fontSize: 12, color: Colors.red.shade800)),
          if (onRetry != null) ...[
            const SizedBox(height: 8),
            TextButton.icon(
              onPressed: onRetry,
              icon: const Icon(Icons.refresh, size: 16),
              label: const Text('Retry'),
            ),
          ],
        ],
      ),
    );
  }
}

class SectionCard extends StatelessWidget {
  final String title;
  final Widget child;
  final EdgeInsetsGeometry? padding;

  const SectionCard({
    super.key,
    required this.title,
    required this.child,
    this.padding,
  });

  @override
  Widget build(BuildContext context) => Card(
        color: Colors.white,
        elevation: 0,
        shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.circular(16),
          side: const BorderSide(color: Color(0xFFE2E8F0)),
        ),
        child: Padding(
          padding: padding ?? const EdgeInsets.all(16),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(title, style: const TextStyle(fontSize: 16, fontWeight: FontWeight.w700, color: AppTheme.ink)),
              const SizedBox(height: 12),
              child,
            ],
          ),
        ),
      );
}

class LoadingIndicator extends StatelessWidget {
  const LoadingIndicator({super.key});

  @override
  Widget build(BuildContext context) =>
      const Center(child: Padding(padding: EdgeInsets.all(24), child: CircularProgressIndicator()));
}
