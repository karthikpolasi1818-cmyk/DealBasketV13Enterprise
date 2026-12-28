import 'package:flutter_test/flutter_test.dart';
import 'package:dealbasket_customer/shopping_preferences.dart';
void main(){
 test('V31 cloud snapshot restores compatible local data without stored revision',(){
   final p=ShoppingPreferences.decode('{"revision":7,"addresses":[{"label":"Home","address":"Fixture address","lat":17,"lon":78}],"favourites":["listing-1"],"updated":1}');
   expect(p.addresses.single.label,'Home');
   expect(p.favourites,{'listing-1'});
   expect(p.encode(),isNot(contains('revision')));
 });
}
