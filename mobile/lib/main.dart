import 'package:flutter/material.dart';

import 'app_state.dart';
import 'screens/assistant_screen.dart';
import 'screens/catalogue_screen.dart';
import 'screens/estimate_screen.dart';
import 'screens/home_screen.dart';
import 'screens/login_screen.dart';
import 'screens/usage_screen.dart';
import 'theme.dart';

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  final state = AppState();
  await state.initialize();
  runApp(BuildWiseApp(state: state));
}

class BuildWiseApp extends StatelessWidget {
  const BuildWiseApp({super.key, required this.state});

  final AppState state;

  @override
  Widget build(BuildContext context) => ListenableBuilder(
        listenable: state,
        builder: (context, _) => MaterialApp(
          title: 'BuildWise AI',
          debugShowCheckedModeBanner: false,
          theme: AppTheme.light,
          home: state.signedIn ? HomeShell(state: state) : LoginScreen(state: state),
        ),
      );
}

class HomeShell extends StatefulWidget {
  const HomeShell({super.key, required this.state});

  final AppState state;

  @override
  State<HomeShell> createState() => _HomeShellState();
}

class _HomeShellState extends State<HomeShell> {
  int _index = 0;

  void _navigate(int index) => setState(() => _index = index);

  @override
  Widget build(BuildContext context) {
    final state = widget.state;
    final screens = <Widget>[
      HomeScreen(state: state, onNavigate: _navigate),
      AssistantScreen(state: state),
      EstimateScreen(state: state),
      UsageScreen(state: state),
      CatalogueScreen(state: state),
    ];
    return Scaffold(
      appBar: AppBar(
        title: const Row(
          children: [
            Icon(Icons.construction_rounded, color: AppTheme.primary, size: 22),
            SizedBox(width: 8),
            Text('BuildWise AI'),
          ],
        ),
        actions: [
          IconButton(
            tooltip: 'Sign out',
            icon: const Icon(Icons.logout_outlined),
            onPressed: () async => state.signOut(),
          ),
        ],
      ),
      body: IndexedStack(index: _index, children: screens),
      bottomNavigationBar: NavigationBar(
        selectedIndex: _index,
        onDestinationSelected: _navigate,
        destinations: const [
          NavigationDestination(icon: Icon(Icons.home_outlined), selectedIcon: Icon(Icons.home), label: 'Home'),
          NavigationDestination(icon: Icon(Icons.chat_bubble_outline), selectedIcon: Icon(Icons.chat_bubble), label: 'Ask AI'),
          NavigationDestination(icon: Icon(Icons.calculate_outlined), selectedIcon: Icon(Icons.calculate), label: 'Estimate'),
          NavigationDestination(icon: Icon(Icons.bar_chart_outlined), selectedIcon: Icon(Icons.bar_chart), label: 'Usage'),
          NavigationDestination(icon: Icon(Icons.inventory_2_outlined), selectedIcon: Icon(Icons.inventory_2), label: 'Materials'),
        ],
      ),
    );
  }
}
