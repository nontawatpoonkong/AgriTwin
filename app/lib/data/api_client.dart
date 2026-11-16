import 'dart:async';
import 'dart:convert';

import 'package:flutter/foundation.dart';
import 'package:http/http.dart' as http;

import '../core/geo.dart';
import 'models.dart';

/// A failed API call. [message] is short Thai text for the screen; [detail] keeps the technical
/// reason (exception type and text, HTTP status, the API's error detail) for the log, already
/// passed through [redactForLog], and is never shown to the user. [code] is the API's error code
/// when its detail starts with one (e.g. "self_intersection: ...").
class ApiException implements Exception {
  const ApiException(this.message, {this.detail, this.statusCode, this.code});

  final String message;
  final String? detail;
  final int? statusCode;
  final String? code;

  @override
  String toString() => message;
}

/// The session is missing or expired: the app goes back to the sign-in screen.
class UnauthorizedException extends ApiException {
  const UnauthorizedException(super.message, {super.detail, super.statusCode = 401});
}

/// Shown when something other than an [ApiException] goes wrong while loading data.
const unexpectedErrorMessage = 'เกิดข้อผิดพลาดที่ไม่คาดคิด';

/// Short Thai text to show for [error]. Anything that is not an [ApiException] is written to the
/// log with its stack trace and shown as [unexpectedErrorMessage], so no technical text reaches
/// the screen. [where] names the caller in the log.
String errorMessageFor(Object error, StackTrace stack, {required String where}) {
  if (error is ApiException) return error.message;
  debugPrint('$where: unexpected error: ${redactForLog('$error')}\n$stack');
  return unexpectedErrorMessage;
}

final _urlCredentials = RegExp(r'://[^/\s@]*@');
final _secretQueryValue =
    RegExp(r'([?&][^=&\s]*(?:token|key|secret|pass|auth|sig)[^=&\s]*=)[^&\s]*', caseSensitive: false);

/// [text] made safe for the developer log: `user:password@` in URLs and the values of query
/// parameters whose names look like credentials (token, key, secret, password, auth, signature)
/// become `***`, and anything longer than [maxLength] characters is cut.
String redactForLog(String text, {int maxLength = 300}) {
  final safe = text.replaceAll(_urlCredentials, '://***@').replaceAllMapped(_secretQueryValue, (m) => '${m[1]}***');
  return safe.length > maxLength ? '${safe.substring(0, maxLength)}…' : safe;
}

/// What the dashboard needs. Tests provide a fake implementation.
abstract class DashboardSource {
  Future<DashboardLatest> fetchDashboard();
}

/// What the sensor page needs: history (BE-1 History API) and one device's latest values.
/// Tests provide a fake implementation.
abstract class HistorySource {
  /// Readings of [sensorType] on [deviceId] measured at or after [from] (and before [to] if given),
  /// oldest first. [limit] defaults to the largest page the API accepts.
  Future<ReadingHistory> fetchHistory({
    required String deviceId,
    required String sensorType,
    required DateTime from,
    DateTime? to,
    int? limit,
  });

  /// Status and latest value per sensor of one device (GET /api/v1/devices/{id}/latest).
  Future<DeviceLatest> fetchDeviceLatest(String deviceId);
}

/// Sign-in. Tests provide a fake implementation.
abstract class AuthApi {
  Future<LoginResult> login(String email, String password);
  Future<void> logout();
}

/// Device-first onboarding and management. No farm or plot is needed to add a device.
abstract class DeviceApi {
  Future<ClaimResult> claimDevice({required String deviceId, required String claimCode, String? displayName});
  Future<DeviceLatest> renameDevice(String deviceId, String? displayName);
  Future<DeviceLatest> assignPlot(String deviceId, int plotId);
  Future<DeviceLatest> unassignPlot(String deviceId);
}

/// Plot boundaries (GeoJSON polygons in WGS84) drawn after a device exists.
abstract class PlotApi {
  Future<List<Plot>> fetchPlots();
  Future<PlotDetail> fetchPlot(int plotId);
  Future<Plot> createPlot({required String name, required List<GeoPoint> ring, String? deviceId});
  Future<Plot> updatePlot(int plotId, {String? name, List<GeoPoint>? ring});
}

/// Camera status and pan/tilt through the backend (the app never holds camera credentials).
abstract class CameraApi {
  Future<CameraStatus> cameraStatus(String deviceId);

  /// [action] is "move" (with [pan]/[tilt] speeds from -1 to 1) or "stop".
  Future<void> ptz(String deviceId, {required String action, double pan = 0, double tilt = 0});
}

/// Portable NPK measurements already uploaded to the server.
abstract class NpkApi {
  Future<List<NpkMeasurement>> fetchNpkMeasurements({String? deviceId});
}

class AgriTwinApi implements DashboardSource, HistorySource, AuthApi, DeviceApi, PlotApi, CameraApi, NpkApi {
  AgriTwinApi({required this.baseUrl, http.Client? client, this.onUnauthorized}) : _client = client ?? http.Client();

  final String baseUrl;
  final http.Client _client;

  /// Bearer token of the signed-in user; null before sign-in.
  String? token;

  /// Called when the server says the session is missing or expired.
  void Function()? onUnauthorized;

  static const Duration _timeout = Duration(seconds: 8);

  /// Largest page the History API accepts (docs/DATA_CONTRACT.md).
  static const int maxHistoryLimit = 5000;

  Uri _uri(String path, [Map<String, String>? query]) => Uri.parse('$baseUrl$path').replace(queryParameters: query);

  String _seg(String value) => Uri.encodeComponent(value);

  // ---------- telemetry reads ----------
  @override
  Future<DashboardLatest> fetchDashboard() async {
    final uri = _uri('/api/v1/dashboard/latest');
    return _parse('GET', uri, await _json('GET', uri), (j) => DashboardLatest.fromJson(j as Map<String, dynamic>));
  }

  @override
  Future<ReadingHistory> fetchHistory({
    required String deviceId,
    required String sensorType,
    required DateTime from,
    DateTime? to,
    int? limit,
  }) async {
    final uri = _uri('/api/v1/devices/${_seg(deviceId)}/readings', {
      'sensor_type': sensorType,
      'from': from.toUtc().toIso8601String(),
      if (to != null) 'to': to.toUtc().toIso8601String(),
      'limit': '${limit ?? maxHistoryLimit}',
    });
    return _parse('GET', uri, await _json('GET', uri), (j) => ReadingHistory.fromJson(j as Map<String, dynamic>));
  }

  @override
  Future<DeviceLatest> fetchDeviceLatest(String deviceId) async {
    final uri = _uri('/api/v1/devices/${_seg(deviceId)}/latest');
    return _parse('GET', uri, await _json('GET', uri), (j) => DeviceLatest.fromJson(j as Map<String, dynamic>));
  }

  // ---------- accounts ----------
  @override
  Future<LoginResult> login(String email, String password) async {
    final uri = _uri('/api/v1/auth/login');
    final json = await _json('POST', uri,
        body: {'email': email, 'password': password},
        messages: {401: 'อีเมลหรือรหัสผ่านไม่ถูกต้อง'},
        signOutOn401: false);
    final result = _parse('POST', uri, json, (j) => LoginResult.fromJson(j as Map<String, dynamic>));
    token = result.token;
    return result;
  }

  @override
  Future<void> logout() async {
    try {
      await _json('POST', _uri('/api/v1/auth/logout'), signOutOn401: false);
    } on ApiException {
      // Signing out locally is enough when the server is unreachable or the session already ended.
    } finally {
      token = null;
    }
  }

  // ---------- devices ----------
  @override
  Future<ClaimResult> claimDevice({required String deviceId, required String claimCode, String? displayName}) async {
    final uri = _uri('/api/v1/devices/claim');
    final json = await _json('POST', uri, body: {
      'device_id': deviceId,
      'claim_code': claimCode,
      if (displayName != null && displayName.trim().isNotEmpty) 'display_name': displayName.trim(),
    }, messages: {
      403: 'รหัสอุปกรณ์หรือรหัสยืนยันไม่ถูกต้อง',
      422: 'รูปแบบรหัสอุปกรณ์หรือรหัสยืนยันไม่ถูกต้อง',
      429: 'กรอกรหัสผิดหลายครั้ง กรุณารอ 15 นาทีแล้วลองใหม่',
    });
    return _parse('POST', uri, json, (j) => ClaimResult.fromJson(j as Map<String, dynamic>));
  }

  @override
  Future<DeviceLatest> renameDevice(String deviceId, String? displayName) async {
    final uri = _uri('/api/v1/devices/${_seg(deviceId)}');
    return _parse('PATCH', uri, await _json('PATCH', uri, body: {'display_name': displayName}),
        (j) => DeviceLatest.fromJson(j as Map<String, dynamic>));
  }

  @override
  Future<DeviceLatest> assignPlot(String deviceId, int plotId) async {
    final uri = _uri('/api/v1/devices/${_seg(deviceId)}/plot');
    return _parse('PUT', uri, await _json('PUT', uri, body: {'plot_id': plotId}),
        (j) => DeviceLatest.fromJson(j as Map<String, dynamic>));
  }

  @override
  Future<DeviceLatest> unassignPlot(String deviceId) async {
    final uri = _uri('/api/v1/devices/${_seg(deviceId)}/plot');
    return _parse('DELETE', uri, await _json('DELETE', uri), (j) => DeviceLatest.fromJson(j as Map<String, dynamic>));
  }

  // ---------- plots ----------
  @override
  Future<List<Plot>> fetchPlots() async {
    final uri = _uri('/api/v1/plots');
    return _parse('GET', uri, await _json('GET', uri),
        (j) => (j as List<dynamic>).map((e) => Plot.fromJson(e as Map<String, dynamic>)).toList());
  }

  @override
  Future<PlotDetail> fetchPlot(int plotId) async {
    final uri = _uri('/api/v1/plots/$plotId');
    return _parse('GET', uri, await _json('GET', uri), (j) => PlotDetail.fromJson(j as Map<String, dynamic>));
  }

  @override
  Future<Plot> createPlot({required String name, required List<GeoPoint> ring, String? deviceId}) async {
    final uri = _uri('/api/v1/plots');
    final json = await _json('POST', uri,
        body: {'name': name, 'boundary': polygonJson(ring), if (deviceId != null) 'device_id': deviceId},
        messages: _plotMessages);
    return _parse('POST', uri, json, (j) => Plot.fromJson(j as Map<String, dynamic>));
  }

  @override
  Future<Plot> updatePlot(int plotId, {String? name, List<GeoPoint>? ring}) async {
    final uri = _uri('/api/v1/plots/$plotId');
    final json = await _json('PATCH', uri,
        body: {if (name != null) 'name': name, if (ring != null) 'boundary': polygonJson(ring)},
        messages: _plotMessages);
    return _parse('PATCH', uri, json, (j) => Plot.fromJson(j as Map<String, dynamic>));
  }

  static const _plotMessages = {422: 'ขอบเขตแปลงไม่ถูกต้อง'};

  // ---------- cameras ----------
  @override
  Future<CameraStatus> cameraStatus(String deviceId) async {
    final uri = _uri('/api/v1/cameras/${_seg(deviceId)}/status');
    return _parse('GET', uri, await _json('GET', uri), (j) => CameraStatus.fromJson(j as Map<String, dynamic>));
  }

  @override
  Future<void> ptz(String deviceId, {required String action, double pan = 0, double tilt = 0}) async {
    await _json('POST', _uri('/api/v1/cameras/${_seg(deviceId)}/ptz'), body: {
      'action': action,
      if (action == 'move') ...{'pan': pan, 'tilt': tilt}
    }, messages: {
      409: 'กล้องยังไม่รองรับคำสั่งนี้ หรือยังไม่ได้ตั้งบัญชีกล้องบนเซิร์ฟเวอร์',
      502: 'กล้องปฏิเสธคำสั่ง (ตรวจบัญชีกล้อง)',
      504: 'ติดต่อกล้องไม่ได้ (ตรวจกล้องและ VPN)',
    });
  }

  // ---------- NPK ----------
  @override
  Future<List<NpkMeasurement>> fetchNpkMeasurements({String? deviceId}) async {
    final uri = _uri('/api/v1/npk/measurements', {if (deviceId != null) 'device_id': deviceId});
    return _parse('GET', uri, await _json('GET', uri),
        (j) => (j as List<dynamic>).map((e) => NpkMeasurement.fromJson(e as Map<String, dynamic>)).toList());
  }

  // ---------- plumbing ----------
  T _parse<T>(String method, Uri uri, Object? json, T Function(Object? json) fromJson) {
    try {
      return fromJson(json);
    } on Object catch (e) {
      throw _failure(method, uri, 'ข้อมูลจากเซิร์ฟเวอร์ไม่ตรงกับสัญญา API', _withoutSource(e));
    }
  }

  static const _defaultMessages = {
    403: 'ไม่มีสิทธิ์ทำรายการนี้',
    404: 'ไม่พบข้อมูล',
    409: 'ทำรายการนี้ไม่ได้ในสถานะปัจจุบัน',
    422: 'ข้อมูลไม่ถูกต้อง',
    503: 'บริการนี้ยังไม่ได้ตั้งค่าบนเซิร์ฟเวอร์',
  };

  Future<Object?> _json(
    String method,
    Uri uri, {
    Object? body,
    Map<int, String> messages = const {},
    bool signOutOn401 = true,
  }) async {
    final res = await _send(method, uri, body);
    if (res.statusCode == 401) {
      final message = messages[401] ?? 'กรุณาเข้าสู่ระบบอีกครั้ง';
      final failure = _failure(method, uri, message, 'HTTP 401, ${_errorBody(res)}');
      if (signOutOn401) onUnauthorized?.call();
      throw UnauthorizedException(failure.message, detail: failure.detail);
    }
    if (res.statusCode == 204) return null;
    if (res.statusCode < 200 || res.statusCode >= 300) {
      final message = messages[res.statusCode] ??
          (method == 'GET' ? null : _defaultMessages[res.statusCode]) ??
          'เซิร์ฟเวอร์ตอบกลับรหัส ${res.statusCode}';
      final failure = _failure(method, uri, message, 'HTTP ${res.statusCode}, ${_errorBody(res)}');
      throw ApiException(failure.message, detail: failure.detail, statusCode: res.statusCode, code: _errorCode(res));
    }
    try {
      // Decode bytes as UTF-8 explicitly: the server sends "°C" and may omit the charset.
      return jsonDecode(utf8.decode(res.bodyBytes));
    } on Object catch (e) {
      throw _failure(method, uri, 'อ่านข้อมูลจากเซิร์ฟเวอร์ไม่ได้', _withoutSource(e));
    }
  }

  /// The API's error code, from a detail like "self_intersection: edges 0 and 2 cross".
  static String? _errorCode(http.Response res) {
    try {
      final json = jsonDecode(utf8.decode(res.bodyBytes));
      final detail = json is Map<String, dynamic> ? json['detail'] : null;
      if (detail is String) {
        final match = RegExp(r'^([a-z_]+): ').firstMatch(detail);
        return match?.group(1);
      }
    } on Object {
      // Not the API's JSON error format.
    }
    return null;
  }

  /// What the log may say about an error response: the `detail` field of the API's own JSON
  /// errors (FastAPI), otherwise only the size and content type. A page from a proxy or a Wi-Fi
  /// login portal can hold anything, so its text is not copied.
  static String _errorBody(http.Response res) {
    try {
      final json = jsonDecode(utf8.decode(res.bodyBytes));
      if (json is Map<String, dynamic> && json.containsKey('detail')) return 'detail: ${json['detail']}';
    } on Object {
      // Not the API's JSON error format.
    }
    return '${res.bodyBytes.length} bytes of ${res.headers['content-type'] ?? 'unknown content type'}';
  }

  /// The exception without the text it failed on: a FormatException carries the response it was
  /// parsing, which must not reach the log.
  static String _withoutSource(Object e) =>
      e is FormatException ? 'FormatException: ${e.message} (offset ${e.offset})' : '$e';

  Map<String, String> _headers({required bool hasBody}) => {
        'Accept': 'application/json',
        if (hasBody) 'Content-Type': 'application/json; charset=utf-8',
        if (token != null) 'Authorization': 'Bearer $token',
      };

  Future<http.Response> _send(String method, Uri uri, Object? body) async {
    try {
      if (method == 'GET') return await _getRetryingOnce(uri);
      final request = http.Request(method, uri)..headers.addAll(_headers(hasBody: body != null));
      if (body != null) request.bodyBytes = utf8.encode(jsonEncode(body));
      return await http.Response.fromStream(await _client.send(request).timeout(_timeout));
    } on TimeoutException {
      throw _failure(method, uri, 'เซิร์ฟเวอร์ไม่ตอบสนอง (หมดเวลา)', 'no response within ${_timeout.inSeconds} s');
    } on Object catch (e) {
      throw _failure(method, uri, 'เชื่อมต่อเซิร์ฟเวอร์ไม่ได้', '$e');
    }
  }

  /// Logs the technical reason of a failed call (console of `flutter run`, or `adb logcat -s flutter`
  /// on Android) and returns the exception whose short [message] the screens show. The URL and the
  /// reason go through [redactForLog] first.
  ApiException _failure(String method, Uri uri, String message, String detail) {
    final safeDetail = redactForLog(detail);
    debugPrint('AgriTwinApi: $method ${redactForLog('$uri')} failed: $safeDetail');
    return ApiException(message, detail: safeDetail);
  }

  /// GET is idempotent, so one connection-level failure is retried on a new connection.
  ///
  /// The app polls every 5 s and uvicorn closes idle keep-alive connections after 5 s, so a
  /// poll can go out on a connection the server is closing ("Connection closed before full
  /// header was received"). Browsers retry this case on their own; dart:io (Android, desktop)
  /// does not. Timeouts and HTTP error statuses are not retried. Other methods are never retried.
  Future<http.Response> _getRetryingOnce(Uri uri) async {
    final headers = _headers(hasBody: false);
    try {
      return await _client.get(uri, headers: headers).timeout(_timeout);
    } on http.ClientException {
      return await _client.get(uri, headers: headers).timeout(_timeout);
    }
  }

  void close() => _client.close();
}
