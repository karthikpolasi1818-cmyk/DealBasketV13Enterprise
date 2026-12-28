import 'dart:convert';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'session_vault.dart';

/// Private-device preferences, scoped to a verified customer identity and
/// endpoint. Prices, inventory, credentials and payment data are never cached.
class DeliveryAddress {
  final String label, address;
  final double lat, lon;
  DeliveryAddress(this.label, this.address, this.lat, this.lon) {
    if (label.trim().isEmpty || label.length > 40 || address.trim().length < 4 ||
        address.length > 500 || !lat.isFinite || !lon.isFinite ||
        lat.abs() > 90 || lon.abs() > 180) {
      throw const FormatException('Invalid delivery address');
    }
  }
  Map<String, dynamic> toJson() => {
    'label': label, 'address': address, 'lat': lat, 'lon': lon,
  };
  factory DeliveryAddress.fromJson(Map<String, dynamic> json) =>
      DeliveryAddress(json['label'] as String, json['address'] as String,
          (json['lat'] as num).toDouble(), (json['lon'] as num).toDouble());
}

class ShoppingPreferences {
  final List<DeliveryAddress> addresses;
  final Set<String> favourites;
  ShoppingPreferences({List<DeliveryAddress>? addresses, Set<String>? favourites})
      : addresses = addresses ?? [], favourites = favourites ?? {};
  static const maxAddresses = 10, maxFavourites = 200;
  void addAddress(DeliveryAddress address) {
    final index = addresses.indexWhere((item) =>
        item.label.toLowerCase() == address.label.toLowerCase());
    if (index >= 0) {
      addresses[index] = address;
    } else {
      if (addresses.length >= maxAddresses) throw StateError('Maximum 10 saved addresses');
      addresses.add(address);
    }
  }
  void toggleFavourite(String id) {
    if (id.isEmpty || id.length > 256) throw const FormatException('Invalid listing');
    if (favourites.remove(id)) return;
    if (favourites.length >= maxFavourites) throw StateError('Maximum 200 saved items');
    favourites.add(id);
  }
  String encode() => jsonEncode({
    'addresses': addresses.map((a) => a.toJson()).toList(),
    'favourites': favourites.toList(),
  });
  factory ShoppingPreferences.decode(String raw) {
    final json = jsonDecode(raw) as Map<String, dynamic>;
    final prefs = ShoppingPreferences();
    for (final item in (json['addresses'] as List).take(maxAddresses)) {
      prefs.addAddress(DeliveryAddress.fromJson(Map<String, dynamic>.from(item as Map)));
    }
    for (final item in (json['favourites'] as List).take(maxFavourites)) {
      if (item is String && !prefs.favourites.contains(item)) prefs.toggleFavourite(item);
    }
    return prefs;
  }
}

class ShoppingPreferencesVault {
  ShoppingPreferencesVault(String endpoint, String customerId, {
    FlutterSecureStorage? storage,
  }) : _storage = storage ?? const FlutterSecureStorage(),
       key = 'dealbasket.v30.customer.preferences.${Uri.encodeComponent(endpoint)}.${Uri.encodeComponent(customerId)}' {
    if (!SessionVault.isHttpsEndpoint(endpoint) || customerId.isEmpty) {
      throw const FormatException('Verified HTTPS customer required');
    }
  }
  final FlutterSecureStorage _storage;
  final String key;
  Future<ShoppingPreferences> read() async {
    final value = await _storage.read(key: key);
    return value == null ? ShoppingPreferences() : ShoppingPreferences.decode(value);
  }
  Future<void> write(ShoppingPreferences preferences) =>
      _storage.write(key: key, value: preferences.encode());
  Future<void> clear() => _storage.delete(key: key);
}
