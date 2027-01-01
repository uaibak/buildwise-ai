import '../models/models.dart';
import 'api_client.dart';

class Repository {
  Repository(this.client);

  final ApiClient client;

  Future<AuthSession> signIn(String email, String password) async {
    final data = await client.post('/auth/token', {
      'email': email.trim(),
      'password': password,
    });
    final session = AuthSession.fromJson(data as Map<String, dynamic>);
    await client.saveToken(session.accessToken);
    return session;
  }

  Future<void> signOut() => client.clearToken();

  Future<AIPrefs> preferences() async {
    final data = await client.get('/ai/preferences');
    return AIPrefs.fromJson(data as Map<String, dynamic>);
  }

  Future<ManagedQuota> quota() async {
    final data = await client.get('/ai/managed/quota');
    return ManagedQuota.fromJson((data ?? {}) as Map<String, dynamic>);
  }

  Future<List<UsageRow>> usage() async {
    final data = (await client.get('/ai/usage') as List?) ?? [];
    return data
        .whereType<Map<String, dynamic>>()
        .map(UsageRow.fromJson)
        .toList();
  }

  Future<AIResponse> ask(String message, {String? projectId}) async {
    final data = await client.post('/ai/requests', {
      'message': message,
      if (projectId != null) 'project_id': projectId,
    });
    return AIResponse.fromJson(data as Map<String, dynamic>);
  }

  Stream<AIStreamEvent> streamAsk(String message, {String? projectId}) async* {
    await for (final event in client.streamEvents('/ai/requests/stream', {
      'message': message,
      if (projectId != null) 'project_id': projectId,
    })) {
      if (event['type'] == 'text_delta' && event['text_delta'] is String) {
        yield AIStreamEvent(textDelta: event['text_delta'] as String);
      } else if (event['type'] == 'confirmation' && event['data'] is Map) {
        final id = (event['data'] as Map)['confirmation_id'] as String?;
        if (id != null) yield AIStreamEvent(confirmationId: id);
      }
    }
  }

  Future<AIResponse> confirmAI(String confirmationId) async {
    final data = await client.post('/ai/requests', {
      'message': 'Apply confirmed construction change',
      'confirm_tools': true,
      'confirmation_id': confirmationId,
    });
    return AIResponse.fromJson(data as Map<String, dynamic>);
  }

  Future<ToolResult> callTool(String name, Map<String, dynamic> args, {String? confirmationId}) async {
    try {
      final data = await client.post('/construction/tools/$name', {
        'arguments': args,
        if (confirmationId != null) 'confirm': true,
        if (confirmationId != null) 'confirmation_id': confirmationId,
      });
      return ToolResult(data: (data as Map<String, dynamic>?) ?? {});
    } on ApiException catch (e) {
      if (e.code == 'CONFIRMATION_REQUIRED') {
        final id = e.details['confirmation_id'] as String?;
        if (id != null && id.isNotEmpty) return ToolResult(data: {}, confirmationId: id);
      }
      rethrow;
    }
  }

  Future<CatalogueSearch> catalogue() async {
    final data = (await client.get('/construction/catalogue')) as Map<String, dynamic>;
    return CatalogueSearch.fromJson(data);
  }
}

class CatalogueSearch {
  final int count;
  final List<CatalogueItem> items;

  const CatalogueSearch({required this.count, required this.items});

  factory CatalogueSearch.fromJson(Map<String, dynamic> json) => CatalogueSearch(
        count: (json['count'] as num?)?.toInt() ?? 0,
        items: ((json['items'] as List?) ?? [])
            .whereType<Map<String, dynamic>>()
            .map(CatalogueItem.fromJson)
            .toList(),
      );
}
