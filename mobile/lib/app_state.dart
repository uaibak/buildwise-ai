import 'package:flutter/foundation.dart';

import 'models/models.dart';
import 'services/api_client.dart';
import 'services/repository.dart';

class AppState extends ChangeNotifier {
  AppState({ApiClient? client}) : client = client ?? ApiClient() {
    repo = Repository(this.client);
  }

  final ApiClient client;
  late final Repository repo;

  bool initialized = false;
  bool signedIn = false;
  AIPrefs? prefs;
  ManagedQuota? quota;

  Future<void> initialize() async {
    await client.restoreToken();
    signedIn = client.hasToken;
    initialized = true;
    notifyListeners();
    if (signedIn) await refreshSummary();
  }

  Future<void> signIn(String email, String password) async {
    await repo.signIn(email, password);
    signedIn = true;
    notifyListeners();
    await refreshSummary();
  }

  Future<void> signOut() async {
    await repo.signOut();
    signedIn = false;
    prefs = null;
    quota = null;
    notifyListeners();
  }

  Future<void> refreshSummary() async {
    try {
      final results = await Future.wait([
        repo.preferences(),
        repo.quota(),
      ]);
      prefs = results[0] as AIPrefs;
      quota = results[1] as ManagedQuota;
    } catch (_) {
      // Summary is non-critical; individual screens display their own errors.
    }
    notifyListeners();
  }
}
