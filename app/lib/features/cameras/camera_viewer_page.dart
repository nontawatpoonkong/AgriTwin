import 'package:flutter/material.dart';

import '../../core/theme/tokens.dart';
import '../../data/api_client.dart';
import '../../data/models.dart';

/// Camera status and pan/tilt through the backend. Live video is NOT in this app version: it needs
/// a WebRTC player package that is not approved yet; the server side (media server with short-lived
/// tokens) is prepared. The app never receives the camera's RTSP address or credentials.
class CameraViewerPage extends StatefulWidget {
  const CameraViewerPage({super.key, required this.cameraApi, required this.deviceId, required this.title});

  final CameraApi cameraApi;
  final String deviceId;
  final String title;

  @override
  State<CameraViewerPage> createState() => _CameraViewerPageState();
}

class _CameraViewerPageState extends State<CameraViewerPage> {
  CameraStatus? _status;
  String? _error;
  String? _ptzError;
  bool _loading = true;

  @override
  void initState() {
    super.initState();
    _check();
  }

  Future<void> _check() async {
    setState(() => _loading = true);
    try {
      final status = await widget.cameraApi.cameraStatus(widget.deviceId);
      if (mounted) {
        setState(() {
          _status = status;
          _error = null;
        });
      }
    } on Object catch (e, stack) {
      if (mounted) setState(() => _error = errorMessageFor(e, stack, where: 'CameraViewerPage'));
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  Future<void> _ptz(String action, {double pan = 0, double tilt = 0}) async {
    try {
      await widget.cameraApi.ptz(widget.deviceId, action: action, pan: pan, tilt: tilt);
      if (mounted && _ptzError != null) setState(() => _ptzError = null);
    } on Object catch (e, stack) {
      if (mounted) setState(() => _ptzError = errorMessageFor(e, stack, where: 'CameraViewerPage'));
    }
  }

  String _statusText(CameraStatus s) {
    if (!s.reachable) return 'ติดต่อกล้องไม่ได้ (ตรวจไฟของกล้อง เราเตอร์ 4G และ VPN)';
    return switch (s.auth) {
      'ok' => 'กล้องออนไลน์',
      'failed' => 'กล้องออนไลน์ แต่บัญชีกล้องบนเซิร์ฟเวอร์ไม่ถูกต้อง',
      'no_credentials' => 'กล้องออนไลน์ ยังไม่ได้ตั้งบัญชีกล้องบนเซิร์ฟเวอร์',
      _ => 'กล้องออนไลน์',
    };
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final status = _status;
    final canMove = status != null && status.reachable && status.auth == 'ok' && status.ptzSupported != false;
    return Scaffold(
      appBar: AppBar(
        title: Text(widget.title),
        actions: [
          IconButton(tooltip: 'ตรวจสถานะ', icon: const Icon(Icons.refresh), onPressed: _loading ? null : _check)
        ],
      ),
      body: ListView(
        padding: const EdgeInsets.all(AppTokens.screenPadding),
        children: [
          AspectRatio(
            aspectRatio: AppTokens.videoAspectRatio,
            child: Container(
              color: AppTokens.videoPlaceholderBg,
              alignment: Alignment.center,
              padding: const EdgeInsets.all(AppTokens.space4),
              child: const Text(
                'ภาพสดยังไม่พร้อมในแอปเวอร์ชันนี้\n(ต้องเพิ่มตัวเล่น WebRTC และทดสอบกับกล้องจริงผ่าน VPN ก่อน)',
                textAlign: TextAlign.center,
                style: TextStyle(color: AppTokens.videoPlaceholderFg),
              ),
            ),
          ),
          const SizedBox(height: AppTokens.space3),
          if (_loading)
            const LinearProgressIndicator()
          else if (_error != null)
            Text(_error!, style: const TextStyle(color: AppTokens.error))
          else if (status != null)
            Row(
              children: [
                Icon(status.reachable ? Icons.videocam : Icons.videocam_off,
                    color: status.reachable ? AppTokens.online : AppTokens.offline),
                const SizedBox(width: AppTokens.space2),
                Expanded(child: Text(_statusText(status), style: theme.textTheme.bodyMedium)),
              ],
            ),
          const SizedBox(height: AppTokens.space4),
          Text('หมุนกล้อง (กดค้างเพื่อหมุน ปล่อยเพื่อหยุด)', style: theme.textTheme.titleSmall),
          if (status != null && status.ptzSupported == false)
            Text('กล้องตัวนี้ไม่รับคำสั่งหมุนผ่าน ONVIF', style: theme.textTheme.bodySmall),
          const SizedBox(height: AppTokens.space2),
          Center(
            child: Column(
              children: [
                _PtzButton(
                    icon: Icons.keyboard_arrow_up,
                    label: 'ขึ้น',
                    enabled: canMove,
                    onStart: () => _ptz('move', tilt: 0.5),
                    onStop: () => _ptz('stop')),
                Row(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    _PtzButton(
                        icon: Icons.keyboard_arrow_left,
                        label: 'ซ้าย',
                        enabled: canMove,
                        onStart: () => _ptz('move', pan: -0.5),
                        onStop: () => _ptz('stop')),
                    const SizedBox(width: AppTokens.ptzButtonSize),
                    _PtzButton(
                        icon: Icons.keyboard_arrow_right,
                        label: 'ขวา',
                        enabled: canMove,
                        onStart: () => _ptz('move', pan: 0.5),
                        onStop: () => _ptz('stop')),
                  ],
                ),
                _PtzButton(
                    icon: Icons.keyboard_arrow_down,
                    label: 'ลง',
                    enabled: canMove,
                    onStart: () => _ptz('move', tilt: -0.5),
                    onStop: () => _ptz('stop')),
              ],
            ),
          ),
          if (_ptzError != null)
            Padding(
              padding: const EdgeInsets.only(top: AppTokens.space2),
              child: Text(_ptzError!, textAlign: TextAlign.center, style: const TextStyle(color: AppTokens.error)),
            ),
        ],
      ),
    );
  }
}

/// Press and hold to move, release to stop (the server also stops on its own after a short timeout).
class _PtzButton extends StatelessWidget {
  const _PtzButton({
    required this.icon,
    required this.label,
    required this.enabled,
    required this.onStart,
    required this.onStop,
  });

  final IconData icon;
  final String label;
  final bool enabled;
  final VoidCallback onStart;
  final VoidCallback onStop;

  @override
  Widget build(BuildContext context) {
    return Semantics(
      button: true,
      enabled: enabled,
      label: label,
      child: GestureDetector(
        key: ValueKey('ptz-$label'),
        onTapDown: enabled ? (_) => onStart() : null,
        onTapUp: enabled ? (_) => onStop() : null,
        onTapCancel: enabled ? onStop : null,
        child: SizedBox.square(
          dimension: AppTokens.ptzButtonSize,
          child:
              Icon(icon, size: AppTokens.ptzButtonSize * 0.7, color: enabled ? AppTokens.primary : AppTokens.textMuted),
        ),
      ),
    );
  }
}
