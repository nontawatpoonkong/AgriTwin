import 'dart:math' as math;

import 'package:agritwin_app/core/geo.dart';
import 'package:agritwin_app/data/api_client.dart';
import 'package:agritwin_app/features/plots/plot_editor_controller.dart';
import 'package:agritwin_app/features/plots/plot_editor_page.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'device_first_fakes.dart';

/// Exact ellipsoidal area of a latitude/longitude quadrangle on WGS84 (independent reference).
double exactQuadrangle(double lon1, double lat1, double lon2, double lat2) {
  const a = 6378137.0;
  const f = 1 / 298.257223563;
  final e2 = f * (2 - f);
  final e = math.sqrt(e2);
  double q(double deg) {
    final s = math.sin(deg * math.pi / 180);
    return (1 - e2) * (s / (1 - e2 * s * s) - (1 / (2 * e)) * math.log((1 - e * s) / (1 + e * s)));
  }

  return (lon2 - lon1) * math.pi / 180 * a * a / 2 * (q(lat2) - q(lat1));
}

List<GeoPoint> squareAt(double lon, double lat, double d) =>
    [GeoPoint(lon, lat), GeoPoint(lon + d, lat), GeoPoint(lon + d, lat + d), GeoPoint(lon, lat + d)];

void main() {
  group('geo', () {
    for (final lat in [0.0, 13.75, 18.8, 45.0]) {
      test('area at latitude $lat matches the exact ellipsoidal formula', () {
        final area = ringAreaM2(squareAt(100.5, lat, 0.01));
        final exact = exactQuadrangle(100.5, lat, 100.51, lat + 0.01);
        expect((area - exact).abs() / exact, lessThan(1e-6));
      });
    }

    test('the same square in degrees is smaller further north (not degree arithmetic)', () {
      final ratio = ringAreaM2(squareAt(100.5, 60, 0.001)) / ringAreaM2(squareAt(100.5, 0, 0.001));
      expect(ratio, closeTo(0.5, 0.01));
    });

    test('Thai units: 1 rai = 1,600 m², 4 ngan, 400 square wa', () {
      expect(formatThaiArea(1600 * 2 + 400 * 3 + 4 * 50.5), '2 ไร่ 3 งาน 50.5 ตารางวา');
      expect(formatThaiArea(1600), '1 ไร่');
      expect(formatThaiArea(0), '0.0 ตารางวา');
    });

    test('problems are found like the API finds them', () {
      expect(checkBoundary(squareAt(100.5, 13.75, 0.001)).isValid, isTrue);
      expect(checkBoundary(squareAt(100.5, 13.75, 0.001).sublist(0, 2)).problem, BoundaryProblem.tooFewVertices);
      const bowTie = [
        GeoPoint(100.5, 13.75),
        GeoPoint(100.501, 13.751),
        GeoPoint(100.501, 13.75),
        GeoPoint(100.5, 13.751)
      ];
      expect(checkBoundary(bowTie).problem, BoundaryProblem.selfIntersection);
      expect(checkBoundary(squareAt(100.5, 13.75, 2)).problem, BoundaryProblem.tooLarge);
      expect(BoundaryProblem.fromCode('self_intersection'), BoundaryProblem.selfIntersection);
    });
  });

  group('PlotEditorController', () {
    test('add, select and move, delete and undo', () {
      final c = PlotEditorController();
      for (final p in square) {
        c.tapMap(p);
      }
      expect(c.points, square);
      expect(c.info.isValid, isTrue);

      c.select(1);
      c.tapMap(const GeoPoint(100.502, 13.750)); // moves point 2 instead of adding
      expect(c.points.length, 4);
      expect(c.points[1], const GeoPoint(100.502, 13.750));
      expect(c.selected, isNull);

      c.select(3);
      c.deleteSelected();
      expect(c.points.length, 3);

      c.undo();
      expect(c.points.length, 4);
      c.undo();
      expect(c.points[1], square[1]);
      expect(c.dirty, isTrue);
    });

    test('selecting the same point again clears the selection', () {
      final c = PlotEditorController(initial: square)..select(0);
      c.select(0);
      expect(c.selected, isNull);
      expect(c.dirty, isFalse);
    });
  });

  group('PlotEditorPage', () {
    Future<void> addPoint(WidgetTester tester, GeoPoint p) async {
      await tester.tap(find.text('เพิ่มจุดจากพิกัด'));
      await tester.pumpAndSettle();
      await tester.enterText(find.byKey(const ValueKey('coord-lat')), '${p.latitude}');
      await tester.enterText(find.byKey(const ValueKey('coord-lon')), '${p.longitude}');
      await tester.tap(find.byKey(const ValueKey('coord-add')));
      await tester.pumpAndSettle();
    }

    Future<FakePlotApi> openEditor(WidgetTester tester, {String? deviceId}) async {
      tester.view.physicalSize = const Size(800, 1600);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.reset);
      final api = FakePlotApi();
      await tester.pumpWidget(MaterialApp(home: PlotEditorPage(plotApi: api, deviceId: deviceId, showBaseMap: false)));
      await tester.pumpAndSettle();
      return api;
    }

    testWidgets('shows the OpenStreetMap attribution', (tester) async {
      await openEditor(tester);
      expect(find.text('OpenStreetMap contributors'), findsOneWidget);
    });

    testWidgets('draws a polygon, shows the area in rai and saves it with the device', (tester) async {
      final api = await openEditor(tester, deviceId: 'node-0001');
      for (final p in square) {
        await addPoint(tester, p);
      }
      expect(find.textContaining('4 จุด'), findsOneWidget);
      expect(find.textContaining('ไร่'), findsWidgets);

      await tester.enterText(find.byKey(const ValueKey('plot-name')), 'แปลงข้าวโพด');
      await tester.tap(find.text('บันทึกและผูกอุปกรณ์'));
      await tester.pumpAndSettle();

      expect(api.created, hasLength(1));
      expect(api.created.single.name, 'แปลงข้าวโพด');
      expect(api.created.single.deviceId, 'node-0001');
      expect(api.created.single.ring, square);
    });

    testWidgets('a crossing shape is not sent and the reason is shown', (tester) async {
      final api = await openEditor(tester);
      for (final p in const [
        GeoPoint(100.5, 13.75),
        GeoPoint(100.501, 13.751),
        GeoPoint(100.501, 13.75),
        GeoPoint(100.5, 13.751)
      ]) {
        await addPoint(tester, p);
      }
      await tester.enterText(find.byKey(const ValueKey('plot-name')), 'x');
      await tester.tap(find.text('บันทึก'));
      await tester.pumpAndSettle();
      expect(api.created, isEmpty);
      expect(find.text(BoundaryProblem.selfIntersection.thai), findsWidgets);
    });

    testWidgets('a server-side geometry error is shown in Thai', (tester) async {
      final api = await openEditor(tester);
      api.saveError = const ApiException('ขอบเขตแปลงไม่ถูกต้อง', statusCode: 422, code: 'too_large');
      for (final p in square) {
        await addPoint(tester, p);
      }
      await tester.enterText(find.byKey(const ValueKey('plot-name')), 'x');
      await tester.tap(find.text('บันทึก'));
      await tester.pumpAndSettle();
      expect(find.text(BoundaryProblem.tooLarge.thai), findsOneWidget);
    });

    testWidgets('coordinates out of range are refused in the dialog', (tester) async {
      await openEditor(tester);
      await tester.tap(find.text('เพิ่มจุดจากพิกัด'));
      await tester.pumpAndSettle();
      await tester.enterText(find.byKey(const ValueKey('coord-lat')), '100.5');
      await tester.enterText(find.byKey(const ValueKey('coord-lon')), '13.75');
      await tester.tap(find.byKey(const ValueKey('coord-add')));
      await tester.pumpAndSettle();
      expect(find.textContaining('ละติจูด -90 ถึง 90'), findsOneWidget);
    });
  });
}
