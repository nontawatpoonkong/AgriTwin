import 'package:flutter/foundation.dart';

import '../../data/api_client.dart';
import '../../data/models.dart';

/// Who is signed in. The token lives only in memory (no storage package): closing the app signs out.
class AuthController extends ChangeNotifier {
  AuthController(this._api);

  final AuthApi _api;

  AuthUser? user;
  bool busy = false;
  String? error;

  /// Set when the server ended the session, so the sign-in screen can say why.
  bool sessionExpired = false;

  bool get signedIn => user != null;

  Future<bool> signIn(String email, String password) async {
    if (busy) return false;
    busy = true;
    error = null;
    notifyListeners();
    try {
      final result = await _api.login(email.trim(), password);
      user = result.user;
      sessionExpired = false;
      return true;
    } on Object catch (e, stack) {
      error = errorMessageFor(e, stack, where: 'AuthController');
      return false;
    } finally {
      busy = false;
      notifyListeners();
    }
  }

  Future<void> signOut() async {
    await _api.logout();
    user = null;
    notifyListeners();
  }

  /// The API answered 401 to a signed-in request.
  void expire() {
    if (user == null) return;
    user = null;
    sessionExpired = true;
    notifyListeners();
  }
}
