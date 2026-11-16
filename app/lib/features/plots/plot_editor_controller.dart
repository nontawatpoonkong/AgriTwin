import 'package:flutter/foundation.dart';

import '../../core/geo.dart';

/// Editing state of a plot boundary: tap the map to add a point, tap a point to select it, then tap
/// the map to move it or delete it; every change can be undone.
class PlotEditorController extends ChangeNotifier {
  PlotEditorController({List<GeoPoint> initial = const []}) : _points = [...initial];

  List<GeoPoint> _points;
  final List<List<GeoPoint>> _history = [];
  int? _selected;
  bool _dirty = false;

  List<GeoPoint> get points => List.unmodifiable(_points);
  int? get selected => _selected;
  bool get dirty => _dirty;
  bool get canUndo => _history.isNotEmpty;

  /// Area and the first problem, by the same rules the API applies on save.
  BoundaryInfo get info => checkBoundary(_points);

  /// A tap on the map: moves the selected point there, otherwise adds a new point at the end.
  void tapMap(GeoPoint point) {
    if (_selected != null) {
      moveSelected(point);
    } else {
      add(point);
    }
  }

  void add(GeoPoint point) {
    _remember();
    _points.add(point);
    notifyListeners();
  }

  /// Selects point [index], or clears the selection when it is already selected.
  void select(int index) {
    _selected = _selected == index ? null : index;
    notifyListeners();
  }

  void clearSelection() {
    _selected = null;
    notifyListeners();
  }

  void moveSelected(GeoPoint point) {
    final index = _selected;
    if (index == null) return;
    _remember();
    _points[index] = point;
    _selected = null;
    notifyListeners();
  }

  void deleteSelected() {
    final index = _selected;
    if (index == null) return;
    _remember();
    _points.removeAt(index);
    _selected = null;
    notifyListeners();
  }

  void clear() {
    if (_points.isEmpty) return;
    _remember();
    _points.clear();
    _selected = null;
    notifyListeners();
  }

  void undo() {
    if (_history.isEmpty) return;
    _points = _history.removeLast();
    _selected = null;
    _dirty = true;
    notifyListeners();
  }

  void _remember() {
    _history.add([..._points]);
    _dirty = true;
  }
}
