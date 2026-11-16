import 'dart:convert';

import 'package:agritwin_app/data/api_client.dart';
import 'package:agritwin_app/data/models.dart';
import 'package:agritwin_app/features/auth/auth_controller.dart';
import 'package:agritwin_app/features/auth/login_page.dart';
import 'package:agritwin_app/features/cameras/camera_viewer_page.dart';
import 'package:agritwin_app/features/devices/add_device_page.dart';
import 'package:agritwin_app/features/devices/device_detail_page.dart';
import 'package:agritwin_app/features/npk/npk_page.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

import 'device_first_fakes.dart';

void main() {
  void tallScreen(WidgetTester tester) {
    tester.view.physicalSize = const Size(800, 1800);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
  }

  group('sign in', () {
    testWidgets('wrong password shows the reason; the right one signs in', (tester) async {
      final auth = AuthController(FakeAuthApi());
      await tester.pumpWidget(MaterialApp(home: LoginPage(controller: auth)));

      await tester.enterText(find.byKey(const ValueKey('login-email')), 'alice@example.test');
      await tester.enterText(find.byKey(const ValueKey('login-password')), 'nope');
      await tester.tap(find.text('เข้าสู่ระบบ').last);
      await tester.pumpAndSettle();
      expect(find.text('อีเมลหรือรหัสผ่านไม่ถูกต้อง'), findsOneWidget);
      expect(auth.signedIn, isFalse);

      await tester.enterText(find.byKey(const ValueKey('login-password')), 'correct horse battery staple');
      await tester.tap(find.text('เข้าสู่ระบบ').last);
      await tester.pumpAndSettle();
      expect(auth.signedIn, isTrue);
      expect(auth.user!.email, 'alice@example.test');
    });

    test('an expired session signs the user out and says why', () async {
      final auth = AuthController(FakeAuthApi());
      await auth.signIn('alice@example.test', 'correct horse battery staple');
      auth.expire();
      expect(auth.signedIn, isFalse);
      expect(auth.sessionExpired, isTrue);
    });
  });

  group('API client (device-first endpoints)', () {
    test('sends the bearer token, claims a device and posts a closed [lon, lat] ring', () async {
      final requests = <http.Request>[];
      final api = AgriTwinApi(
        baseUrl: 'http://api.test',
        client: MockClient((request) async {
          requests.add(request);
          if (request.url.path == '/api/v1/auth/login') {
            return http.Response(
                jsonEncode({
                  'access_token': 'tok-123',
                  'token_type': 'bearer',
                  'expires_at': '2026-11-23T00:00:00Z',
                  'user': {'id': 1, 'email': 'a@example.test', 'display_name': null},
                }),
                200);
          }
          if (request.url.path == '/api/v1/devices/claim') {
            return http.Response(jsonEncode({'device': deviceJson(), 'provisioning': null}), 200);
          }
          return http.Response(
              jsonEncode({
                'plot_id': 1,
                'name': 'A',
                'boundary': {
                  'type': 'Polygon',
                  'coordinates': [
                    [
                      for (final p in [...square, square.first]) p.toJson()
                    ]
                  ]
                },
                'area_m2': 12000.0,
                'device_ids': ['node-0001'],
                'updated_at': '2026-11-16T00:00:00Z',
              }),
              201);
        }),
      );

      await api.login('a@example.test', 'pw');
      final claimed = await api.claimDevice(deviceId: 'node-0001', claimCode: 'ABCD-EFGH-JKMN');
      final created = await api.createPlot(name: 'A', ring: square, deviceId: 'node-0001');

      expect(requests[1].headers['Authorization'], 'Bearer tok-123');
      expect(jsonDecode(requests[1].body), {'device_id': 'node-0001', 'claim_code': 'ABCD-EFGH-JKMN'});
      expect(claimed.device.plot, isNull);
      final ring = (jsonDecode(requests[2].body)['boundary']['coordinates'] as List).first as List;
      expect(ring.first, ring.last);
      expect(ring.first, [100.5, 13.75]); // longitude first (GeoJSON)
      expect(created.ring, square);
    });

    test('401 on a signed-in call reports the expired session', () async {
      var expired = 0;
      final api = AgriTwinApi(
        baseUrl: 'http://api.test',
        client: MockClient((_) async => http.Response('{"detail": "session expired or invalid"}', 401)),
        onUnauthorized: () => expired++,
      );
      await expectLater(api.fetchPlots(), throwsA(isA<UnauthorizedException>()));
      expect(expired, 1);
    });

    test('the API error code is kept for the screens', () async {
      final api = AgriTwinApi(
        baseUrl: 'http://api.test',
        client: MockClient((_) async => http.Response('{"detail": "self_intersection: edges 0 and 2 cross"}', 422)),
      );
      await expectLater(
        api.createPlot(name: 'x', ring: square),
        throwsA(isA<ApiException>().having((e) => e.code, 'code', 'self_intersection')),
      );
    });

    test('a label line fills device id and claim code', () {
      final label = DeviceLabel.tryParse(' AGT1:node-0001:K7Q2-M9XD-PL4A ');
      expect(label!.deviceId, 'node-0001');
      expect(label.claimCode, 'K7Q2-M9XD-PL4A');
      expect(DeviceLabel.tryParse('node-0001'), isNull);
    });
  });

  group('Add Device', () {
    testWidgets('claims without farm or plot and offers to draw a plot', (tester) async {
      tallScreen(tester);
      final devices = FakeDeviceApi();
      await tester.pumpWidget(MaterialApp(home: AddDevicePage(deviceApi: devices, plotApi: FakePlotApi())));

      expect(find.text('สแกน QR (ยังไม่รองรับในแอปเวอร์ชันนี้)'), findsOneWidget);
      await tester.enterText(find.byKey(const ValueKey('add-device-id')), 'AGT1:node-0001:K7Q2-M9XD-PL4A');
      await tester.pump();
      await tester.tap(find.text('ยืนยันอุปกรณ์'));
      await tester.pumpAndSettle();

      expect(devices.calls, ['claim node-0001 K7Q2-M9XD-PL4A']);
      expect(find.textContaining('ยังไม่ผูกกับแปลงใด'), findsOneWidget);
      expect(find.text('กำหนดขอบเขตแปลงตอนนี้'), findsOneWidget);
      expect(find.textContaining('ยังส่งการตั้งค่า Wi-Fi ให้อุปกรณ์ไม่ได้'), findsOneWidget);
      expect(find.text('one-time-test-password'), findsNothing); // hidden until asked for
      await tester.tap(find.text('แสดงข้อมูลสำหรับตั้งค่าอุปกรณ์ (แสดงครั้งเดียว)'));
      await tester.pumpAndSettle();
      expect(find.text('one-time-test-password'), findsOneWidget);
    });

    testWidgets('a wrong code shows the short reason', (tester) async {
      tallScreen(tester);
      final devices = FakeDeviceApi()
        ..claimError = const ApiException('รหัสอุปกรณ์หรือรหัสยืนยันไม่ถูกต้อง', statusCode: 403);
      await tester.pumpWidget(MaterialApp(home: AddDevicePage(deviceApi: devices)));
      await tester.enterText(find.byKey(const ValueKey('add-device-id')), 'node-0001');
      await tester.enterText(find.byKey(const ValueKey('add-device-code')), 'WRONG-CODE');
      await tester.tap(find.text('ยืนยันอุปกรณ์'));
      await tester.pumpAndSettle();
      expect(find.text('รหัสอุปกรณ์หรือรหัสยืนยันไม่ถูกต้อง'), findsOneWidget);
    });
  });

  group('Device detail', () {
    Future<FakeDeviceApi> open(WidgetTester tester, {DeviceLatest? current, List<Plot> plots = const []}) async {
      tallScreen(tester);
      final devices = FakeDeviceApi();
      if (current != null) devices.current = current;
      final plotApi = FakePlotApi()..plots = plots;
      await tester.pumpWidget(MaterialApp(
        home: DeviceDetailPage(
          deviceId: devices.current.deviceId,
          source: FakeHistory(devices),
          deviceApi: devices,
          plotApi: plotApi,
          cameraApi: FakeCameraApi(
              CameraStatus(reachable: true, auth: 'ok', ptzSupported: true, checkedAt: DateTime.utc(2026))),
          pollInterval: const Duration(hours: 1),
          showBaseMap: false,
        ),
      ));
      await tester.pumpAndSettle();
      return devices;
    }

    testWidgets('an unassigned device is a normal state with plot actions', (tester) async {
      await open(tester);
      expect(find.text('ยังไม่ผูกแปลง อุปกรณ์ส่งข้อมูลได้ตามปกติ'), findsOneWidget);
      expect(find.text('ยังไม่เคยเชื่อมต่อ'), findsOneWidget);
      expect(find.text('รอเชื่อมต่อครั้งแรก'), findsOneWidget);
      expect(find.text('กำหนดขอบเขตแปลง'), findsOneWidget);
    });

    testWidgets('pick an existing plot, then unassign', (tester) async {
      final devices = await open(tester, plots: [plot()]);
      await tester.tap(find.text('เลือกแปลงที่มีอยู่'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('แปลงข้าวโพด'));
      await tester.pumpAndSettle();
      expect(devices.calls, ['assign node-0001 7']);
      expect(find.text('แปลง 7'), findsOneWidget);

      await tester.tap(find.text('ยกเลิกการผูกแปลง'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('ยกเลิกการผูก'));
      await tester.pumpAndSettle();
      expect(devices.calls.last, 'unassign node-0001');
      expect(find.text('ยังไม่ผูกแปลง อุปกรณ์ส่งข้อมูลได้ตามปกติ'), findsOneWidget);
    });

    testWidgets('a camera device offers the camera page', (tester) async {
      await open(tester, current: device(id: 'cam-01', kind: 'camera'));
      expect(find.text('ดูกล้อง'), findsOneWidget);
    });
  });

  group('Camera viewer', () {
    testWidgets('press and hold moves, release stops; no live video is pretended', (tester) async {
      tallScreen(tester);
      final api =
          FakeCameraApi(CameraStatus(reachable: true, auth: 'ok', ptzSupported: true, checkedAt: DateTime.utc(2026)));
      await tester.pumpWidget(MaterialApp(home: CameraViewerPage(cameraApi: api, deviceId: 'cam-01', title: 'กล้อง')));
      await tester.pumpAndSettle();
      expect(find.text('กล้องออนไลน์'), findsOneWidget);
      expect(find.textContaining('ภาพสดยังไม่พร้อม'), findsOneWidget);

      final gesture = await tester.startGesture(tester.getCenter(find.byKey(const ValueKey('ptz-ซ้าย'))));
      await tester.pump();
      await gesture.up();
      await tester.pumpAndSettle();
      expect(api.ptzCalls, ['move -0.5 0.0', 'stop']);
    });

    testWidgets('an unreachable camera says so and disables the controls', (tester) async {
      tallScreen(tester);
      final api = FakeCameraApi(
        CameraStatus(
            reachable: false,
            auth: 'unknown',
            ptzSupported: null,
            checkedAt: DateTime.utc(2026),
            errorCode: 'unreachable'),
      );
      await tester.pumpWidget(MaterialApp(home: CameraViewerPage(cameraApi: api, deviceId: 'cam-01', title: 'กล้อง')));
      await tester.pumpAndSettle();
      expect(find.textContaining('ติดต่อกล้องไม่ได้'), findsOneWidget);
      await tester.tap(find.byKey(const ValueKey('ptz-ขึ้น')));
      await tester.pumpAndSettle();
      expect(api.ptzCalls, isEmpty);
    });
  });

  group('NPK', () {
    testWidgets('shows server data and says BLE sync is not available yet', (tester) async {
      tallScreen(tester);
      final npk = _FakeNpk([
        NpkMeasurement(
          id: 1,
          deviceId: 'npk-01',
          measurementId: 'm-1',
          measuredAt: DateTime.utc(2026, 11, 15, 1, 30),
          readings: const [NpkReading(parameter: 'nitrogen', value: 12, unit: 'mg/kg')],
        ),
      ]);
      await tester.pumpWidget(MaterialApp(home: NpkPage(npkApi: npk, deviceId: 'npk-01')));
      await tester.pumpAndSettle();
      expect(find.text('ค้นหาเครื่องวัด (ยังไม่รองรับ)'), findsOneWidget);
      expect(find.textContaining('N 12.0 mg/kg'), findsOneWidget);
      expect(find.textContaining('ยังไม่ผูกแปลง'), findsOneWidget);
    });
  });
}

class _FakeNpk implements NpkApi {
  _FakeNpk(this.rows);

  final List<NpkMeasurement> rows;

  @override
  Future<List<NpkMeasurement>> fetchNpkMeasurements({String? deviceId}) async => rows;
}
