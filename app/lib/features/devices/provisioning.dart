import '../../data/models.dart';

/// Hardware-facing steps of "Add Device" that this app version does NOT implement yet.
///
/// They are interfaces so the flow, its states and its tests exist now; a real implementation needs
/// a package that is not approved yet (QR camera, BLE) and a field node firmware that does not exist
/// in the repository. Until then the app says plainly that the step is not available, and never
/// pretends that a device was provisioned. See docs/DEVICE_PROVISIONING.md.

/// Reads the device label (QR code) with the phone camera.
abstract class LabelScanner {
  bool get available;

  /// The label's device id and claim code, or null if the user cancelled.
  Future<DeviceLabel?> scan();
}

/// Sends Wi-Fi settings and the one-time MQTT credentials to the field node over a local link
/// (planned: ESP32 SoftAP with a per-device key, or BLE with ESP-IDF provisioning security).
abstract class WifiProvisioner {
  bool get available;

  Future<void> provision({required ProvisioningBundle bundle, required String ssid, required String password});
}

class UnavailableLabelScanner implements LabelScanner {
  const UnavailableLabelScanner();

  @override
  bool get available => false;

  @override
  Future<DeviceLabel?> scan() => throw UnsupportedError('QR scanning is not available in this app version');
}

class UnavailableWifiProvisioner implements WifiProvisioner {
  const UnavailableWifiProvisioner();

  @override
  bool get available => false;

  @override
  Future<void> provision({required ProvisioningBundle bundle, required String ssid, required String password}) =>
      throw UnsupportedError('Wi-Fi provisioning is not available in this app version');
}
