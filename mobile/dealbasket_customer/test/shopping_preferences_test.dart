import 'package:flutter_test/flutter_test.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:dealbasket_customer/shopping_preferences.dart';
void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  test('address labels replace, favourites toggle, and preferences round trip', () {
    final p = ShoppingPreferences();
    p.addAddress(DeliveryAddress('Home', 'Example address', 17, 78));
    p.addAddress(DeliveryAddress('home', 'Updated address', 18, 79));
    p.toggleFavourite('listing-1');
    p.toggleFavourite('listing-2');
    p.toggleFavourite('listing-1');
    final restored = ShoppingPreferences.decode(p.encode());
    expect(restored.addresses.single.address, 'Updated address');
    expect(restored.favourites, {'listing-2'});
  });
  test('invalid coordinates and labels rejected', () {
    expect(() => DeliveryAddress('Home', 'Example address', 91, 78), throwsFormatException);
    expect(() => DeliveryAddress('Home', 'Example address', 17, double.nan), throwsFormatException);
    expect(() => DeliveryAddress('', 'Example address', 17, 78), throwsFormatException);
  });
  test('scopes data to account and endpoint and can clear', () async {
    FlutterSecureStorage.setMockInitialValues({});
    final a = ShoppingPreferencesVault('https://example.com', 'customer-a');
    final b = ShoppingPreferencesVault('https://example.com', 'customer-b');
    final c = ShoppingPreferencesVault('https://other.example.com', 'customer-a');
    final p = ShoppingPreferences()..toggleFavourite('listing-1');
    await a.write(p);
    expect((await a.read()).favourites, {'listing-1'});
    expect((await b.read()).favourites, isEmpty);
    expect((await c.read()).favourites, isEmpty);
    await a.clear();
    expect((await a.read()).favourites, isEmpty);
    expect(() => ShoppingPreferencesVault('http://example.com', 'customer-a'), throwsFormatException);
  });
}
