import 'package:flutter/material.dart';

import '../../core/config.dart';
import '../../core/theme/tokens.dart';
import 'auth_controller.dart';

/// Sign in with the account the owner created on the server (`python -m app.cli create-user`).
class LoginPage extends StatefulWidget {
  const LoginPage({super.key, required this.controller});

  final AuthController controller;

  @override
  State<LoginPage> createState() => _LoginPageState();
}

class _LoginPageState extends State<LoginPage> {
  final _email = TextEditingController();
  final _password = TextEditingController();
  bool _hidden = true;

  @override
  void dispose() {
    _email.dispose();
    _password.dispose();
    super.dispose();
  }

  Future<void> _submit() async {
    if (_email.text.trim().isEmpty || _password.text.isEmpty) return;
    await widget.controller.signIn(_email.text, _password.text);
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Scaffold(
      body: SafeArea(
        child: Center(
          child: SingleChildScrollView(
            padding: const EdgeInsets.all(AppTokens.screenPadding),
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: AppTokens.formMaxWidth),
              child: ListenableBuilder(
                listenable: widget.controller,
                builder: (context, _) {
                  final c = widget.controller;
                  return Column(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: [
                      const Icon(Icons.eco_outlined, size: AppTokens.logoSize, color: AppTokens.primary),
                      const SizedBox(height: AppTokens.space3),
                      Text('AgriTwin', textAlign: TextAlign.center, style: theme.textTheme.headlineSmall),
                      Text('เข้าสู่ระบบ', textAlign: TextAlign.center, style: theme.textTheme.bodySmall),
                      const SizedBox(height: AppTokens.space6),
                      if (c.sessionExpired)
                        Padding(
                          padding: const EdgeInsets.only(bottom: AppTokens.space3),
                          child: Text('หมดเวลาการเข้าสู่ระบบ กรุณาเข้าสู่ระบบอีกครั้ง',
                              textAlign: TextAlign.center, style: theme.textTheme.bodySmall),
                        ),
                      TextField(
                        key: const ValueKey('login-email'),
                        controller: _email,
                        keyboardType: TextInputType.emailAddress,
                        autofillHints: const [AutofillHints.email],
                        decoration: const InputDecoration(labelText: 'อีเมล'),
                      ),
                      const SizedBox(height: AppTokens.space3),
                      TextField(
                        key: const ValueKey('login-password'),
                        controller: _password,
                        obscureText: _hidden,
                        autofillHints: const [AutofillHints.password],
                        onSubmitted: (_) => _submit(),
                        decoration: InputDecoration(
                          labelText: 'รหัสผ่าน',
                          suffixIcon: IconButton(
                            tooltip: _hidden ? 'แสดงรหัสผ่าน' : 'ซ่อนรหัสผ่าน',
                            icon: Icon(_hidden ? Icons.visibility_outlined : Icons.visibility_off_outlined),
                            onPressed: () => setState(() => _hidden = !_hidden),
                          ),
                        ),
                      ),
                      if (c.error != null) ...[
                        const SizedBox(height: AppTokens.space3),
                        Text(c.error!, textAlign: TextAlign.center, style: const TextStyle(color: AppTokens.error)),
                      ],
                      const SizedBox(height: AppTokens.space4),
                      FilledButton(
                        onPressed: c.busy ? null : _submit,
                        child: c.busy
                            ? const SizedBox.square(
                                dimension: AppTokens.space4, child: CircularProgressIndicator(strokeWidth: 2))
                            : const Text('เข้าสู่ระบบ'),
                      ),
                      const SizedBox(height: AppTokens.space4),
                      Text('เซิร์ฟเวอร์: ${AppConfig.apiBaseUrl}',
                          textAlign: TextAlign.center, style: theme.textTheme.labelSmall),
                    ],
                  );
                },
              ),
            ),
          ),
        ),
      ),
    );
  }
}
