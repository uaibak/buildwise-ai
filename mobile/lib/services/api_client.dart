import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:http/http.dart' as http;

import '../config.dart';
import 'token_storage.dart';
import 'token_storage_platform.dart';

export 'token_storage.dart';

class ApiException implements Exception {
  final String code;
  final String message;
  final int statusCode;
  final Map<String, dynamic> details;

  const ApiException({
    required this.code,
    required this.message,
    required this.statusCode,
    this.details = const {},
  });

  String get recovery => AppConfig.recoveryMessages[code] ?? 'Please try again.';

  @override
  String toString() => '$code: $message';
}

class SecureTokenStorage implements TokenStorage {
  const SecureTokenStorage([this._storage = const FlutterSecureStorage()]);

  final FlutterSecureStorage _storage;
  static const _tokenKey = 'buildwise_access_token';

  // Sandboxed macOS apps lack the data-protection keychain entitlement (-34018)
  // unless the legacy keychain path is used explicitly.
  static const _macOptions = MacOsOptions(useDataProtectionKeyChain: false);

  @override
  Future<String?> read() => _storage.read(key: _tokenKey, mOptions: _macOptions);

  @override
  Future<void> write(String value) =>
      _storage.write(key: _tokenKey, value: value, mOptions: _macOptions);

  @override
  Future<void> delete() => _storage.delete(key: _tokenKey, mOptions: _macOptions);
}

class ApiClient {
  ApiClient({http.Client? httpClient, TokenStorage? storage})
      : _http = httpClient ?? http.Client(),
        _storage = storage ?? createDefaultTokenStorage();

  final http.Client _http;
  final TokenStorage _storage;
  String? _token;

  Future<void> restoreToken() async {
    try {
      _token = await _storage.read();
    } catch (_) {
      _token = null;
    }
  }

  Future<void> saveToken(String token) async {
    _token = token;
    await _storage.write(token);
  }

  Future<void> clearToken() async {
    _token = null;
    await _storage.delete();
  }

  bool get hasToken => _token != null && _token!.isNotEmpty;

  Map<String, String> _headers({bool json = false}) => {
        'Accept': 'application/json',
        if (json) 'Content-Type': 'application/json',
        if (_token != null && _token!.isNotEmpty) 'Authorization': 'Bearer $_token',
      };

  Uri _uri(String path) => Uri.parse('${AppConfig.apiBaseUrl}/api/v1$path');

  Future<dynamic> _request(
    String method,
    String path, {
    Object? body,
  }) async {
    late http.Response response;
    try {
      final payload = body == null ? null : jsonEncode(body);
      response = await _http
          .send(http.Request(method, _uri(path))
            ..headers.addAll(_headers(json: body != null))
            ..body = payload ?? '')
          .then(http.Response.fromStream);
    } on SocketException catch (_) {
      throw const ApiException(
        code: 'NETWORK_FAILURE',
        message: 'Cannot reach the BuildWise server.',
        statusCode: 0,
      );
    }

    dynamic decoded;
    try {
      decoded = jsonDecode(response.body) as dynamic;
    } catch (_) {
      throw ApiException(
        code: 'PROVIDER_RESPONSE_INVALID',
        message: 'Unexpected server response.',
        statusCode: response.statusCode,
      );
    }

    final envelope = decoded is Map<String, dynamic> ? decoded : null;
    if (response.statusCode >= 400 || (envelope != null && envelope['error'] != null)) {
      final error = envelope?['error'] as Map<String, dynamic>?;
      throw ApiException(
        code: error?['code'] as String? ?? 'UNKNOWN_ERROR',
        message: error?['message'] as String? ?? 'Request failed.',
        statusCode: response.statusCode,
        details: (error?['details'] as Map<String, dynamic>?) ?? const {},
      );
    }
    return envelope?['data'];
  }

  Future<dynamic> get(String path) => _request('GET', path);
  Future<dynamic> post(String path, [Object? body]) => _request('POST', path, body: body);
  Future<dynamic> patch(String path, Object body) => _request('PATCH', path, body: body);
  Future<dynamic> delete(String path) => _request('DELETE', path);

  /// Streams parsed SSE event maps from `POST /ai/requests/stream`.
  Stream<Map<String, dynamic>> streamEvents(String path, Object body) async* {
    http.StreamedResponse response;
    try {
      final request = http.Request('POST', _uri(path))
        ..headers.addAll(_headers(json: true))
        ..body = jsonEncode(body);
      response = await _http.send(request);
    } on SocketException catch (_) {
      throw const ApiException(
        code: 'NETWORK_FAILURE',
        message: 'Cannot reach the BuildWise server.',
        statusCode: 0,
      );
    }
    if (response.statusCode >= 400) {
      final raw = await response.stream.bytesToString();
      Map<String, dynamic>? envelope;
      try {
        envelope = jsonDecode(raw) as Map<String, dynamic>?;
      } catch (_) {}
      final error = envelope?['error'] as Map<String, dynamic>?;
      throw ApiException(
        code: error?['code'] as String? ?? 'STREAM_FAILED',
        message: error?['message'] as String? ?? 'Request failed.',
        statusCode: response.statusCode,
        details: (error?['details'] as Map<String, dynamic>?) ?? const {},
      );
    }
    var buffer = '';
    await for (final chunk in response.stream.transform(utf8.decoder)) {
      buffer += chunk;
      final frames = buffer.split('\n\n');
      buffer = frames.removeLast();
      for (final frame in frames) {
        final line = frame.split('\n').firstWhere((l) => l.startsWith('data:'), orElse: () => '');
        if (line.isEmpty) continue;
        Map<String, dynamic> event;
        try {
          event = jsonDecode(line.substring(5).trim()) as Map<String, dynamic>;
        } on FormatException {
          continue;
        }
        if (event['type'] == 'error' && event['error'] is Map) {
          final err = event['error'] as Map<String, dynamic>;
          throw ApiException(
            code: err['code'] as String? ?? 'STREAM_ERROR',
            message: err['message'] as String? ?? 'Provider error.',
            statusCode: 502,
          );
        }
        yield event;
      }
    }
  }
}
