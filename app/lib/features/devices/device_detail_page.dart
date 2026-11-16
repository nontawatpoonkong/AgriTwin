import 'dart:async';

import 'package:flutter/material.dart';

import '../../core/config.dart';
import '../../core/format.dart';
import '../../core/sensor_catalog.dart';
import '../../core/theme/tokens.dart';
import '../../core/widgets/simulated_badge.dart';
import '../../core/widgets/stale_banner.dart';
import '../../core/widgets/ui_parts.dart';
import '../../data/api_client.dart';
import '../../data/models.dart';
import '../cameras/camera_viewer_page.dart';
import '../dashboard/widgets/device_card.dart';
import '../npk/npk_page.dart';
import '../plots/plot_editor_page.dart';
import '../plots/plot_list_page.dart';

String deviceKindLabel(String kind) => switch (kind) {
      'field_node' => 'โหนดเซนเซอร์ภาคสนาม',
      'camera' => 'กล้อง',
      'npk_portable' => 'เครื่องวัด NPK แบบพกพา',
      'simulated' => 'อุปกรณ์จำลอง',
      _ => kind,
    };

String connectivityLabel(String connectivity) => switch (connectivity) {
      'online' => 'ออนไลน์',
      'offline' => 'ออฟไลน์',
      'never_connected' => 'ยังไม่เคยเชื่อมต่อ',
      _ => connectivity,
    };

/// One device: status, connection, latest values and its plot. Connectivity and plot assignment
/// are shown separately; "ยังไม่ผูกแปลง" is a normal state with actions to draw or pick a plot.
class DeviceDetailPage extends StatefulWidget {
  const DeviceDetailPage({
    super.key,
    required this.deviceId,
    required this.source,
    required this.deviceApi,
    required this.plotApi,
    this.cameraApi,
    this.npkApi,
    this.pollInterval = AppConfig.pollInterval,
    this.clock,
    this.showBaseMap = true,
  });

  final String deviceId;
  final HistorySource source;
  final DeviceApi deviceApi;
  final PlotApi plotApi;
  final CameraApi? cameraApi;
  final NpkApi? npkApi;
  final Duration pollInterval;
  final DateTime Function()? clock;
  final bool showBaseMap;

  @override
  State<DeviceDetailPage> createState() => _DeviceDetailPageState();
}

class _DeviceDetailPageState extends State<DeviceDetailPage> {
  DeviceLatest? _device;
  String? _error;
  DateTime? _lastSuccessAt;
  bool _busy = false;
  Timer? _timer;

  @override
  void initState() {
    super.initState();
    _load();
    _timer = Timer.periodic(widget.pollInterval, (_) => _load());
  }

  @override
  void dispose() {
    _timer?.cancel();
    super.dispose();
  }

  Future<void> _load() async {
    try {
      final device = await widget.source.fetchDeviceLatest(widget.deviceId);
      if (!mounted) return;
      setState(() {
        _device = device;
        _error = null;
        _lastSuccessAt = (widget.clock ?? DateTime.now)();
      });
    } on Object catch (e, stack) {
      if (mounted) setState(() => _error = errorMessageFor(e, stack, where: 'DeviceDetailPage'));
    }
  }

  Future<void> _run(Future<DeviceLatest> Function() action) async {
    setState(() => _busy = true);
    try {
      final device = await action();
      // The action answers without readings; keep the ones already shown until the next poll.
      if (mounted) {
        setState(() => _device = DeviceLatest(
              deviceId: device.deviceId,
              displayName: device.displayName,
              status: device.status,
              connectivity: device.connectivity,
              kind: device.kind,
              lifecycleState: device.lifecycleState,
              lastSeenAt: device.lastSeenAt,
              lastSource: device.lastSource,
              owned: device.owned,
              plot: device.plot,
              fwVersion: device.fwVersion,
              readings: _device?.readings ?? const [],
            ));
      }
    } on Object catch (e, stack) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text(errorMessageFor(e, stack, where: 'DeviceDetailPage'))),
        );
      }
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _drawPlot() async {
    final created = await Navigator.of(context).push<Plot>(MaterialPageRoute(
      builder: (_) =>
          PlotEditorPage(plotApi: widget.plotApi, deviceId: widget.deviceId, showBaseMap: widget.showBaseMap),
    ));
    if (created != null) await _load();
  }

  Future<void> _pickPlot() async {
    final plot = await showModalBottomSheet<Plot>(
      context: context,
      builder: (_) => _PlotPicker(plotApi: widget.plotApi),
    );
    if (plot != null) await _run(() => widget.deviceApi.assignPlot(widget.deviceId, plot.plotId));
  }

  Future<void> _unassign() async {
    final ok = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: const Text('ยกเลิกการผูกแปลง?'),
        content: const Text('ข้อมูลที่วัดไว้ระหว่างอยู่ในแปลงนี้ยังเป็นของแปลงเดิม ข้อมูลใหม่จะไม่มีแปลง'),
        actions: [
          TextButton(onPressed: () => Navigator.of(context).pop(false), child: const Text('ไม่')),
          TextButton(onPressed: () => Navigator.of(context).pop(true), child: const Text('ยกเลิกการผูก')),
        ],
      ),
    );
    if (ok ?? false) await _run(() => widget.deviceApi.unassignPlot(widget.deviceId));
  }

  Future<void> _rename() async {
    final controller = TextEditingController(text: _device?.displayName ?? '');
    final name = await showDialog<String>(
      context: context,
      builder: (context) => AlertDialog(
        title: const Text('ตั้งชื่ออุปกรณ์'),
        content: TextField(key: const ValueKey('rename-field'), controller: controller, autofocus: true),
        actions: [
          TextButton(onPressed: () => Navigator.of(context).pop(), child: const Text('ยกเลิก')),
          TextButton(onPressed: () => Navigator.of(context).pop(controller.text), child: const Text('บันทึก')),
        ],
      ),
    );
    controller.dispose();
    if (name != null) await _run(() => widget.deviceApi.renameDevice(widget.deviceId, name));
  }

  void _openPlot(PlotRef plot) {
    Navigator.of(context).push(MaterialPageRoute<void>(
      builder: (_) => PlotDetailPage(plotApi: widget.plotApi, plotId: plot.plotId, showBaseMap: widget.showBaseMap),
    ));
  }

  @override
  Widget build(BuildContext context) {
    final device = _device;
    return Scaffold(
      appBar: AppBar(
        title: Text(device?.title ?? widget.deviceId),
        actions: [
          if (device != null && device.owned)
            IconButton(tooltip: 'ตั้งชื่อ', icon: const Icon(Icons.edit_outlined), onPressed: _busy ? null : _rename),
        ],
      ),
      body: RefreshIndicator(
        onRefresh: _load,
        child: ListView(
          physics: const AlwaysScrollableScrollPhysics(),
          padding: const EdgeInsets.all(AppTokens.screenPadding),
          children: device == null
              ? [
                  if (_error != null)
                    Column(
                      children: [
                        const Icon(Icons.cloud_off, size: 48, color: AppTokens.error),
                        const SizedBox(height: AppTokens.space2),
                        Text(_error!, textAlign: TextAlign.center),
                        const SizedBox(height: AppTokens.space3),
                        FilledButton(onPressed: _load, child: const Text('ลองใหม่')),
                      ],
                    )
                  else
                    const Center(child: CircularProgressIndicator()),
                ]
              : _content(context, device),
        ),
      ),
    );
  }

  List<Widget> _content(BuildContext context, DeviceLatest device) {
    final theme = Theme.of(context);
    final now = (widget.clock ?? DateTime.now)();
    final readings = [...device.readings]..sort((a, b) => sensorRank(a.sensorType).compareTo(sensorRank(b.sensorType)));
    return [
      if (_error != null) StaleBanner(error: _error!, lastSuccessAt: _lastSuccessAt),
      SurfaceCard(
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(deviceKindLabel(device.kind), style: theme.textTheme.labelSmall),
            const SizedBox(height: AppTokens.space1),
            Row(
              children: [
                StatusDot(color: device.isOnline ? AppTokens.online : AppTokens.offline),
                const SizedBox(width: AppTokens.gapTight),
                Text(connectivityLabel(device.connectivity), style: theme.textTheme.titleSmall),
              ],
            ),
            const SizedBox(height: AppTokens.space1),
            Text(
              device.lastSeenAt == null
                  ? 'ยังไม่ได้รับข้อมูลจากอุปกรณ์'
                  : 'ติดต่อล่าสุด ${formatAge(now.difference(device.lastSeenAt!))}',
              style: theme.textTheme.bodySmall,
            ),
            Text('รหัสอุปกรณ์ ${device.deviceId}${device.fwVersion == null ? '' : ' · firmware ${device.fwVersion}'}',
                style: theme.textTheme.bodySmall),
            if (lifecycleLabel(device.lifecycleState) != null) ...[
              const SizedBox(height: AppTokens.space1),
              DeviceChip(icon: Icons.info_outline, label: lifecycleLabel(device.lifecycleState)!),
            ],
            if (device.isSimulated) ...[
              const SizedBox(height: AppTokens.space1),
              const SimulatedBadge(),
            ],
          ],
        ),
      ),
      const SizedBox(height: AppTokens.space4),
      const SectionHeader(title: 'แปลง'),
      const SizedBox(height: AppTokens.space2),
      SurfaceCard(
        child: device.plot == null
            ? Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  Text('ยังไม่ผูกแปลง อุปกรณ์ส่งข้อมูลได้ตามปกติ', style: theme.textTheme.bodyMedium),
                  if (device.owned && device.kind != 'npk_portable') ...[
                    const SizedBox(height: AppTokens.space2),
                    FilledButton.icon(
                      onPressed: _busy ? null : _drawPlot,
                      icon: const Icon(Icons.draw_outlined),
                      label: const Text('กำหนดขอบเขตแปลง'),
                    ),
                    OutlinedButton(onPressed: _busy ? null : _pickPlot, child: const Text('เลือกแปลงที่มีอยู่')),
                  ],
                ],
              )
            : Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  ListTile(
                    contentPadding: EdgeInsets.zero,
                    leading: const Icon(Icons.map_outlined, color: AppTokens.primary),
                    title: Text(device.plot!.name),
                    subtitle: Text('ผูกเมื่อ ${formatDayTime(device.plot!.assignedAt)}'),
                    trailing: const Icon(Icons.chevron_right),
                    onTap: () => _openPlot(device.plot!),
                  ),
                  if (device.owned) ...[
                    OutlinedButton(onPressed: _busy ? null : _pickPlot, child: const Text('ย้ายไปแปลงอื่น')),
                    TextButton(onPressed: _busy ? null : _unassign, child: const Text('ยกเลิกการผูกแปลง')),
                  ],
                ],
              ),
      ),
      if (device.kind == 'camera' && widget.cameraApi != null) ...[
        const SizedBox(height: AppTokens.space4),
        FilledButton.icon(
          onPressed: () => Navigator.of(context).push(MaterialPageRoute<void>(
            builder: (_) =>
                CameraViewerPage(cameraApi: widget.cameraApi!, deviceId: device.deviceId, title: device.title),
          )),
          icon: const Icon(Icons.videocam_outlined),
          label: const Text('ดูกล้อง'),
        ),
      ],
      if (device.kind == 'npk_portable' && widget.npkApi != null) ...[
        const SizedBox(height: AppTokens.space4),
        FilledButton.icon(
          onPressed: () => Navigator.of(context).push(MaterialPageRoute<void>(
            builder: (_) => NpkPage(npkApi: widget.npkApi!, deviceId: device.deviceId),
          )),
          icon: const Icon(Icons.science_outlined),
          label: const Text('ค่าดิน NPK'),
        ),
      ],
      const SizedBox(height: AppTokens.space4),
      const SectionHeader(title: 'ค่าล่าสุด'),
      const SizedBox(height: AppTokens.space2),
      if (readings.isEmpty)
        Text('ยังไม่มีค่าจากเซนเซอร์', style: theme.textTheme.bodySmall)
      else
        for (final r in readings)
          ListTile(
            dense: true,
            contentPadding: EdgeInsets.zero,
            leading: Icon(sensorInfo(r.sensorType).icon, color: sensorInfo(r.sensorType).color),
            title: Text(sensorInfo(r.sensorType).labelTh),
            trailing: Text('${r.value.toStringAsFixed(sensorInfo(r.sensorType).decimals)} ${r.unit}',
                style: theme.textTheme.titleSmall?.copyWith(color: r.isSuspect ? AppTokens.suspect : null)),
          ),
    ];
  }
}

class _PlotPicker extends StatelessWidget {
  const _PlotPicker({required this.plotApi});

  final PlotApi plotApi;

  @override
  Widget build(BuildContext context) {
    return SafeArea(
      child: FutureBuilder<List<Plot>>(
        future: plotApi.fetchPlots(),
        builder: (context, snapshot) {
          if (snapshot.connectionState != ConnectionState.done) {
            return const Padding(
                padding: EdgeInsets.all(AppTokens.space6), child: Center(child: CircularProgressIndicator()));
          }
          if (snapshot.hasError) {
            return Padding(
              padding: const EdgeInsets.all(AppTokens.space6),
              child:
                  Text(errorMessageFor(snapshot.error!, snapshot.stackTrace ?? StackTrace.empty, where: 'PlotPicker')),
            );
          }
          final plots = snapshot.data!;
          if (plots.isEmpty) {
            return const Padding(
              padding: EdgeInsets.all(AppTokens.space6),
              child: Text('ยังไม่มีแปลง ใช้ "กำหนดขอบเขตแปลง" เพื่อวาดแปลงใหม่'),
            );
          }
          return ListView(
            shrinkWrap: true,
            children: [
              const ListTile(title: Text('เลือกแปลง')),
              for (final p in plots)
                ListTile(
                  leading: const Icon(Icons.crop_square),
                  title: Text(p.name),
                  subtitle: Text('${p.areaRai.toStringAsFixed(2)} ไร่'),
                  onTap: () => Navigator.of(context).pop(p),
                ),
            ],
          );
        },
      ),
    );
  }
}
