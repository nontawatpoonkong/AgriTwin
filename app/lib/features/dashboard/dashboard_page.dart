import 'package:flutter/material.dart';

import '../../core/config.dart';
import '../../core/format.dart';
import '../../core/theme/tokens.dart';
import '../../core/widgets/stale_banner.dart';
import '../../core/widgets/ui_parts.dart';
import '../../data/api_client.dart';
import '../../data/models.dart';
import '../devices/add_device_page.dart';
import '../devices/device_detail_page.dart';
import '../history/history_page.dart';
import '../plots/plot_list_page.dart';
import 'dashboard_controller.dart';
import 'widgets/device_card.dart';
import 'widgets/status_hero.dart';
import 'widgets/trend_card.dart';

/// Home screen and device dashboard, laid out like the design's "Home Dashboard": app header,
/// greeting, a summary card, a 24-hour trend card and every device with its plot status and latest
/// values. Devices need no farm or plot; "เพิ่มอุปกรณ์" adds one with its label code. Only data the
/// system has is shown; the design's weather, farm selector, notifications and AI card are not built.
class DashboardPage extends StatefulWidget {
  const DashboardPage({
    super.key,
    required this.source,
    this.historySource,
    this.deviceApi,
    this.plotApi,
    this.cameraApi,
    this.npkApi,
    this.userLabel,
    this.onSignOut,
    this.pollInterval = AppConfig.pollInterval,
    this.clock,
  });

  final DashboardSource source;

  /// Enables the trend card and tapping a sensor card to open its chart (APP-1).
  final HistorySource? historySource;

  /// Enable adding devices, device details and plots; tests may leave them out.
  final DeviceApi? deviceApi;
  final PlotApi? plotApi;
  final CameraApi? cameraApi;
  final NpkApi? npkApi;
  final String? userLabel;
  final Future<void> Function()? onSignOut;
  final Duration pollInterval;

  /// "Now" for the greeting before the first response; tests pass a fixed clock.
  final DateTime Function()? clock;

  @override
  State<DashboardPage> createState() => _DashboardPageState();
}

class _DashboardPageState extends State<DashboardPage> {
  late final DashboardController _controller;
  int _trendReload = 0;

  @override
  void initState() {
    super.initState();
    _controller = DashboardController(widget.source, pollInterval: widget.pollInterval)..start();
  }

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  Future<void> _refresh() {
    setState(() => _trendReload++);
    return _controller.refresh();
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      body: SafeArea(
        child: ListenableBuilder(
          listenable: _controller,
          builder: (context, _) => RefreshIndicator(
            onRefresh: _refresh,
            child: ListView(
              physics: const AlwaysScrollableScrollPhysics(),
              padding: const EdgeInsets.fromLTRB(
                AppTokens.screenPadding,
                AppTokens.space2,
                AppTokens.screenPadding,
                AppTokens.space6,
              ),
              children: [
                _Header(
                  onRefresh: _refresh,
                  onAddDevice: widget.deviceApi == null ? null : _addDevice,
                  onPlots: widget.plotApi == null ? null : _openPlots,
                  onSignOut: widget.onSignOut,
                  userLabel: widget.userLabel,
                ),
                const SizedBox(height: AppTokens.space4),
                _Greeting(now: _controller.data?.serverTime ?? (widget.clock ?? DateTime.now)()),
                const SizedBox(height: AppTokens.space3),
                ..._content(context),
              ],
            ),
          ),
        ),
      ),
    );
  }

  List<Widget> _content(BuildContext context) {
    final data = _controller.data;
    final error = _controller.error;

    if (data == null) {
      if (error != null) return [_ErrorView(message: error, onRetry: _controller.refresh)];
      return const [
        Padding(
          padding: EdgeInsets.symmetric(vertical: AppTokens.space6 * 2),
          child: Center(child: CircularProgressIndicator()),
        ),
      ];
    }

    final trend = _trendTarget(data);
    return [
      if (error != null) StaleBanner(error: error, lastSuccessAt: _controller.lastSuccessAt),
      if (data.devices.isEmpty)
        _EmptyView(onAddDevice: widget.deviceApi == null ? null : _addDevice)
      else ...[
        StatusHero(data: data),
        if (widget.historySource != null && trend != null) ...[
          const SizedBox(height: AppTokens.space3),
          TrendCard(
            // Keyed so the list keeps this card's state (and its loaded chart) when the stale banner
            // is inserted above it; without a key a failed poll would rebuild it and reload the chart.
            key: const ValueKey('trend-card'),
            source: widget.historySource!,
            device: trend.$1,
            sensorType: trend.$2,
            reloadToken: _trendReload,
            clock: widget.clock,
            onOpen: () => _openHistory(trend.$1, trend.$2),
          ),
        ],
        const SizedBox(height: AppTokens.space4),
        SectionHeader(
          title: 'เซนเซอร์ล่าสุด',
          hint: widget.historySource == null ? null : 'แตะการ์ดเพื่อดูกราฟ',
        ),
        const SizedBox(height: AppTokens.space2),
        ...data.devices.map(
          (d) => DeviceCard(
            device: d,
            serverTime: data.serverTime,
            onOpenHistory: widget.historySource == null ? null : (r) => _openHistory(d, r.sensorType),
            onOpenDevice: _canOpenDevice ? () => _openDevice(d.deviceId) : null,
          ),
        ),
      ],
    ];
  }

  /// Device and sensor for the trend card: soil moisture of the first device that reports it,
  /// otherwise the first sensor of the first device with readings.
  (DeviceLatest, String)? _trendTarget(DashboardLatest data) {
    for (final d in data.devices) {
      if (d.readings.any((r) => r.sensorType == 'soil_moisture')) return (d, 'soil_moisture');
    }
    for (final d in data.devices) {
      if (d.readings.isNotEmpty) return (d, d.readings.first.sensorType);
    }
    return null;
  }

  bool get _canOpenDevice => widget.historySource != null && widget.deviceApi != null && widget.plotApi != null;

  Future<void> _openDevice(String deviceId) async {
    await Navigator.of(context).push(
      MaterialPageRoute<void>(
        builder: (_) => DeviceDetailPage(
          deviceId: deviceId,
          source: widget.historySource!,
          deviceApi: widget.deviceApi!,
          plotApi: widget.plotApi!,
          cameraApi: widget.cameraApi,
          npkApi: widget.npkApi,
          clock: widget.clock,
        ),
      ),
    );
    if (mounted) _refresh();
  }

  Future<void> _addDevice() async {
    await Navigator.of(context).push(
      MaterialPageRoute<void>(
        builder: (_) => AddDevicePage(
          deviceApi: widget.deviceApi!,
          plotApi: widget.plotApi,
          onOpenDevice: _canOpenDevice ? _openDevice : null,
        ),
      ),
    );
    if (mounted) _refresh();
  }

  Future<void> _openPlots() async {
    await Navigator.of(context).push(
      MaterialPageRoute<void>(builder: (_) => PlotListPage(plotApi: widget.plotApi!)),
    );
    if (mounted) _refresh();
  }

  void _openHistory(DeviceLatest device, String sensorType) {
    Navigator.of(context).push(
      MaterialPageRoute<void>(
        builder: (_) => SensorHistoryPage(
          source: widget.historySource!,
          deviceId: device.deviceId,
          deviceTitle: device.title,
          sensorType: sensorType,
          initialDevice: device,
          clock: widget.clock,
        ),
      ),
    );
  }
}

class _Header extends StatelessWidget {
  const _Header({required this.onRefresh, this.onAddDevice, this.onPlots, this.onSignOut, this.userLabel});

  final VoidCallback onRefresh;
  final VoidCallback? onAddDevice;
  final VoidCallback? onPlots;
  final Future<void> Function()? onSignOut;
  final String? userLabel;

  @override
  Widget build(BuildContext context) {
    return Row(
      children: [
        Container(
          width: AppTokens.logoSize,
          height: AppTokens.logoSize,
          decoration: BoxDecoration(
            color: AppTokens.primary,
            borderRadius: BorderRadius.circular(AppTokens.radiusLogo),
          ),
          child: const Icon(Icons.eco_outlined, size: 22, color: AppTokens.onPrimary),
        ),
        const SizedBox(width: AppTokens.space3),
        const Expanded(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                'AgriTwin',
                style: TextStyle(
                  fontSize: AppTokens.fontAppName,
                  fontWeight: FontWeight.w700,
                  height: 1.3,
                  color: AppTokens.textPrimary,
                ),
              ),
              Text(
                'SMART FARM · DIGITAL TWIN',
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
                style: TextStyle(
                  fontSize: AppTokens.fontOverline,
                  fontWeight: FontWeight.w600,
                  letterSpacing: AppTokens.overlineTracking,
                  color: AppTokens.primary,
                ),
              ),
            ],
          ),
        ),
        if (onAddDevice != null) ...[
          _RoundButton(tooltip: 'เพิ่มอุปกรณ์', icon: Icons.add, onPressed: onAddDevice!),
          const SizedBox(width: AppTokens.space2),
        ],
        if (onPlots != null) ...[
          _RoundButton(tooltip: 'แปลงของฉัน', icon: Icons.map_outlined, onPressed: onPlots!),
          const SizedBox(width: AppTokens.space2),
        ],
        _RoundButton(tooltip: 'รีเฟรช', icon: Icons.refresh, onPressed: onRefresh),
        if (onSignOut != null) ...[
          const SizedBox(width: AppTokens.space2),
          _RoundButton(
            tooltip: userLabel == null ? 'ออกจากระบบ' : 'ออกจากระบบ ($userLabel)',
            icon: Icons.logout,
            onPressed: () => onSignOut!(),
          ),
        ],
      ],
    );
  }
}

class _RoundButton extends StatelessWidget {
  const _RoundButton({required this.tooltip, required this.icon, required this.onPressed});

  final String tooltip;
  final IconData icon;
  final VoidCallback onPressed;

  @override
  Widget build(BuildContext context) {
    return SizedBox.square(
      dimension: AppTokens.logoSize,
      child: Material(
        color: AppTokens.surface,
        shape: const CircleBorder(side: BorderSide(color: AppTokens.border)),
        child: IconButton(
          tooltip: tooltip,
          padding: EdgeInsets.zero,
          icon: Icon(icon, size: 20, color: AppTokens.textPrimary),
          onPressed: onPressed,
        ),
      ),
    );
  }
}

class _Greeting extends StatelessWidget {
  const _Greeting({required this.now});

  final DateTime now;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(thaiGreeting(now), style: theme.textTheme.titleLarge),
        Text('ภาพรวมฟาร์มวันนี้ · ${formatThaiDay(now)}', style: theme.textTheme.bodySmall),
      ],
    );
  }
}

class _EmptyView extends StatelessWidget {
  const _EmptyView({this.onAddDevice});

  final VoidCallback? onAddDevice;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: AppTokens.space6 * 2),
      child: Column(
        children: [
          const Icon(Icons.sensors_off, size: 48, color: AppTokens.textMuted),
          const SizedBox(height: AppTokens.space3),
          Text('ยังไม่มีอุปกรณ์', style: theme.textTheme.titleMedium),
          const SizedBox(height: AppTokens.space2),
          Text(
            onAddDevice == null
                ? 'ลองรัน simulator: python simulator/simulate.py'
                : 'เพิ่มอุปกรณ์ได้เลยโดยไม่ต้องสร้างฟาร์มหรือแปลงก่อน',
            style: theme.textTheme.bodySmall,
            textAlign: TextAlign.center,
          ),
          if (onAddDevice != null) ...[
            const SizedBox(height: AppTokens.space4),
            FilledButton.icon(onPressed: onAddDevice, icon: const Icon(Icons.add), label: const Text('เพิ่มอุปกรณ์')),
          ],
        ],
      ),
    );
  }
}

class _ErrorView extends StatelessWidget {
  const _ErrorView({required this.message, required this.onRetry});

  final String message;
  final VoidCallback onRetry;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: AppTokens.space6),
      child: Column(
        children: [
          const Icon(Icons.cloud_off, size: 48, color: AppTokens.error),
          const SizedBox(height: AppTokens.space3),
          // The short reason only; the technical detail is in the log (AgriTwinApi).
          Text(message, textAlign: TextAlign.center, style: theme.textTheme.titleMedium),
          const SizedBox(height: AppTokens.space2),
          Text(
            'ยังโหลดข้อมูลไม่ได้ ตรวจว่าเซิร์ฟเวอร์เปิดอยู่ แล้วกดลองใหม่',
            textAlign: TextAlign.center,
            style: theme.textTheme.bodySmall,
          ),
          const SizedBox(height: AppTokens.space1),
          // The address the app calls, so a wrong API_BASE_URL is easy to spot when testing.
          Text('เซิร์ฟเวอร์: ${AppConfig.apiBaseUrl}', textAlign: TextAlign.center, style: theme.textTheme.labelSmall),
          const SizedBox(height: AppTokens.space4),
          FilledButton(onPressed: onRetry, child: const Text('ลองใหม่')),
        ],
      ),
    );
  }
}
