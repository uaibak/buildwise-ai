import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;

import 'package:buildwise_mobile/services/api_client.dart';
import 'package:buildwise_mobile/services/repository.dart';

class _FakeStorage implements TokenStorage {
  String? _value;

  @override
  Future<String?> read() async => _value;

  @override
  Future<void> write(String value) async => _value = value;

  @override
  Future<void> delete() async => _value = null;
}

class _MockHttp extends http.BaseClient {
  _MockHttp(this.handler);
  final Future<http.StreamedResponse> Function(http.BaseRequest) handler;

  @override
  Future<http.StreamedResponse> send(http.BaseRequest request) => handler(request);
}

http.StreamedResponse _jsonResponse(int status, Map<String, dynamic> body) =>
    http.StreamedResponse(
      Stream.value(utf8.encode(jsonEncode(body))),
      status,
      headers: {'content-type': 'application/json'},
    );

void main() {
  test('sign-in stores token and attaches Authorization header', () async {
    final storage = _FakeStorage();
    final client = ApiClient(
      httpClient: _MockHttp((req) async {
        expect(req.url.path, '/api/v1/auth/token');
        return _jsonResponse(200, {
          'data': {'access_token': 'jwt-123', 'organization_id': 'org-1'},
          'meta': {'request_id': 'r1'},
          'error': null,
        });
      }),
      storage: storage,
    );
    final repo = Repository(client);
    final session = await repo.signIn('user@example.com', 'Pass123!');
    expect(session.accessToken, 'jwt-123');
    expect(await storage.read(), 'jwt-123');

    final prefsClient = ApiClient(
      httpClient: _MockHttp((req) async {
        expect(req.headers['Authorization'], 'Bearer jwt-123');
        return _jsonResponse(200, {
          'data': {'mode': 'MANAGED', 'third_party_disclosure_ack': false},
          'meta': {'request_id': 'r2'},
          'error': null,
        });
      }),
      storage: storage,
    );
    await prefsClient.restoreToken();
    final prefs = await Repository(prefsClient).preferences();
    expect(prefs.mode, 'MANAGED');
  });

  test('maps API errors with recovery guidance', () async {
    final client = ApiClient(
      httpClient: _MockHttp((req) async => _jsonResponse(402, {
            'data': null,
            'meta': {'request_id': 'r3'},
            'error': {
              'code': 'MANAGED_QUOTA_EXHAUSTED',
              'message': 'Credits exhausted',
              'recovery_action': 'UPGRADE_PLAN',
              'details': {},
            },
          })),
      storage: _FakeStorage(),
    );
    expect(
      () => client.get('/ai/managed/quota'),
      throwsA(isA<ApiException>()
          .having((e) => e.code, 'code', 'MANAGED_QUOTA_EXHAUSTED')
          .having((e) => e.recovery, 'recovery', contains('never used automatically'))),
    );
  });

  test('callTool converts CONFIRMATION_REQUIRED into a confirmation id', () async {
    final client = ApiClient(
      httpClient: _MockHttp((req) async => _jsonResponse(409, {
            'data': null,
            'meta': {'request_id': 'r4'},
            'error': {
              'code': 'CONFIRMATION_REQUIRED',
              'message': 'Confirm first',
              'recovery_action': 'CONFIRM',
              'details': {'confirmation_id': 'conf-abc'},
            },
          })),
      storage: _FakeStorage(),
    );
    final result = await Repository(client).callTool('generate_boq', {'area': 10});
    expect(result.requiresConfirmation, isTrue);
    expect(result.confirmationId, 'conf-abc');
  });

  test('streamEvents parses SSE text deltas and confirmation events', () async {
    final body = [
      'data: {"type":"text_delta","text_delta":"Hello "}',
      '',
      'data: {"type":"text_delta","text_delta":"builder"}',
      '',
      'data: {"type":"confirmation","data":{"confirmation_id":"conf-1"}}',
      '',
      'data: {"type":"done"}',
      '',
    ].join('\n');
    final client = ApiClient(
      httpClient: _MockHttp((req) async => http.StreamedResponse(
            Stream.value(utf8.encode(body)),
            200,
            headers: {'content-type': 'text/event-stream'},
          )),
      storage: _FakeStorage(),
    );
    final events = await Repository(client)
        .streamAsk('Build a house')
        .toList();
    expect(events.map((e) => e.textDelta).whereType<String>().join(), 'Hello builder');
    expect(events.any((e) => e.confirmationId == 'conf-1'), isTrue);
  });
}
