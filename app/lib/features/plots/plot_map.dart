import 'package:flutter/material.dart';
import 'package:flutter_map/flutter_map.dart';
import 'package:latlong2/latlong.dart';

import '../../core/config.dart';
import '../../core/geo.dart';
import '../../core/theme/tokens.dart';

LatLng toLatLng(GeoPoint p) => LatLng(p.latitude, p.longitude);
GeoPoint toGeoPoint(LatLng p) => GeoPoint(p.longitude, p.latitude);

/// OpenStreetMap base map with the plot boundary, optional vertex handles and the attribution the
/// OSM tile policy requires (always visible: "© OpenStreetMap contributors").
class PlotMap extends StatelessWidget {
  const PlotMap({
    super.key,
    required this.points,
    this.invalid = false,
    this.selected,
    this.onTapMap,
    this.onTapVertex,
    this.showVertices = false,
    this.interactive = true,
    this.showBaseMap = true,
    this.mapController,
  });

  /// Boundary as an open ring (the first point is not repeated).
  final List<GeoPoint> points;

  /// Draws the shape in the error colour.
  final bool invalid;
  final int? selected;
  final void Function(GeoPoint point)? onTapMap;
  final void Function(int index)? onTapVertex;
  final bool showVertices;
  final bool interactive;

  /// Tests turn the tiles off so nothing is downloaded; the attribution stays.
  final bool showBaseMap;
  final MapController? mapController;

  @override
  Widget build(BuildContext context) {
    final latLngs = points.map(toLatLng).toList();
    final border = invalid ? AppTokens.mapPolygonInvalid : AppTokens.mapPolygonBorder;
    return FlutterMap(
      mapController: mapController,
      options: MapOptions(
        initialCenter: const LatLng(AppConfig.defaultMapLatitude, AppConfig.defaultMapLongitude),
        initialZoom: points.isEmpty ? AppTokens.mapInitialZoom : AppTokens.mapPlotZoom,
        initialCameraFit: latLngs.length >= 2
            ? CameraFit.bounds(bounds: LatLngBounds.fromPoints(latLngs), padding: const EdgeInsets.all(48))
            : null,
        onTap: onTapMap == null ? null : (_, latLng) => onTapMap!(toGeoPoint(latLng)),
        interactionOptions: InteractionOptions(
          flags: interactive ? InteractiveFlag.all & ~InteractiveFlag.rotate : InteractiveFlag.none,
        ),
      ),
      children: [
        if (showBaseMap)
          TileLayer(
            urlTemplate: AppConfig.mapTileUrl,
            userAgentPackageName: AppConfig.tileUserAgentPackage,
            maxZoom: 19,
          ),
        if (latLngs.length >= 3)
          PolygonLayer(
            polygons: [
              Polygon(
                points: latLngs,
                color: invalid ? AppTokens.mapPolygonInvalidFill : AppTokens.mapPolygonFill,
                borderColor: border,
                borderStrokeWidth: AppTokens.mapBorderWidth,
              ),
            ],
          )
        else if (latLngs.length == 2)
          PolylineLayer(
            polylines: [Polyline(points: latLngs, color: border, strokeWidth: AppTokens.mapBorderWidth)],
          ),
        if (showVertices)
          MarkerLayer(
            markers: [
              for (var i = 0; i < latLngs.length; i++)
                Marker(
                  point: latLngs[i],
                  width: AppTokens.mapVertexSelectedSize,
                  height: AppTokens.mapVertexSelectedSize,
                  child: GestureDetector(
                    key: ValueKey('vertex-$i'),
                    onTap: onTapVertex == null ? null : () => onTapVertex!(i),
                    child: _VertexHandle(index: i, selected: i == selected),
                  ),
                ),
            ],
          ),
        const SimpleAttributionWidget(
          source: Text('OpenStreetMap contributors'),
          backgroundColor: AppTokens.mapAttributionBg,
        ),
      ],
    );
  }
}

class _VertexHandle extends StatelessWidget {
  const _VertexHandle({required this.index, required this.selected});

  final int index;
  final bool selected;

  @override
  Widget build(BuildContext context) {
    final size = selected ? AppTokens.mapVertexSelectedSize : AppTokens.mapVertexSize;
    return Center(
      child: Container(
        width: size,
        height: size,
        alignment: Alignment.center,
        decoration: BoxDecoration(
          color: selected ? AppTokens.mapVertexSelected : AppTokens.mapVertex,
          shape: BoxShape.circle,
          border: Border.all(color: AppTokens.mapVertexBorder, width: AppTokens.selectedTileBorder),
        ),
        child: Text(
          '${index + 1}',
          style: const TextStyle(
              fontSize: AppTokens.fontCaption, fontWeight: FontWeight.w700, color: AppTokens.textPrimary),
        ),
      ),
    );
  }
}
