class AuthSession {
  final String accessToken;
  final String organizationId;

  const AuthSession({required this.accessToken, required this.organizationId});

  factory AuthSession.fromJson(Map<String, dynamic> json) => AuthSession(
        accessToken: json['access_token'] as String,
        organizationId: json['organization_id'] as String? ?? '',
      );
}

class AIPrefs {
  final String mode;
  final String? modelId;
  final bool thirdPartyDisclosureAck;

  const AIPrefs({
    required this.mode,
    this.modelId,
    this.thirdPartyDisclosureAck = false,
  });

  factory AIPrefs.fromJson(Map<String, dynamic> json) => AIPrefs(
        mode: json['mode'] as String? ?? 'MANAGED',
        modelId: json['model_id'] as String?,
        thirdPartyDisclosureAck: json['third_party_disclosure_ack'] as bool? ?? false,
      );
}

class ManagedQuota {
  final String remainingUsd;
  final String usedUsd;
  final String limitUsd;
  final int tokensRemaining;

  const ManagedQuota({
    required this.remainingUsd,
    required this.usedUsd,
    required this.limitUsd,
    required this.tokensRemaining,
  });

  factory ManagedQuota.fromJson(Map<String, dynamic> json) => ManagedQuota(
        remainingUsd: json['credits_remaining_usd']?.toString() ?? '0',
        usedUsd: json['credits_used_usd']?.toString() ?? '0',
        limitUsd: json['credit_limit_usd']?.toString() ?? '0',
        tokensRemaining: (json['tokens_remaining'] as num?)?.toInt() ?? 0,
      );

  double get remaining => double.tryParse(remainingUsd) ?? 0;
  double get used => double.tryParse(usedUsd) ?? 0;
  double get limit => double.tryParse(limitUsd) ?? 0;
  double get usedPercent => limit > 0 ? (used / limit * 100).clamp(0, 100) : 0;
}

class UsageRow {
  final String provider;
  final String model;
  final String mode;
  final int totalTokens;
  final String estimatedCostUsd;

  const UsageRow({
    required this.provider,
    required this.model,
    required this.mode,
    required this.totalTokens,
    required this.estimatedCostUsd,
  });

  factory UsageRow.fromJson(Map<String, dynamic> json) => UsageRow(
        provider: json['provider_type'] as String? ?? '',
        model: json['model_id'] as String? ?? '',
        mode: json['ai_mode'] as String? ?? '',
        totalTokens: (json['total_tokens'] as num?)?.toInt() ?? 0,
        estimatedCostUsd: json['estimated_cost_usd']?.toString() ?? '0',
      );
}

class AIResponse {
  final String content;
  final String classification;
  final String disclaimer;
  final String mode;
  final String provider;
  final bool thirdPartyDisclosed;
  final bool requiresConfirmation;
  final String? pendingConfirmationId;

  const AIResponse({
    required this.content,
    required this.classification,
    required this.disclaimer,
    required this.mode,
    required this.provider,
    this.thirdPartyDisclosed = false,
    this.requiresConfirmation = false,
    this.pendingConfirmationId,
  });

  factory AIResponse.fromJson(Map<String, dynamic> json) => AIResponse(
        content: json['content'] as String? ?? '',
        classification: json['classification'] as String? ?? 'PRELIMINARY',
        disclaimer: json['estimate_disclaimer'] as String? ?? '',
        mode: json['mode'] as String? ?? '',
        provider: json['provider_type'] as String? ?? '',
        thirdPartyDisclosed: json['third_party_disclosed'] as bool? ?? false,
        requiresConfirmation: json['requires_confirmation'] as bool? ?? false,
        pendingConfirmationId: json['pending_confirmation_id'] as String?,
      );
}

class AIStreamEvent {
  final String? textDelta;
  final String? confirmationId;

  const AIStreamEvent({this.textDelta, this.confirmationId});
}

class QuantityLine {
  final String key;
  final String unit;
  final String quantity;

  const QuantityLine({required this.key, required this.unit, required this.quantity});

  factory QuantityLine.fromJson(Map<String, dynamic> json) => QuantityLine(
        key: json['key'] as String? ?? '',
        unit: json['unit'] as String? ?? '',
        quantity: json['quantity']?.toString() ?? '',
      );
}

class QuantityResult {
  final String totalCoveredAreaSqFt;
  final String classification;
  final List<QuantityLine> lines;

  const QuantityResult({
    required this.totalCoveredAreaSqFt,
    required this.classification,
    required this.lines,
  });

  factory QuantityResult.fromJson(Map<String, dynamic> json) => QuantityResult(
        totalCoveredAreaSqFt: json['total_covered_area_sq_ft']?.toString() ?? '',
        classification: json['classification'] as String? ?? 'PRELIMINARY',
        lines: ((json['lines'] as List?) ?? [])
            .whereType<Map<String, dynamic>>()
            .map(QuantityLine.fromJson)
            .toList(),
      );
}

class ToolResult {
  final Map<String, dynamic> data;
  final String? confirmationId;

  const ToolResult({required this.data, this.confirmationId});

  bool get requiresConfirmation => confirmationId != null;
}

class CatalogueItem {
  final String name;
  final String category;
  final String unit;
  final String brand;

  const CatalogueItem({
    required this.name,
    required this.category,
    required this.unit,
    required this.brand,
  });

  factory CatalogueItem.fromJson(Map<String, dynamic> json) => CatalogueItem(
        name: json['name'] as String? ?? '',
        category: json['category'] as String? ?? '',
        unit: json['unit'] as String? ?? '',
        brand: json['brand_name'] as String? ?? '',
      );
}
