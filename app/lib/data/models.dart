import '../core/geo.dart';

/// Models for the REST API v1 (see docs/DATA_CONTRACT.md).

/// Sources of real field data: "device" (a field node publishing directly over MQTT) and the
/// legacy "gateway". Everything else ("simulator", "test") is labelled ข้อมูลจำลอง (AGENTS.md rule 4).
/// Owner decision DEC-1: real ESP32 data is "device"; "test" is for simulated data only.
const realDataSources = {'device', 'gateway'};

bool isRealSource(String? source) => realDataSources.contains(source);

/// One sensor reading. The dashboard's latest values and the History API use the same JSON shape.
class LatestReading {
  const LatestReading({
    required this.sensorType,
    required this.value,
    required this.unit,
    required this.quality,
    required this.source,
    required this.measuredAt,
  });

  final String sensorType;
  final double value;
  final String unit;

  /// "ok" or "suspect" (value outside the plausible physical range).
  final String quality;

  /// "device" (or legacy "gateway") = real field data; "simulator" / "test" = not real.
  final String source;
  final DateTime measuredAt;

  bool get isSuspect => quality == 'suspect';
  bool get isSimulated => !isRealSource(source);

  factory LatestReading.fromJson(Map<String, dynamic> json) => LatestReading(
        sensorType: json['sensor_type'] as String,
        value: (json['value'] as num).toDouble(),
        unit: json['unit'] as String,
        quality: json['quality'] as String,
        source: json['source'] as String,
        measuredAt: DateTime.parse(json['measured_at'] as String),
      );
}

/// The plot a device is in now.
class PlotRef {
  const PlotRef({required this.plotId, required this.name, required this.assignedAt});

  final int plotId;
  final String name;
  final DateTime assignedAt;

  factory PlotRef.fromJson(Map<String, dynamic> json) => PlotRef(
        plotId: json['plot_id'] as int,
        name: json['name'] as String,
        assignedAt: DateTime.parse(json['assigned_at'] as String),
      );
}

/// A device with its latest readings. Connectivity (online/offline), lifecycle and plot assignment
/// are separate facts: a device without a plot is a normal state.
class DeviceLatest {
  const DeviceLatest({
    required this.deviceId,
    required this.displayName,
    required this.status,
    required this.lastSeenAt,
    required this.lastSource,
    required this.readings,
    this.kind = 'field_node',
    this.lifecycleState = 'registered',
    String? connectivity,
    this.owned = true,
    this.plot,
    this.fwVersion,
  }) : connectivity = connectivity ?? status;

  final String deviceId;
  final String? displayName;

  /// "online" or "offline" (computed by the server; kept for older screens).
  final String status;

  /// "online", "offline" or "never_connected".
  final String connectivity;

  /// "field_node", "camera", "npk_portable" or "simulated".
  final String kind;

  /// "unclaimed", "provisioning" (claimed, never connected), "registered" or "disabled".
  final String lifecycleState;

  /// When the server last heard from the device; null if it never connected.
  final DateTime? lastSeenAt;
  final String? lastSource;
  final bool owned;
  final PlotRef? plot;
  final String? fwVersion;
  final List<LatestReading> readings;

  bool get isOnline => connectivity == 'online';
  bool get neverConnected => connectivity == 'never_connected';
  bool get isAssigned => plot != null;
  bool get isSimulated =>
      kind == 'simulated' || (lastSource != null && !isRealSource(lastSource)) || readings.any((r) => r.isSimulated);
  String get title => displayName ?? deviceId;

  factory DeviceLatest.fromJson(Map<String, dynamic> json) => DeviceLatest(
        deviceId: json['device_id'] as String,
        displayName: json['display_name'] as String?,
        status: json['status'] as String,
        connectivity: json['connectivity'] as String?,
        kind: json['kind'] as String? ?? 'field_node',
        lifecycleState: json['lifecycle_state'] as String? ?? 'registered',
        lastSeenAt: json['last_seen_at'] == null ? null : DateTime.parse(json['last_seen_at'] as String),
        lastSource: json['last_source'] as String?,
        owned: json['owned'] as bool? ?? true,
        plot: json['plot'] == null ? null : PlotRef.fromJson(json['plot'] as Map<String, dynamic>),
        fwVersion: json['fw_version'] as String?,
        readings: ((json['readings'] as List<dynamic>?) ?? const [])
            .map((e) => LatestReading.fromJson(e as Map<String, dynamic>))
            .toList(),
      );
}

class DashboardLatest {
  const DashboardLatest({
    required this.serverTime,
    required this.offlineAfterSeconds,
    required this.devices,
  });

  final DateTime serverTime;
  final int offlineAfterSeconds;
  final List<DeviceLatest> devices;

  factory DashboardLatest.fromJson(Map<String, dynamic> json) => DashboardLatest(
        serverTime: DateTime.parse(json['server_time'] as String),
        offlineAfterSeconds: json['offline_after_seconds'] as int,
        devices:
            (json['devices'] as List<dynamic>).map((e) => DeviceLatest.fromJson(e as Map<String, dynamic>)).toList(),
      );
}

/// GET /api/v1/devices/{device_id}/readings (BE-1): readings oldest first.
class ReadingHistory {
  const ReadingHistory({
    required this.deviceId,
    required this.sensorType,
    required this.limit,
    required this.truncated,
    required this.readings,
  });

  final String deviceId;
  final String? sensorType;
  final int limit;

  /// True when the range held more than [limit] readings; [readings] then holds only the newest ones.
  final bool truncated;
  final List<LatestReading> readings;

  bool get isEmpty => readings.isEmpty;
  bool get hasSimulated => readings.any((r) => r.isSimulated);
  int get suspectCount => readings.where((r) => r.isSuspect).length;

  /// This history with the readings of [newer] measured after its newest one appended, and every
  /// reading measured before [since] dropped. Lets a chart keep up by fetching only new readings.
  ReadingHistory extendedWith(ReadingHistory newer, {required DateTime since}) {
    final newest = readings.isEmpty ? null : readings.last.measuredAt;
    return ReadingHistory(
      deviceId: deviceId,
      sensorType: sensorType,
      limit: limit,
      truncated: truncated,
      readings: [
        ...readings,
        ...newer.readings.where((r) => newest == null || r.measuredAt.isAfter(newest)),
      ].where((r) => !r.measuredAt.isBefore(since)).toList(),
    );
  }

  factory ReadingHistory.fromJson(Map<String, dynamic> json) => ReadingHistory(
        deviceId: json['device_id'] as String,
        sensorType: json['sensor_type'] as String?,
        limit: json['limit'] as int,
        truncated: json['truncated'] as bool,
        readings:
            (json['readings'] as List<dynamic>).map((e) => LatestReading.fromJson(e as Map<String, dynamic>)).toList(),
      );
}

// ---------- accounts ----------
class AuthUser {
  const AuthUser({required this.id, required this.email, this.displayName});

  final int id;
  final String email;
  final String? displayName;

  factory AuthUser.fromJson(Map<String, dynamic> json) => AuthUser(
        id: json['id'] as int,
        email: json['email'] as String,
        displayName: json['display_name'] as String?,
      );
}

class LoginResult {
  const LoginResult({required this.token, required this.expiresAt, required this.user});

  final String token;
  final DateTime expiresAt;
  final AuthUser user;

  factory LoginResult.fromJson(Map<String, dynamic> json) => LoginResult(
        token: json['access_token'] as String,
        expiresAt: DateTime.parse(json['expires_at'] as String),
        user: AuthUser.fromJson(json['user'] as Map<String, dynamic>),
      );
}

// ---------- device onboarding ----------
/// What the field node needs to reach the broker. Shown once; the server keeps only a hash of the
/// password. The app passes it to the device during local provisioning and does not store it.
class ProvisioningBundle {
  const ProvisioningBundle({
    required this.deviceId,
    required this.mqttHost,
    required this.mqttPort,
    required this.mqttTls,
    required this.mqttClientId,
    required this.mqttUsername,
    required this.mqttPassword,
    required this.topicPrefix,
    required this.credentialVersion,
  });

  final String deviceId;
  final String? mqttHost;
  final int mqttPort;
  final bool mqttTls;
  final String mqttClientId;
  final String mqttUsername;
  final String mqttPassword;
  final String topicPrefix;
  final int credentialVersion;

  factory ProvisioningBundle.fromJson(Map<String, dynamic> json) => ProvisioningBundle(
        deviceId: json['device_id'] as String,
        mqttHost: json['mqtt_host'] as String?,
        mqttPort: json['mqtt_port'] as int,
        mqttTls: json['mqtt_tls'] as bool,
        mqttClientId: json['mqtt_client_id'] as String,
        mqttUsername: json['mqtt_username'] as String,
        mqttPassword: json['mqtt_password'] as String,
        topicPrefix: json['topic_prefix'] as String,
        credentialVersion: json['credential_version'] as int,
      );
}

class ClaimResult {
  const ClaimResult({required this.device, this.provisioning});

  final DeviceLatest device;

  /// Null for devices that do not use MQTT (portable NPK).
  final ProvisioningBundle? provisioning;

  factory ClaimResult.fromJson(Map<String, dynamic> json) => ClaimResult(
        device: DeviceLatest.fromJson(json['device'] as Map<String, dynamic>),
        provisioning: json['provisioning'] == null
            ? null
            : ProvisioningBundle.fromJson(json['provisioning'] as Map<String, dynamic>),
      );
}

/// Device id and claim code read from a label: "AGT1:{device_id}:{claim_code}" (also accepted
/// without the prefix as "{device_id}:{claim_code}").
class DeviceLabel {
  const DeviceLabel(this.deviceId, this.claimCode);

  final String deviceId;
  final String claimCode;

  static DeviceLabel? tryParse(String text) {
    final parts = text.trim().split(':');
    if (parts.length == 3 && parts[0].toUpperCase() == 'AGT1' && parts[1].isNotEmpty && parts[2].isNotEmpty) {
      return DeviceLabel(parts[1].trim(), parts[2].trim());
    }
    return null;
  }
}

// ---------- plots ----------
class Plot {
  const Plot({
    required this.plotId,
    required this.name,
    required this.ring,
    required this.areaM2,
    required this.deviceIds,
    required this.updatedAt,
  });

  final int plotId;
  final String name;

  /// Boundary as an open ring (the closing point of the GeoJSON ring is dropped), counter-clockwise.
  final List<GeoPoint> ring;
  final double areaM2;
  final List<String> deviceIds;
  final DateTime updatedAt;

  double get areaRai => areaM2 / sqmPerRai;

  factory Plot.fromJson(Map<String, dynamic> json) {
    final coordinates =
        ((json['boundary'] as Map<String, dynamic>)['coordinates'] as List<dynamic>).first as List<dynamic>;
    final closed = coordinates.map((p) => GeoPoint.fromJson(p as List<dynamic>)).toList();
    return Plot(
      plotId: json['plot_id'] as int,
      name: json['name'] as String,
      ring: closed.length > 1 && closed.first == closed.last ? closed.sublist(0, closed.length - 1) : closed,
      areaM2: (json['area_m2'] as num).toDouble(),
      deviceIds: (json['device_ids'] as List<dynamic>).cast<String>(),
      updatedAt: DateTime.parse(json['updated_at'] as String),
    );
  }
}

/// GeoJSON Polygon for the API: one closed ring of [longitude, latitude] positions.
Map<String, dynamic> polygonJson(List<GeoPoint> openRing) => {
      'type': 'Polygon',
      'coordinates': [
        [for (final p in openRing) p.toJson(), if (openRing.isNotEmpty) openRing.first.toJson()],
      ],
    };

class PlotDetail {
  const PlotDetail({required this.plot, required this.devices});

  final Plot plot;
  final List<DeviceLatest> devices;

  factory PlotDetail.fromJson(Map<String, dynamic> json) => PlotDetail(
        plot: Plot.fromJson(json),
        devices:
            (json['devices'] as List<dynamic>).map((e) => DeviceLatest.fromJson(e as Map<String, dynamic>)).toList(),
      );
}

// ---------- cameras ----------
class CameraStatus {
  const CameraStatus({
    required this.reachable,
    required this.auth,
    required this.ptzSupported,
    required this.checkedAt,
    this.errorCode,
  });

  final bool reachable;

  /// "ok", "failed", "no_credentials" or "unknown".
  final String auth;
  final bool? ptzSupported;
  final DateTime checkedAt;
  final String? errorCode;

  factory CameraStatus.fromJson(Map<String, dynamic> json) => CameraStatus(
        reachable: json['reachable'] as bool,
        auth: json['auth'] as String,
        ptzSupported: json['ptz_supported'] as bool?,
        checkedAt: DateTime.parse(json['checked_at'] as String),
        errorCode: json['error_code'] as String?,
      );
}

// ---------- portable NPK ----------
class NpkReading {
  const NpkReading({required this.parameter, required this.value, required this.unit});

  final String parameter;
  final double value;
  final String unit;

  factory NpkReading.fromJson(Map<String, dynamic> json) => NpkReading(
        parameter: json['parameter'] as String,
        value: (json['value'] as num).toDouble(),
        unit: json['unit'] as String,
      );
}

class NpkMeasurement {
  const NpkMeasurement({
    required this.id,
    required this.deviceId,
    required this.measurementId,
    required this.measuredAt,
    required this.readings,
    this.latitude,
    this.longitude,
    this.locationSource,
    this.plotId,
  });

  final int id;
  final String deviceId;
  final String measurementId;
  final DateTime measuredAt;
  final List<NpkReading> readings;
  final double? latitude;
  final double? longitude;

  /// "device_gnss", "phone_gps" or "manual".
  final String? locationSource;
  final int? plotId;

  factory NpkMeasurement.fromJson(Map<String, dynamic> json) => NpkMeasurement(
        id: json['id'] as int,
        deviceId: json['device_id'] as String,
        measurementId: json['measurement_id'] as String,
        measuredAt: DateTime.parse(json['measured_at'] as String),
        readings:
            (json['readings'] as List<dynamic>).map((e) => NpkReading.fromJson(e as Map<String, dynamic>)).toList(),
        latitude: (json['latitude'] as num?)?.toDouble(),
        longitude: (json['longitude'] as num?)?.toDouble(),
        locationSource: json['location_source'] as String?,
        plotId: json['plot_id'] as int?,
      );
}
