import 'package:flutter/material.dart';

import '../../core/geo.dart';
import '../../core/theme/tokens.dart';
import '../../data/api_client.dart';
import '../../data/models.dart';
import 'plot_editor_controller.dart';
import 'plot_map.dart';

/// Draw or redraw a plot boundary on the map and save it. When [deviceId] is given, a new plot is
/// created with that device assigned to it in the same request (Add Device -> draw plot).
class PlotEditorPage extends StatefulWidget {
  const PlotEditorPage({super.key, required this.plotApi, this.plot, this.deviceId, this.showBaseMap = true});

  final PlotApi plotApi;

  /// The plot to redraw; null to create a new one.
  final Plot? plot;
  final String? deviceId;

  /// Tests turn the map tiles off (no network).
  final bool showBaseMap;

  @override
  State<PlotEditorPage> createState() => _PlotEditorPageState();
}

class _PlotEditorPageState extends State<PlotEditorPage> {
  late final PlotEditorController _editor = PlotEditorController(initial: widget.plot?.ring ?? const []);
  late final TextEditingController _name = TextEditingController(text: widget.plot?.name ?? '');
  bool _saving = false;
  String? _error;

  @override
  void dispose() {
    _editor.dispose();
    _name.dispose();
    super.dispose();
  }

  bool get _isNew => widget.plot == null;

  Future<void> _save() async {
    final info = _editor.info;
    if (!info.isValid) {
      setState(() => _error = info.problem!.thai);
      return;
    }
    final name = _name.text.trim();
    if (name.isEmpty) {
      setState(() => _error = 'ตั้งชื่อแปลงก่อนบันทึก');
      return;
    }
    setState(() {
      _saving = true;
      _error = null;
    });
    try {
      final saved = _isNew
          ? await widget.plotApi.createPlot(name: name, ring: _editor.points, deviceId: widget.deviceId)
          : await widget.plotApi.updatePlot(widget.plot!.plotId, name: name, ring: _editor.points);
      if (mounted) Navigator.of(context).pop(saved);
    } on ApiException catch (e) {
      if (mounted) setState(() => _error = BoundaryProblem.fromCode(e.code)?.thai ?? e.message);
    } on Object catch (e, stack) {
      if (mounted) setState(() => _error = errorMessageFor(e, stack, where: 'PlotEditorPage'));
    } finally {
      if (mounted) setState(() => _saving = false);
    }
  }

  Future<bool> _confirmDiscard() async {
    if (!_editor.dirty) return true;
    final discard = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: const Text('ยกเลิกการแก้ไข?'),
        content: const Text('จุดที่วาดไว้จะไม่ถูกบันทึก'),
        actions: [
          TextButton(onPressed: () => Navigator.of(context).pop(false), child: const Text('วาดต่อ')),
          TextButton(onPressed: () => Navigator.of(context).pop(true), child: const Text('ยกเลิกการแก้ไข')),
        ],
      ),
    );
    return discard ?? false;
  }

  Future<void> _addByCoordinates() async {
    final point = await showDialog<GeoPoint>(context: context, builder: (_) => const _CoordinateDialog());
    if (point != null) _editor.add(point);
  }

  @override
  Widget build(BuildContext context) {
    return PopScope(
      canPop: false,
      onPopInvokedWithResult: (didPop, _) async {
        if (didPop) return;
        if (await _confirmDiscard() && context.mounted) Navigator.of(context).pop();
      },
      child: ListenableBuilder(
        listenable: _editor,
        builder: (context, _) {
          final info = _editor.info;
          final theme = Theme.of(context);
          return Scaffold(
            appBar: AppBar(
              title: Text(_isNew ? 'วาดขอบเขตแปลง' : 'แก้ไขขอบเขตแปลง'),
              actions: [
                IconButton(
                  tooltip: 'ย้อนกลับหนึ่งขั้น',
                  icon: const Icon(Icons.undo),
                  onPressed: _editor.canUndo ? _editor.undo : null,
                ),
                IconButton(
                  tooltip: 'ล้างทุกจุด',
                  icon: const Icon(Icons.delete_sweep_outlined),
                  onPressed: _editor.points.isEmpty ? null : _editor.clear,
                ),
              ],
            ),
            body: SafeArea(
              child: Column(
                children: [
                  Expanded(
                    child: PlotMap(
                      points: _editor.points,
                      invalid: _editor.points.length >= 3 && !info.isValid,
                      selected: _editor.selected,
                      showVertices: true,
                      onTapMap: _editor.tapMap,
                      onTapVertex: _editor.select,
                      showBaseMap: widget.showBaseMap,
                    ),
                  ),
                  Padding(
                    padding: const EdgeInsets.all(AppTokens.space3),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      children: [
                        Text(
                          _editor.selected != null
                              ? 'เลือกจุดที่ ${_editor.selected! + 1}: แตะแผนที่เพื่อย้าย หรือกดลบจุด'
                              : 'แตะแผนที่เพื่อเพิ่มจุด แตะจุดเพื่อเลือกแล้วย้ายหรือลบ',
                          style: theme.textTheme.bodySmall,
                        ),
                        const SizedBox(height: AppTokens.space2),
                        Text(
                          key: const ValueKey('plot-area'),
                          '${_editor.points.length} จุด · พื้นที่ ${formatThaiArea(info.areaM2)} '
                          '(${info.areaRai.toStringAsFixed(2)} ไร่)',
                          style: theme.textTheme.titleSmall,
                        ),
                        if (!info.isValid) Text(info.problem!.thai, style: const TextStyle(color: AppTokens.error)),
                        const SizedBox(height: AppTokens.space2),
                        Wrap(
                          spacing: AppTokens.space2,
                          children: [
                            OutlinedButton.icon(
                              onPressed: _addByCoordinates,
                              icon: const Icon(Icons.add_location_alt_outlined),
                              label: const Text('เพิ่มจุดจากพิกัด'),
                            ),
                            if (_editor.selected != null) ...[
                              OutlinedButton.icon(
                                onPressed: _editor.deleteSelected,
                                icon: const Icon(Icons.remove_circle_outline),
                                label: const Text('ลบจุด'),
                              ),
                              TextButton(onPressed: _editor.clearSelection, child: const Text('ยกเลิกการเลือก')),
                            ],
                          ],
                        ),
                        TextField(
                          key: const ValueKey('plot-name'),
                          controller: _name,
                          decoration: const InputDecoration(labelText: 'ชื่อแปลง'),
                        ),
                        if (_error != null)
                          Padding(
                            padding: const EdgeInsets.only(top: AppTokens.space2),
                            child: Text(_error!, style: const TextStyle(color: AppTokens.error)),
                          ),
                        const SizedBox(height: AppTokens.space2),
                        Row(
                          children: [
                            Expanded(
                              child: OutlinedButton(
                                onPressed: _saving
                                    ? null
                                    : () async {
                                        if (await _confirmDiscard() && context.mounted) Navigator.of(context).pop();
                                      },
                                child: const Text('ยกเลิก'),
                              ),
                            ),
                            const SizedBox(width: AppTokens.space2),
                            Expanded(
                              child: FilledButton(
                                onPressed: _saving ? null : _save,
                                child: Text(widget.deviceId != null && _isNew ? 'บันทึกและผูกอุปกรณ์' : 'บันทึก'),
                              ),
                            ),
                          ],
                        ),
                      ],
                    ),
                  ),
                ],
              ),
            ),
          );
        },
      ),
    );
  }
}

/// Type a vertex (e.g. read from a GPS receiver) instead of tapping the map.
class _CoordinateDialog extends StatefulWidget {
  const _CoordinateDialog();

  @override
  State<_CoordinateDialog> createState() => _CoordinateDialogState();
}

class _CoordinateDialogState extends State<_CoordinateDialog> {
  final _lat = TextEditingController();
  final _lon = TextEditingController();
  String? _error;

  @override
  void dispose() {
    _lat.dispose();
    _lon.dispose();
    super.dispose();
  }

  void _add() {
    final lat = double.tryParse(_lat.text.trim());
    final lon = double.tryParse(_lon.text.trim());
    if (lat == null || lon == null || lat.abs() > 90 || lon.abs() > 180) {
      setState(() => _error = 'ละติจูด -90 ถึง 90 และลองจิจูด -180 ถึง 180');
      return;
    }
    Navigator.of(context).pop(GeoPoint(lon, lat));
  }

  @override
  Widget build(BuildContext context) {
    const numbers = TextInputType.numberWithOptions(decimal: true, signed: true);
    return AlertDialog(
      title: const Text('เพิ่มจุดจากพิกัด (WGS84)'),
      content: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          TextField(
            key: const ValueKey('coord-lat'),
            controller: _lat,
            keyboardType: numbers,
            decoration: const InputDecoration(labelText: 'ละติจูด เช่น 13.7563'),
          ),
          TextField(
            key: const ValueKey('coord-lon'),
            controller: _lon,
            keyboardType: numbers,
            decoration: const InputDecoration(labelText: 'ลองจิจูด เช่น 100.5018'),
          ),
          if (_error != null)
            Padding(
              padding: const EdgeInsets.only(top: AppTokens.space2),
              child: Text(_error!, style: const TextStyle(color: AppTokens.error)),
            ),
        ],
      ),
      actions: [
        TextButton(onPressed: () => Navigator.of(context).pop(), child: const Text('ยกเลิก')),
        FilledButton(key: const ValueKey('coord-add'), onPressed: _add, child: const Text('เพิ่มจุด')),
      ],
    );
  }
}
