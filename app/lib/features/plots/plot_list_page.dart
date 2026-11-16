import 'package:flutter/material.dart';

import '../../core/geo.dart';
import '../../core/sensor_catalog.dart';
import '../../core/theme/tokens.dart';
import '../../core/widgets/simulated_badge.dart';
import '../../core/widgets/ui_parts.dart';
import '../../data/api_client.dart';
import '../../data/models.dart';
import 'plot_editor_page.dart';
import 'plot_map.dart';

/// The user's plots. A plot needs no farm; it can be created before or after its devices.
class PlotListPage extends StatefulWidget {
  const PlotListPage({super.key, required this.plotApi, this.showBaseMap = true});

  final PlotApi plotApi;
  final bool showBaseMap;

  @override
  State<PlotListPage> createState() => _PlotListPageState();
}

class _PlotListPageState extends State<PlotListPage> {
  late Future<List<Plot>> _plots = widget.plotApi.fetchPlots();

  void _reload() => setState(() => _plots = widget.plotApi.fetchPlots());

  Future<void> _open(Plot plot) async {
    await Navigator.of(context).push(MaterialPageRoute<void>(
      builder: (_) => PlotDetailPage(plotApi: widget.plotApi, plotId: plot.plotId, showBaseMap: widget.showBaseMap),
    ));
    _reload();
  }

  Future<void> _create() async {
    final created = await Navigator.of(context).push<Plot>(MaterialPageRoute(
      builder: (_) => PlotEditorPage(plotApi: widget.plotApi, showBaseMap: widget.showBaseMap),
    ));
    if (created != null) _reload();
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Scaffold(
      appBar: AppBar(title: const Text('แปลงของฉัน')),
      floatingActionButton: FloatingActionButton.extended(
        onPressed: _create,
        icon: const Icon(Icons.draw_outlined),
        label: const Text('สร้างแปลง'),
      ),
      body: FutureBuilder<List<Plot>>(
        future: _plots,
        builder: (context, snapshot) {
          if (snapshot.connectionState != ConnectionState.done) {
            return const Center(child: CircularProgressIndicator());
          }
          if (snapshot.hasError) {
            return _Message(
              icon: Icons.cloud_off,
              text: errorMessageFor(snapshot.error!, snapshot.stackTrace ?? StackTrace.empty, where: 'PlotListPage'),
              onRetry: _reload,
            );
          }
          final plots = snapshot.data!;
          if (plots.isEmpty) {
            return const _Message(
              icon: Icons.map_outlined,
              text: 'ยังไม่มีแปลง วาดขอบเขตแปลงได้จากปุ่ม "สร้างแปลง" หรือจากหน้าอุปกรณ์',
            );
          }
          return ListView.separated(
            padding: const EdgeInsets.all(AppTokens.screenPadding),
            itemCount: plots.length,
            separatorBuilder: (_, __) => const SizedBox(height: AppTokens.space2),
            itemBuilder: (context, i) {
              final p = plots[i];
              return SurfaceCard(
                child: ListTile(
                  contentPadding: EdgeInsets.zero,
                  leading: const Icon(Icons.crop_square, color: AppTokens.primary),
                  title: Text(p.name),
                  subtitle: Text('${formatThaiArea(p.areaM2)} · อุปกรณ์ ${p.deviceIds.length} ตัว',
                      style: theme.textTheme.bodySmall),
                  trailing: const Icon(Icons.chevron_right),
                  onTap: () => _open(p),
                ),
              );
            },
          );
        },
      ),
    );
  }
}

/// One plot on the map with the devices in it now and their latest readings.
class PlotDetailPage extends StatefulWidget {
  const PlotDetailPage({super.key, required this.plotApi, required this.plotId, this.showBaseMap = true});

  final PlotApi plotApi;
  final int plotId;
  final bool showBaseMap;

  @override
  State<PlotDetailPage> createState() => _PlotDetailPageState();
}

class _PlotDetailPageState extends State<PlotDetailPage> {
  late Future<PlotDetail> _detail = widget.plotApi.fetchPlot(widget.plotId);

  void _reload() => setState(() => _detail = widget.plotApi.fetchPlot(widget.plotId));

  Future<void> _edit(Plot plot) async {
    final saved = await Navigator.of(context).push<Plot>(MaterialPageRoute(
      builder: (_) => PlotEditorPage(plotApi: widget.plotApi, plot: plot, showBaseMap: widget.showBaseMap),
    ));
    if (saved != null) _reload();
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return FutureBuilder<PlotDetail>(
      future: _detail,
      builder: (context, snapshot) {
        final detail = snapshot.data;
        return Scaffold(
          appBar: AppBar(
            title: Text(detail?.plot.name ?? 'แปลง'),
            actions: [
              if (detail != null)
                IconButton(
                    tooltip: 'แก้ไขขอบเขต', icon: const Icon(Icons.edit_outlined), onPressed: () => _edit(detail.plot)),
            ],
          ),
          body: () {
            if (snapshot.connectionState != ConnectionState.done) {
              return const Center(child: CircularProgressIndicator());
            }
            if (snapshot.hasError) {
              return _Message(
                icon: Icons.cloud_off,
                text:
                    errorMessageFor(snapshot.error!, snapshot.stackTrace ?? StackTrace.empty, where: 'PlotDetailPage'),
                onRetry: _reload,
              );
            }
            final plot = detail!.plot;
            return ListView(
              padding: const EdgeInsets.all(AppTokens.screenPadding),
              children: [
                ClipRRect(
                  borderRadius: BorderRadius.circular(AppTokens.radiusCard),
                  child: SizedBox(
                    height: AppTokens.mapHeight,
                    child: PlotMap(points: plot.ring, showBaseMap: widget.showBaseMap),
                  ),
                ),
                const SizedBox(height: AppTokens.space3),
                Text('พื้นที่ ${formatThaiArea(plot.areaM2)} (${plot.areaRai.toStringAsFixed(2)} ไร่)',
                    style: theme.textTheme.titleSmall),
                Text('${plot.ring.length} จุด · คำนวณบนทรงรี WGS84', style: theme.textTheme.bodySmall),
                const SizedBox(height: AppTokens.space4),
                SectionHeader(title: 'อุปกรณ์ในแปลง (${detail.devices.length})'),
                const SizedBox(height: AppTokens.space2),
                if (detail.devices.isEmpty)
                  Text('ยังไม่มีอุปกรณ์ในแปลงนี้ ผูกได้จากหน้าอุปกรณ์', style: theme.textTheme.bodySmall)
                else
                  for (final d in detail.devices) _DeviceSummary(device: d),
              ],
            );
          }(),
        );
      },
    );
  }
}

class _DeviceSummary extends StatelessWidget {
  const _DeviceSummary({required this.device});

  final DeviceLatest device;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final readings = [...device.readings]..sort((a, b) => sensorRank(a.sensorType).compareTo(sensorRank(b.sensorType)));
    return Padding(
      padding: const EdgeInsets.only(bottom: AppTokens.space2),
      child: SurfaceCard(
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                Expanded(child: Text(device.title, style: theme.textTheme.titleSmall)),
                StatusDotLabel(online: device.isOnline),
              ],
            ),
            if (device.isSimulated)
              const Padding(padding: EdgeInsets.only(top: AppTokens.space1), child: SimulatedBadge()),
            const SizedBox(height: AppTokens.space1),
            if (readings.isEmpty)
              Text('ยังไม่มีค่าจากเซนเซอร์', style: theme.textTheme.bodySmall)
            else
              Wrap(
                spacing: AppTokens.space3,
                children: [
                  for (final r in readings)
                    Text(
                        '${sensorInfo(r.sensorType).labelTh} ${r.value.toStringAsFixed(sensorInfo(r.sensorType).decimals)} ${r.unit}',
                        style: theme.textTheme.bodySmall),
                ],
              ),
          ],
        ),
      ),
    );
  }
}

class _Message extends StatelessWidget {
  const _Message({required this.icon, required this.text, this.onRetry});

  final IconData icon;
  final String text;
  final VoidCallback? onRetry;

  @override
  Widget build(BuildContext context) {
    return Center(
      child: Padding(
        padding: const EdgeInsets.all(AppTokens.screenPadding),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            Icon(icon, size: 48, color: AppTokens.textMuted),
            const SizedBox(height: AppTokens.space3),
            Text(text, textAlign: TextAlign.center),
            if (onRetry != null) ...[
              const SizedBox(height: AppTokens.space3),
              FilledButton(onPressed: onRetry, child: const Text('ลองใหม่')),
            ],
          ],
        ),
      ),
    );
  }
}
