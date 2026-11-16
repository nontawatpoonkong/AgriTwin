/// Build-time configuration.
///
/// Override the API address with --dart-define, e.g.
///   flutter run -d chrome --dart-define=API_BASE_URL=http://localhost:8000
///   flutter run -d emulator-5554 --dart-define=API_BASE_URL=http://10.0.2.2:8000   (Android emulator)
///   flutter run -d PHONE_DEVICE_ID --dart-define=API_BASE_URL=http://192.168.1.50:8000   (real phone, PC's LAN IP)
class AppConfig {
  static const String apiBaseUrl = String.fromEnvironment(
    'API_BASE_URL',
    defaultValue: 'http://localhost:8000',
  );

  static const Duration pollInterval = Duration(seconds: 5);

  /// Base map tiles. The default is the OpenStreetMap tile server, which allows light use only
  /// (https://operations.osmfoundation.org/policies/tiles/): the map must show the attribution and
  /// requests must identify the app. Point MAP_TILE_URL at another provider for heavier use.
  static const String mapTileUrl = String.fromEnvironment(
    'MAP_TILE_URL',
    defaultValue: 'https://tile.openstreetmap.org/{z}/{x}/{y}.png',
  );

  /// Sent in the tiles' User-Agent. Change it together with the Android applicationId.
  static const String tileUserAgentPackage = String.fromEnvironment(
    'TILE_USER_AGENT_PACKAGE',
    defaultValue: 'com.example.agritwin_app',
  );

  /// Where the map opens when there is no plot to show yet (central Thailand).
  static const double defaultMapLatitude = 13.75;
  static const double defaultMapLongitude = 100.50;
}
