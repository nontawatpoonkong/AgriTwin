import 'dart:math' as math;

/// Plot geometry on the phone, for live feedback while drawing. The API (backend/app/geo.py) uses
/// the same rules and is the one that decides; this copy only lets the editor show the area and
/// problems before saving.
///
/// Coordinates are WGS84 (EPSG:4326). Area is computed on the WGS84 ellipsoid with the Lambert
/// Azimuthal Equal-Area projection centred on the shape (Snyder, USGS PP 1395), never from raw
/// degrees. 1 ไร่ = 1,600 m², 1 งาน = 400 m², 1 ตารางวา = 4 m².

class GeoPoint {
  const GeoPoint(this.longitude, this.latitude);

  final double longitude;
  final double latitude;

  /// GeoJSON position: [longitude, latitude].
  List<double> toJson() => [longitude, latitude];

  factory GeoPoint.fromJson(List<dynamic> position) =>
      GeoPoint((position[0] as num).toDouble(), (position[1] as num).toDouble());

  @override
  bool operator ==(Object other) => other is GeoPoint && other.longitude == longitude && other.latitude == latitude;

  @override
  int get hashCode => Object.hash(longitude, latitude);

  @override
  String toString() => 'GeoPoint($longitude, $latitude)';
}

const double sqmPerRai = 1600;
const double sqmPerNgan = 400;
const double sqmPerSquareWa = 4;

const _a = 6378137.0;
const _f = 1 / 298.257223563;
final _e2 = _f * (2 - _f);
final _e = math.sqrt(_e2);

double _q(double phi) {
  final s = math.sin(phi);
  return (1 - _e2) * (s / (1 - _e2 * s * s) - (1 / (2 * _e)) * math.log((1 - _e * s) / (1 + _e * s)));
}

final _qp = _q(math.pi / 2);
final _authalicRadius = _a * math.sqrt(_qp / 2);

double _authalicLatitude(double phi) => math.asin((_q(phi) / _qp).clamp(-1.0, 1.0));

double _rad(double deg) => deg * math.pi / 180;

/// Oblique ellipsoidal Lambert Azimuthal Equal-Area projection, metres.
class EqualAreaProjection {
  EqualAreaProjection(double lon0, double lat0) : _lam0 = _rad(lon0) {
    final phi1 = _rad(lat0);
    final beta1 = _authalicLatitude(phi1);
    _sinB1 = math.sin(beta1);
    _cosB1 = math.cos(beta1);
    final m1 = math.cos(phi1) / math.sqrt(1 - _e2 * math.pow(math.sin(phi1), 2));
    _d = _a * m1 / (_authalicRadius * _cosB1);
  }

  final double _lam0;
  late final double _sinB1;
  late final double _cosB1;
  late final double _d;

  (double, double) forward(GeoPoint p) {
    final beta = _authalicLatitude(_rad(p.latitude));
    final dlam = _rad(p.longitude) - _lam0;
    final sinB = math.sin(beta);
    final cosB = math.cos(beta);
    final cosDlam = math.cos(dlam);
    final b = _authalicRadius * math.sqrt(2 / (1 + _sinB1 * sinB + _cosB1 * cosB * cosDlam));
    return (b * _d * cosB * math.sin(dlam), (b / _d) * (_cosB1 * sinB - _sinB1 * cosB * cosDlam));
  }
}

double _signedArea(List<(double, double)> pts) {
  var total = 0.0;
  for (var i = 0; i < pts.length; i++) {
    final (x1, y1) = pts[i];
    final (x2, y2) = pts[(i + 1) % pts.length];
    total += x1 * y2 - x2 * y1;
  }
  return total / 2;
}

/// Why a boundary is not acceptable yet. [code] matches the API's error codes.
enum BoundaryProblem {
  tooFewVertices('too_few_vertices', 'ต้องมีอย่างน้อย 3 จุด'),
  repeatedVertex('repeated_vertex', 'มีจุดซ้ำกันติดกัน'),
  selfIntersection('self_intersection', 'เส้นขอบตัดกันเองหรือแตะกัน'),
  areaTooSmall('area_too_small', 'พื้นที่เล็กเกินไป'),
  tooLarge('too_large', 'แปลงกว้างเกินไป (เกิน 1 องศา หรือเกิน 100 ตร.กม.)'),
  outOfRange('coordinate_out_of_range', 'พิกัดอยู่นอกช่วงที่ใช้ได้');

  const BoundaryProblem(this.code, this.thai);

  final String code;
  final String thai;

  static BoundaryProblem? fromCode(String? code) {
    for (final p in values) {
      if (p.code == code) return p;
    }
    return null;
  }
}

class BoundaryInfo {
  const BoundaryInfo({required this.areaM2, this.problem});

  /// Area of the shape drawn so far (0 with fewer than 3 points).
  final double areaM2;
  final BoundaryProblem? problem;

  bool get isValid => problem == null;
  double get areaRai => areaM2 / sqmPerRai;
}

/// Area in m² of an open ring (the first point is not repeated at the end).
double ringAreaM2(List<GeoPoint> ring) {
  if (ring.length < 3) return 0;
  final lons = ring.map((p) => p.longitude);
  final lats = ring.map((p) => p.latitude);
  final proj = EqualAreaProjection(
    (lons.reduce(math.min) + lons.reduce(math.max)) / 2,
    (lats.reduce(math.min) + lats.reduce(math.max)) / 2,
  );
  return _signedArea(ring.map(proj.forward).toList()).abs();
}

double _orient((double, double) a, (double, double) b, (double, double) c) =>
    (b.$1 - a.$1) * (c.$2 - a.$2) - (b.$2 - a.$2) * (c.$1 - a.$1);

bool _onSegment((double, double) a, (double, double) b, (double, double) p) =>
    math.min(a.$1, b.$1) - 1e-9 <= p.$1 &&
    p.$1 <= math.max(a.$1, b.$1) + 1e-9 &&
    math.min(a.$2, b.$2) - 1e-9 <= p.$2 &&
    p.$2 <= math.max(a.$2, b.$2) + 1e-9;

bool _segmentsTouch((double, double) p1, (double, double) p2, (double, double) q1, (double, double) q2) {
  const eps = 1e-3;
  final d1 = _orient(q1, q2, p1), d2 = _orient(q1, q2, p2);
  final d3 = _orient(p1, p2, q1), d4 = _orient(p1, p2, q2);
  if (((d1 > eps && d2 < -eps) || (d1 < -eps && d2 > eps)) && ((d3 > eps && d4 < -eps) || (d3 < -eps && d4 > eps))) {
    return true;
  }
  return (d1.abs() <= eps && _onSegment(q1, q2, p1)) ||
      (d2.abs() <= eps && _onSegment(q1, q2, p2)) ||
      (d3.abs() <= eps && _onSegment(p1, p2, q1)) ||
      (d4.abs() <= eps && _onSegment(p1, p2, q2));
}

/// Area and the first problem of an open ring, using the API's rules.
BoundaryInfo checkBoundary(List<GeoPoint> ring) {
  if (ring.any((p) => p.longitude.abs() > 180 || p.latitude.abs() > 90)) {
    return const BoundaryInfo(areaM2: 0, problem: BoundaryProblem.outOfRange);
  }
  if (ring.length < 3) return const BoundaryInfo(areaM2: 0, problem: BoundaryProblem.tooFewVertices);
  for (var i = 0; i < ring.length; i++) {
    if (ring[i] == ring[(i + 1) % ring.length]) {
      return const BoundaryInfo(areaM2: 0, problem: BoundaryProblem.repeatedVertex);
    }
  }
  final lons = ring.map((p) => p.longitude);
  final lats = ring.map((p) => p.latitude);
  if (lons.reduce(math.max) - lons.reduce(math.min) > 1 || lats.reduce(math.max) - lats.reduce(math.min) > 1) {
    return const BoundaryInfo(areaM2: 0, problem: BoundaryProblem.tooLarge);
  }
  final proj = EqualAreaProjection(
    (lons.reduce(math.min) + lons.reduce(math.max)) / 2,
    (lats.reduce(math.min) + lats.reduce(math.max)) / 2,
  );
  final pts = ring.map(proj.forward).toList();
  final area = _signedArea(pts).abs();
  final n = pts.length;
  for (var i = 0; i < n; i++) {
    for (var j = i + 1; j < n; j++) {
      if (j == i + 1 || (i == 0 && j == n - 1)) continue;
      if (_segmentsTouch(pts[i], pts[(i + 1) % n], pts[j], pts[(j + 1) % n])) {
        return BoundaryInfo(areaM2: area, problem: BoundaryProblem.selfIntersection);
      }
    }
  }
  if (area < 1) return BoundaryInfo(areaM2: area, problem: BoundaryProblem.areaTooSmall);
  if (area > 100000000) return BoundaryInfo(areaM2: area, problem: BoundaryProblem.tooLarge);
  return BoundaryInfo(areaM2: area);
}

/// "3 ไร่ 2 งาน 15.5 ตารางวา" (parts that are zero are left out, except an all-zero area).
String formatThaiArea(double areaM2) {
  final rai = (areaM2 / sqmPerRai).floor();
  final rest = areaM2 - rai * sqmPerRai;
  final ngan = (rest / sqmPerNgan).floor();
  final wa = (rest - ngan * sqmPerNgan) / sqmPerSquareWa;
  final parts = [
    if (rai > 0) '$rai ไร่',
    if (ngan > 0) '$ngan งาน',
    if (wa >= 0.05 || (rai == 0 && ngan == 0)) '${wa.toStringAsFixed(1)} ตารางวา',
  ];
  return parts.join(' ');
}
