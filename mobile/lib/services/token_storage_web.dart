// ignore_for_file: avoid_web_libraries_in_flutter, deprecated_member_use
import 'dart:html' as html;

import 'token_storage.dart';

/// Web preview uses sessionStorage (no persistent token on shared browsers).
class WebSessionTokenStorage implements TokenStorage {
  static const _key = 'buildwise_access_token';

  @override
  Future<String?> read() async => html.window.sessionStorage[_key];

  @override
  Future<void> write(String value) async => html.window.sessionStorage[_key] = value;

  @override
  Future<void> delete() async => html.window.sessionStorage.remove(_key);
}

TokenStorage createDefaultTokenStorage() => WebSessionTokenStorage();
