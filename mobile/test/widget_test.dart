import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;

import 'package:buildwise_mobile/app_state.dart';
import 'package:buildwise_mobile/main.dart';
import 'package:buildwise_mobile/services/api_client.dart';

class _FakeStorage implements TokenStorage {
  @override
  Future<String?> read() async => null;

  @override
  Future<void> write(String value) async {}

  @override
  Future<void> delete() async {}
}

class _OfflineHttp extends http.BaseClient {
  @override
  Future<http.StreamedResponse> send(http.BaseRequest request) async =>
      http.StreamedResponse(
        Stream.value(utf8.encode(jsonEncode({'data': [], 'meta': {'request_id': 't'}, 'error': null}))),
        200,
        headers: {'content-type': 'application/json'},
      );
}

void main() {
  testWidgets('shows sign-in screen for unauthenticated users', (tester) async {
    final state = AppState(client: ApiClient(httpClient: _OfflineHttp(), storage: _FakeStorage()));
    await state.initialize();
    await tester.pumpWidget(BuildWiseApp(state: state));
    await tester.pumpAndSettle();

    expect(find.text('BuildWise AI'), findsWidgets);
    expect(find.text('Sign in'), findsWidgets);
    expect(find.byType(TextFormField), findsNWidgets(2));
    // Normal-user app exposes no provider configuration or admin controls.
    expect(find.text('Admin'), findsNothing);
    expect(find.text('Providers'), findsNothing);
  });

  testWidgets('home screen shows credits, quick actions and disclaimer', (tester) async {
    final state = AppState(client: ApiClient(httpClient: _OfflineHttp(), storage: _FakeStorage()));
    await state.initialize();
    state
      ..signedIn = true
      ..quota = null
      ..prefs = null;
    await tester.pumpWidget(BuildWiseApp(state: state));
    await tester.pumpAndSettle();

    expect(find.text('Good to see you'), findsOneWidget);
    expect(find.text('Ask BuildWise'), findsOneWidget);
    expect(find.text('New estimate'), findsOneWidget);
    expect(find.text('Materials'), findsWidgets);
    await tester.scrollUntilVisible(
      find.textContaining('not certified engineering assessments'),
      200,
      scrollable: find.byType(Scrollable).first,
    );
    expect(find.textContaining('not certified engineering assessments'), findsOneWidget);
    expect(find.byType(NavigationBar), findsOneWidget);
  });
}
