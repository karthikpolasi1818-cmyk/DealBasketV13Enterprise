import 'package:flutter_test/flutter_test.dart';
import 'package:dealbasket_merchant/main.dart';
void main(){
  test('paise and escaped branch path',(){expect(money(12550),'₹125.50');expect(enc('a/b'),'a%2Fb');});
  test('preparation stops at READY',(){expect(nextStatus('PLACED'),'CONFIRMED');expect(nextStatus('READY'),isNull);});
  testWidgets('role sign in page',(tester) async {await tester.pumpWidget(const DealBasketApp());expect(find.text(appName),findsOneWidget);expect(find.text('Sign in'),findsOneWidget);});
}
