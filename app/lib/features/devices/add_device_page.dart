import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../../core/theme/tokens.dart';
import '../../data/api_client.dart';
import '../../data/models.dart';
import '../plots/plot_editor_page.dart';
import 'provisioning.dart';

/// Add Device: prove ownership with the code on the device label. No farm or plot is needed; the
/// device appears on the dashboard right away and can get a plot now or later.
class AddDevicePage extends StatefulWidget {
  const AddDevicePage({
    super.key,
    required this.deviceApi,
    this.plotApi,
    this.onOpenDevice,
    this.scanner = const UnavailableLabelScanner(),
    this.provisioner = const UnavailableWifiProvisioner(),
  });

  final DeviceApi deviceApi;

  /// Enables "กำหนดขอบเขตแปลงตอนนี้" after the device is added.
  final PlotApi? plotApi;

  /// Opens the new device's page (replacing this one).
  final Future<void> Function(String deviceId)? onOpenDevice;
  final LabelScanner scanner;
  final WifiProvisioner provisioner;

  @override
  State<AddDevicePage> createState() => _AddDevicePageState();
}

class _AddDevicePageState extends State<AddDevicePage> {
  final _deviceId = TextEditingController();
  final _code = TextEditingController();
  final _name = TextEditingController();
  bool _busy = false;
  String? _error;
  ClaimResult? _result;

  @override
  void dispose() {
    _deviceId.dispose();
    _code.dispose();
    _name.dispose();
    super.dispose();
  }

  /// Pasting the whole label text ("AGT1:node-0001:K7Q2-M9XD-PL4A") fills both fields.
  void _onDeviceIdChanged(String text) {
    final label = DeviceLabel.tryParse(text);
    if (label != null) {
      _deviceId.text = label.deviceId;
      _code.text = label.claimCode;
    }
  }

  Future<void> _scan() async {
    final label = await widget.scanner.scan();
    if (label == null || !mounted) return;
    setState(() {
      _deviceId.text = label.deviceId;
      _code.text = label.claimCode;
    });
  }

  Future<void> _claim() async {
    final deviceId = _deviceId.text.trim().toLowerCase();
    final code = _code.text.trim();
    if (deviceId.isEmpty || code.isEmpty) {
      setState(() => _error = 'กรอกรหัสอุปกรณ์และรหัสยืนยันจากฉลาก');
      return;
    }
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final result = await widget.deviceApi.claimDevice(deviceId: deviceId, claimCode: code, displayName: _name.text);
      if (mounted) setState(() => _result = result);
    } on Object catch (e, stack) {
      if (mounted) setState(() => _error = errorMessageFor(e, stack, where: 'AddDevicePage'));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _drawPlot(DeviceLatest device) async {
    await Navigator.of(context).pushReplacement(
      MaterialPageRoute<void>(builder: (_) => PlotEditorPage(plotApi: widget.plotApi!, deviceId: device.deviceId)),
    );
  }

  Future<void> _openDevice(DeviceLatest device) async {
    Navigator.of(context).pop();
    await widget.onOpenDevice!(device.deviceId);
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: Text(_result == null ? 'เพิ่มอุปกรณ์' : 'เพิ่มอุปกรณ์สำเร็จ')),
      body: SafeArea(
        child: ListView(
          padding: const EdgeInsets.all(AppTokens.screenPadding),
          children: _result == null ? _form(context) : _done(context, _result!),
        ),
      ),
    );
  }

  List<Widget> _form(BuildContext context) {
    final theme = Theme.of(context);
    return [
      Text('ใช้รหัสบนฉลากของอุปกรณ์ ไม่ต้องสร้างฟาร์มหรือแปลงก่อน', style: theme.textTheme.bodyMedium),
      const SizedBox(height: AppTokens.space4),
      OutlinedButton.icon(
        onPressed: widget.scanner.available ? _scan : null,
        icon: const Icon(Icons.qr_code_scanner),
        label: Text(widget.scanner.available ? 'สแกน QR บนฉลาก' : 'สแกน QR (ยังไม่รองรับในแอปเวอร์ชันนี้)'),
      ),
      const SizedBox(height: AppTokens.space4),
      TextField(
        key: const ValueKey('add-device-id'),
        controller: _deviceId,
        onChanged: _onDeviceIdChanged,
        autocorrect: false,
        decoration: const InputDecoration(
          labelText: 'รหัสอุปกรณ์ (Device ID)',
          helperText: 'วางข้อความทั้งบรรทัดจากฉลาก (AGT1:...) ได้',
        ),
      ),
      const SizedBox(height: AppTokens.space3),
      TextField(
        key: const ValueKey('add-device-code'),
        controller: _code,
        autocorrect: false,
        textCapitalization: TextCapitalization.characters,
        decoration: const InputDecoration(labelText: 'รหัสยืนยัน (Claim code)', hintText: 'XXXX-XXXX-XXXX'),
      ),
      const SizedBox(height: AppTokens.space3),
      TextField(
        key: const ValueKey('add-device-name'),
        controller: _name,
        decoration: const InputDecoration(labelText: 'ชื่อที่ใช้เรียก (ไม่บังคับ)'),
      ),
      if (_error != null) ...[
        const SizedBox(height: AppTokens.space3),
        Text(_error!, style: const TextStyle(color: AppTokens.error)),
      ],
      const SizedBox(height: AppTokens.space4),
      FilledButton(
        onPressed: _busy ? null : _claim,
        child: _busy
            ? const SizedBox.square(dimension: AppTokens.space4, child: CircularProgressIndicator(strokeWidth: 2))
            : const Text('ยืนยันอุปกรณ์'),
      ),
    ];
  }

  List<Widget> _done(BuildContext context, ClaimResult result) {
    final theme = Theme.of(context);
    final device = result.device;
    return [
      ListTile(
        contentPadding: EdgeInsets.zero,
        leading: const Icon(Icons.check_circle, color: AppTokens.online),
        title: Text(device.title),
        subtitle: const Text('เพิ่มเป็นอุปกรณ์ของคุณแล้ว ยังไม่ผูกกับแปลงใด (ใช้งานได้ตามปกติ)'),
      ),
      const SizedBox(height: AppTokens.space3),
      if (result.provisioning != null) ...[
        Text('ขั้นต่อไป: ตั้งค่า Wi-Fi ให้อุปกรณ์', style: theme.textTheme.titleMedium),
        const SizedBox(height: AppTokens.space2),
        Text(
          widget.provisioner.available
              ? 'เชื่อมมือถือกับอุปกรณ์เพื่อส่งการตั้งค่า Wi-Fi'
              : 'แอปเวอร์ชันนี้ยังส่งการตั้งค่า Wi-Fi ให้อุปกรณ์ไม่ได้ (ต้องใช้ firmware ของ ESP32 ที่ยังไม่มี '
                  'และยังไม่ได้ทดสอบกับอุปกรณ์จริง) ระหว่างนี้ให้ผู้ดูแลใส่ข้อมูลด้านล่างลงอุปกรณ์ทาง USB',
          style: theme.textTheme.bodySmall,
        ),
        const SizedBox(height: AppTokens.space2),
        _ProvisioningSecret(bundle: result.provisioning!),
        const SizedBox(height: AppTokens.space4),
      ],
      if (widget.plotApi != null && device.kind != 'npk_portable')
        FilledButton.icon(
          onPressed: () => _drawPlot(device),
          icon: const Icon(Icons.draw_outlined),
          label: const Text('กำหนดขอบเขตแปลงตอนนี้'),
        ),
      const SizedBox(height: AppTokens.space2),
      OutlinedButton(
        onPressed: widget.onOpenDevice == null ? () => Navigator.of(context).pop() : () => _openDevice(device),
        child: const Text('ไว้ทีหลัง'),
      ),
    ];
  }
}

/// The one-time MQTT credentials, hidden until asked for. The app never stores them.
class _ProvisioningSecret extends StatefulWidget {
  const _ProvisioningSecret({required this.bundle});

  final ProvisioningBundle bundle;

  @override
  State<_ProvisioningSecret> createState() => _ProvisioningSecretState();
}

class _ProvisioningSecretState extends State<_ProvisioningSecret> {
  bool _shown = false;

  @override
  Widget build(BuildContext context) {
    final b = widget.bundle;
    final theme = Theme.of(context);
    if (!_shown) {
      return OutlinedButton.icon(
        onPressed: () => setState(() => _shown = true),
        icon: const Icon(Icons.key_outlined),
        label: const Text('แสดงข้อมูลสำหรับตั้งค่าอุปกรณ์ (แสดงครั้งเดียว)'),
      );
    }
    final rows = <(String, String)>[
      ('MQTT host', b.mqttHost ?? 'ยังไม่ได้ตั้งค่าบนเซิร์ฟเวอร์'),
      ('MQTT port', '${b.mqttPort}${b.mqttTls ? ' (TLS)' : ''}'),
      ('Username / Client ID', b.mqttUsername),
      ('Password', b.mqttPassword),
      ('Topic', '${b.topicPrefix}/telemetry'),
    ];
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          'รหัสผ่านนี้แสดงครั้งเดียวและเซิร์ฟเวอร์ไม่ได้เก็บไว้ อย่าบันทึกภาพหน้าจอหรือส่งต่อ '
          'ถ้าหายให้ออกรหัสใหม่จากหน้าข้อมูลอุปกรณ์',
          style: theme.textTheme.bodySmall?.copyWith(color: AppTokens.error),
        ),
        const SizedBox(height: AppTokens.space2),
        for (final (label, value) in rows)
          ListTile(
            dense: true,
            contentPadding: EdgeInsets.zero,
            title: Text(label, style: theme.textTheme.labelSmall),
            subtitle: SelectableText(value),
            trailing: IconButton(
              tooltip: 'คัดลอก',
              icon: const Icon(Icons.copy, size: 18),
              onPressed: () => Clipboard.setData(ClipboardData(text: value)),
            ),
          ),
      ],
    );
  }
}
