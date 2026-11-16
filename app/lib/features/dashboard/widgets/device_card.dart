import 'package:flutter/material.dart';

import '../../../core/format.dart';
import '../../../core/sensor_catalog.dart';
import '../../../core/theme/tokens.dart';
import '../../../core/widgets/simulated_badge.dart';
import '../../../core/widgets/ui_parts.dart';
import '../../../data/models.dart';
import 'sensor_tile.dart';

/// Thai label for lifecycle states worth pointing out (none for a normal registered device).
String? lifecycleLabel(String state) => switch (state) {
      'provisioning' => 'รอเชื่อมต่อครั้งแรก',
      'disabled' => 'ปิดใช้งานแล้ว',
      'unclaimed' => 'ยังไม่มีเจ้าของ',
      _ => null,
    };

/// Small grey chip used for plot and lifecycle information.
class DeviceChip extends StatelessWidget {
  const DeviceChip({super.key, required this.icon, required this.label});

  final IconData icon;
  final String label;

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: AppTokens.space2, vertical: AppTokens.chipPadV),
      decoration: BoxDecoration(
        color: AppTokens.chipNeutralBg,
        borderRadius: BorderRadius.circular(AppTokens.radiusChip),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          Icon(icon, size: 12, color: AppTokens.chipNeutralFg),
          const SizedBox(width: AppTokens.space1),
          Flexible(
            child: Text(
              label,
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
              style: const TextStyle(
                color: AppTokens.chipNeutralFg,
                fontSize: AppTokens.fontCaption,
                fontWeight: FontWeight.w600,
                height: 1.2,
              ),
            ),
          ),
        ],
      ),
    );
  }
}

/// One device on the dashboard: name, status, freshness, its plot (or that it has none yet), the
/// "ข้อมูลจำลอง" label when it is not real field data, and its sensor cards two per row (three on
/// wide screens).
class DeviceCard extends StatelessWidget {
  const DeviceCard({
    super.key,
    required this.device,
    required this.serverTime,
    this.onOpenHistory,
    this.onOpenDevice,
  });

  final DeviceLatest device;
  final DateTime serverTime;

  /// Opens the chart of one reading's sensor; cards are not tappable when null.
  final void Function(LatestReading reading)? onOpenHistory;

  /// Opens the device page (plot assignment, settings); the title is not tappable when null.
  final VoidCallback? onOpenDevice;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final readings = [...device.readings]..sort((a, b) => sensorRank(a.sensorType).compareTo(sensorRank(b.sensorType)));

    return Padding(
      padding: const EdgeInsets.only(bottom: AppTokens.space4),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              const Icon(Icons.sensors, size: 18, color: AppTokens.primary),
              const SizedBox(width: AppTokens.gapTight),
              Expanded(
                flex: 2,
                child: InkWell(
                  onTap: onOpenDevice,
                  child: Row(
                    children: [
                      Flexible(
                        child: Text(
                          device.title,
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          style: theme.textTheme.titleMedium?.copyWith(fontSize: AppTokens.fontBody),
                        ),
                      ),
                      if (onOpenDevice != null)
                        const Icon(Icons.chevron_right, size: 18, color: AppTokens.textSecondary),
                    ],
                  ),
                ),
              ),
              const SizedBox(width: AppTokens.space2),
              Flexible(
                child: Align(
                  alignment: Alignment.centerRight,
                  child: StatusDotLabel(online: device.isOnline),
                ),
              ),
            ],
          ),
          const SizedBox(height: AppTokens.space1),
          Wrap(
            spacing: AppTokens.space2,
            runSpacing: AppTokens.space1,
            crossAxisAlignment: WrapCrossAlignment.center,
            children: [
              Text(
                device.lastSeenAt == null
                    ? 'ยังไม่เคยเชื่อมต่อ'
                    : 'อัปเดตล่าสุด ${formatAge(serverTime.difference(device.lastSeenAt!))}',
                style: theme.textTheme.labelSmall,
              ),
              DeviceChip(
                icon: device.isAssigned ? Icons.map_outlined : Icons.layers_clear_outlined,
                label: device.isAssigned ? 'แปลง: ${device.plot!.name}' : 'ยังไม่ผูกแปลง',
              ),
              if (lifecycleLabel(device.lifecycleState) != null)
                DeviceChip(icon: Icons.info_outline, label: lifecycleLabel(device.lifecycleState)!),
              if (device.isSimulated) const SimulatedBadge(),
            ],
          ),
          const SizedBox(height: AppTokens.space2),
          if (readings.isEmpty)
            Text('ยังไม่มีค่าจากเซนเซอร์', style: theme.textTheme.bodySmall)
          else
            LayoutBuilder(
              builder: (context, constraints) {
                final columns = constraints.maxWidth >= AppTokens.wideBreakpoint ? 3 : 2;
                final tileWidth = (constraints.maxWidth - AppTokens.space2 * (columns - 1)) / columns;
                return Wrap(
                  spacing: AppTokens.space2,
                  runSpacing: AppTokens.space2,
                  children: [
                    for (final r in readings)
                      SizedBox(
                        width: tileWidth,
                        child: SensorTile(
                          reading: r,
                          onTap: onOpenHistory == null ? null : () => onOpenHistory!(r),
                        ),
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
