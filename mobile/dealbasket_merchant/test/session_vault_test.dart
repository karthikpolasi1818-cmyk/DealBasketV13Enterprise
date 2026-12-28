import 'package:flutter_test/flutter_test.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:dealbasket_merchant/session_vault.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  test('token is consumed, rotated and cleared; roles stay separate', () async {
    FlutterSecureStorage.setMockInitialValues({});
    final a=SessionVault('https://example.invalid','first',supported:true);
    final b=SessionVault('https://example.invalid','second',supported:true);
    await a.save('old-test-token');
    expect(await b.take(),isNull);
    expect(await a.take(),'old-test-token');
    expect(await a.take(),isNull);
    await a.save('rotated-test-token');
    await a.clear();
    expect(await a.take(),isNull);
  });
  test('saved sessions are scoped to HTTPS endpoint and role', () {
    final vault=SessionVault('https://example.invalid','vendor',supported:true);
    expect(vault.enabled,isTrue);
    expect(vault.key,isNot(SessionVault('https://other.invalid','vendor',supported:true).key));
    expect(vault.key,isNot(SessionVault('https://example.invalid','other',supported:true).key));
    expect(SessionVault('http://10.0.2.2:8011','vendor',supported:true).enabled,isFalse);
    expect(SessionVault('https://user@example.invalid','vendor',supported:true).enabled,isFalse);
    expect(SessionVault('https://example.invalid','vendor',supported:false).enabled,isFalse);
  });
  test('disabled vault cannot read or write credentials', () async {
    final vault=SessionVault('http://localhost:8011','vendor',supported:true);
    expect(await vault.take(),isNull);
    await vault.save('test-only');
    await vault.clear();
  });
}
