import 'package:flutter_test/flutter_test.dart';
import 'package:dealbasket_delivery/main.dart';
void main() {
 test('Indian currency uses paise', () {
   expect(money(12550), '₹125.50');
   expect(money(0), '₹0.00');
 });
 test('API paths escape listing IDs', () {
   expect(enc('a/b'), 'a%2Fb');
 });
}