import 'dart:io';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';

/// Only session tokens (not passwords or account details) are stored.
/// Keys are scoped to the exact HTTPS endpoint and role. No plaintext fallback.
class SessionVault {
  SessionVault(String base, String role, {FlutterSecureStorage? storage, bool? supported})
      : _storage = storage ?? const FlutterSecureStorage(),
        enabled = (supported ?? Platform.isAndroid) && isHttpsEndpoint(base),
        key = 'dealbasket.v29.session.$role.$base';
  final FlutterSecureStorage _storage;
  final bool enabled;
  final String key;

  static bool isHttpsEndpoint(String base) {
    final uri = Uri.tryParse(base);
    return uri != null && uri.scheme == 'https' && uri.host.isNotEmpty &&
        uri.userInfo.isEmpty && !uri.hasQuery && !uri.hasFragment &&
        (uri.path.isEmpty || uri.path == '/');
  }

  Future<String?> take() async {
    if (!enabled) return null;
    final value = await _storage.read(key: key);
    if (value != null) await _storage.delete(key: key);
    return value;
  }
  Future<void> save(String value) async {
    if (enabled && value.isNotEmpty) await _storage.write(key: key, value: value);
  }
  Future<void> clear() async {
    if (enabled) await _storage.delete(key: key);
  }
}
