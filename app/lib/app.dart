import 'package:flutter/material.dart';

import 'core/theme/app_theme.dart';
import 'data/api_client.dart';
import 'features/auth/auth_controller.dart';
import 'features/auth/login_page.dart';
import 'features/dashboard/dashboard_page.dart';

/// Root: the sign-in screen until a user is signed in, then the device dashboard.
/// Signing out or an expired session rebuilds the navigator, so no screen of the previous user stays.
class AgriTwinApp extends StatefulWidget {
  const AgriTwinApp({super.key, required this.api});

  final AgriTwinApi api;

  @override
  State<AgriTwinApp> createState() => _AgriTwinAppState();
}

class _AgriTwinAppState extends State<AgriTwinApp> {
  late final AuthController _auth;

  @override
  void initState() {
    super.initState();
    _auth = AuthController(widget.api);
    widget.api.onUnauthorized = _auth.expire;
  }

  @override
  void dispose() {
    _auth.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return ListenableBuilder(
      listenable: _auth,
      builder: (context, _) {
        final user = _auth.user;
        return MaterialApp(
          key: ValueKey(user?.id),
          title: 'AgriTwin',
          debugShowCheckedModeBanner: false,
          theme: buildAppTheme(),
          home: user == null
              ? LoginPage(controller: _auth)
              : DashboardPage(
                  source: widget.api,
                  historySource: widget.api,
                  deviceApi: widget.api,
                  plotApi: widget.api,
                  cameraApi: widget.api,
                  npkApi: widget.api,
                  userLabel: user.displayName ?? user.email,
                  onSignOut: _auth.signOut,
                ),
        );
      },
    );
  }
}
