import 'package:agritwin_app/core/geo.dart';
import 'package:agritwin_app/data/api_client.dart';
import 'package:agritwin_app/data/models.dart';

/// JSON shaped like a DeviceOut of the API (device-first fields).
Map<String, dynamic> deviceJson({
  String id = 'node-0001',
  String kind = 'field_node',
  String lifecycle = 'provisioning',
  String connectivity = 'never_connected',
  Map<String, dynamic>? plot,
  String? lastSource,
  String? lastSeenAt,
  List<Map<String, dynamic>> readings = const [],
}) =>
    {
      'device_id': id,
      'display_name': null,
      'kind': kind,
      'lifecycle_state': lifecycle,
      'connectivity': connectivity,
      'status': connectivity == 'online' ? 'online' : 'offline',
      'last_seen_at': lastSeenAt,
      'last_source': lastSource,
      'fw_version': null,
      'owned': true,
      'plot': plot,
      'readings': readings,
    };

DeviceLatest device({String id = 'node-0001', String kind = 'field_node', PlotRef? plot}) => DeviceLatest.fromJson(
      deviceJson(
        id: id,
        kind: kind,
        plot: plot == null
            ? null
            : {'plot_id': plot.plotId, 'name': plot.name, 'assigned_at': plot.assignedAt.toIso8601String()},
      ),
    );

const square = [
  GeoPoint(100.500, 13.750),
  GeoPoint(100.501, 13.750),
  GeoPoint(100.501, 13.751),
  GeoPoint(100.500, 13.751),
];

Plot plot({int id = 7, String name = 'แปลงข้าวโพด', List<String> deviceIds = const []}) => Plot(
      plotId: id,
      name: name,
      ring: square,
      areaM2: ringAreaM2(square),
      deviceIds: deviceIds,
      updatedAt: DateTime.utc(2026, 11, 16),
    );

class FakeDeviceApi implements DeviceApi {
  final calls = <String>[];
  Object? claimError;
  DeviceLatest current = device();

  @override
  Future<ClaimResult> claimDevice({required String deviceId, required String claimCode, String? displayName}) async {
    calls.add('claim $deviceId $claimCode');
    if (claimError != null) throw claimError!;
    return ClaimResult(
      device: device(id: deviceId),
      provisioning: ProvisioningBundle(
        deviceId: deviceId,
        mqttHost: '10.88.0.2',
        mqttPort: 8883,
        mqttTls: true,
        mqttClientId: deviceId,
        mqttUsername: deviceId,
        mqttPassword: 'one-time-test-password',
        topicPrefix: 'agritwin/prod/devices/$deviceId',
        credentialVersion: 1,
      ),
    );
  }

  @override
  Future<DeviceLatest> renameDevice(String deviceId, String? displayName) async {
    calls.add('rename $deviceId $displayName');
    return current;
  }

  @override
  Future<DeviceLatest> assignPlot(String deviceId, int plotId) async {
    calls.add('assign $deviceId $plotId');
    current = device(
        id: deviceId, plot: PlotRef(plotId: plotId, name: 'แปลง $plotId', assignedAt: DateTime.utc(2026, 11, 16)));
    return current;
  }

  @override
  Future<DeviceLatest> unassignPlot(String deviceId) async {
    calls.add('unassign $deviceId');
    current = device(id: deviceId);
    return current;
  }
}

class FakePlotApi implements PlotApi {
  final created = <({String name, List<GeoPoint> ring, String? deviceId})>[];
  final updated = <({int id, String? name, List<GeoPoint>? ring})>[];
  List<Plot> plots = [];
  Object? saveError;

  @override
  Future<List<Plot>> fetchPlots() async => plots;

  @override
  Future<PlotDetail> fetchPlot(int plotId) async =>
      PlotDetail(plot: plots.firstWhere((p) => p.plotId == plotId), devices: const []);

  @override
  Future<Plot> createPlot({required String name, required List<GeoPoint> ring, String? deviceId}) async {
    if (saveError != null) throw saveError!;
    created.add((name: name, ring: ring, deviceId: deviceId));
    return plot(name: name, deviceIds: [if (deviceId != null) deviceId]);
  }

  @override
  Future<Plot> updatePlot(int plotId, {String? name, List<GeoPoint>? ring}) async {
    updated.add((id: plotId, name: name, ring: ring));
    return plot(id: plotId, name: name ?? 'x');
  }
}

class FakeHistory implements HistorySource {
  FakeHistory(this.deviceApi);

  final FakeDeviceApi deviceApi;

  @override
  Future<DeviceLatest> fetchDeviceLatest(String deviceId) async => deviceApi.current;

  @override
  Future<ReadingHistory> fetchHistory({
    required String deviceId,
    required String sensorType,
    required DateTime from,
    DateTime? to,
    int? limit,
  }) async =>
      ReadingHistory(deviceId: deviceId, sensorType: sensorType, limit: 5000, truncated: false, readings: const []);
}

class FakeCameraApi implements CameraApi {
  FakeCameraApi(this.status);

  CameraStatus status;
  final ptzCalls = <String>[];
  Object? ptzError;

  @override
  Future<CameraStatus> cameraStatus(String deviceId) async => status;

  @override
  Future<void> ptz(String deviceId, {required String action, double pan = 0, double tilt = 0}) async {
    ptzCalls.add(action == 'stop' ? 'stop' : 'move $pan $tilt');
    if (ptzError != null) throw ptzError!;
  }
}

class FakeAuthApi implements AuthApi {
  bool loggedOut = false;

  @override
  Future<LoginResult> login(String email, String password) async {
    if (password != 'correct horse battery staple') {
      throw const ApiException('อีเมลหรือรหัสผ่านไม่ถูกต้อง', statusCode: 401);
    }
    return LoginResult(
      token: 'test-token',
      expiresAt: DateTime.utc(2026, 11, 23),
      user: AuthUser(id: 1, email: email),
    );
  }

  @override
  Future<void> logout() async => loggedOut = true;
}
