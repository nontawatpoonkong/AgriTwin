import 'package:flutter/material.dart';

import '../../core/format.dart';
import '../../core/theme/tokens.dart';
import '../../core/widgets/ui_parts.dart';
import '../../data/api_client.dart';
import '../../data/models.dart';

/// Reads the portable NPK device's stored measurements over BLE. NOT implemented in this app
/// version (no BLE package is approved and the device firmware does not exist yet). The interface
/// keeps the sync flow defined: read pending records -> upload a batch -> mark only the records the
/// server answered "accepted" or "duplicate" as synced. See docs/NPK_OFFLINE_SYNC.md.
abstract class NpkDeviceLink {
  bool get available;
}

class UnavailableNpkDeviceLink implements NpkDeviceLink {
  const UnavailableNpkDeviceLink();

  @override
  bool get available => false;
}

const _parameterLabels = {
  'nitrogen': 'N',
  'phosphorus': 'P',
  'potassium': 'K',
  'ec': 'EC',
  'ph': 'pH',
};

/// Soil measurements of one portable NPK device: what the server already has, and the (not yet
/// available) sync from the device. A measurement needs no plot.
class NpkPage extends StatefulWidget {
  const NpkPage(
      {super.key, required this.npkApi, required this.deviceId, this.link = const UnavailableNpkDeviceLink()});

  final NpkApi npkApi;
  final String deviceId;
  final NpkDeviceLink link;

  @override
  State<NpkPage> createState() => _NpkPageState();
}

class _NpkPageState extends State<NpkPage> {
  late Future<List<NpkMeasurement>> _rows = widget.npkApi.fetchNpkMeasurements(deviceId: widget.deviceId);

  void _reload() => setState(() => _rows = widget.npkApi.fetchNpkMeasurements(deviceId: widget.deviceId));

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Scaffold(
      appBar: AppBar(title: const Text('ค่าดิน NPK')),
      body: ListView(
        padding: const EdgeInsets.all(AppTokens.screenPadding),
        children: [
          SurfaceCard(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                Text('ซิงก์จากเครื่องวัด', style: theme.textTheme.titleSmall),
                const SizedBox(height: AppTokens.space1),
                Text(
                  widget.link.available
                      ? 'ค้นหาเครื่องวัดผ่าน Bluetooth'
                      : 'แอปเวอร์ชันนี้ยังเชื่อมเครื่องวัด NPK ผ่าน Bluetooth ไม่ได้ '
                          '(ยังไม่มี firmware ของเครื่องวัดและยังไม่ได้ทดสอบกับอุปกรณ์จริง)',
                  style: theme.textTheme.bodySmall,
                ),
                const SizedBox(height: AppTokens.space2),
                OutlinedButton.icon(
                  onPressed: null,
                  icon: const Icon(Icons.bluetooth_searching),
                  label: const Text('ค้นหาเครื่องวัด (ยังไม่รองรับ)'),
                ),
              ],
            ),
          ),
          const SizedBox(height: AppTokens.space4),
          SectionHeader(title: 'บนเซิร์ฟเวอร์แล้ว'),
          const SizedBox(height: AppTokens.space2),
          FutureBuilder<List<NpkMeasurement>>(
            future: _rows,
            builder: (context, snapshot) {
              if (snapshot.connectionState != ConnectionState.done) {
                return const Center(child: CircularProgressIndicator());
              }
              if (snapshot.hasError) {
                return Column(
                  children: [
                    Text(errorMessageFor(snapshot.error!, snapshot.stackTrace ?? StackTrace.empty, where: 'NpkPage')),
                    TextButton(onPressed: _reload, child: const Text('ลองใหม่')),
                  ],
                );
              }
              final rows = snapshot.data!;
              if (rows.isEmpty) return Text('ยังไม่มีค่าที่ซิงก์ขึ้นเซิร์ฟเวอร์', style: theme.textTheme.bodySmall);
              return Column(
                children: [
                  for (final m in rows)
                    ListTile(
                      contentPadding: EdgeInsets.zero,
                      title: Text(m.readings
                          .map((r) => '${_parameterLabels[r.parameter] ?? r.parameter} ${r.value} ${r.unit}')
                          .join(' · ')),
                      subtitle: Text([
                        'วัดเมื่อ ${formatDayTime(m.measuredAt)}',
                        if (m.latitude != null)
                          'พิกัด ${m.latitude!.toStringAsFixed(5)}, ${m.longitude!.toStringAsFixed(5)}',
                        m.plotId == null ? 'ยังไม่ผูกแปลง' : 'แปลง #${m.plotId}',
                      ].join(' · ')),
                    ),
                ],
              );
            },
          ),
        ],
      ),
    );
  }
}
