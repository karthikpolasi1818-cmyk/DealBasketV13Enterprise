import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:dealbasket_merchant/settlement_screen.dart';

void main() {
  testWidgets('Test-only ledger and administrator controls', (tester) async {
    Future<dynamic> request(String path,{required String method,Map<String,dynamic>? body}) async {
      if (path.endsWith('/status')) return {'test_only':true,'live_payouts':false};
      return [{'id':'fixture1','kind':'merchant','amount':90000,'state':'READY'}];
    }
    await tester.pumpWidget(MaterialApp(home:SettlementScreen(request:request,isAdmin:false)));
    await tester.pumpAndSettle();
    expect(find.textContaining('TEST ONLY'),findsWidgets);
    expect(find.textContaining('₹900.00'),findsOneWidget);
    expect(find.text('Simulate payout'),findsNothing);
    expect(find.text('Calculate test settlement'),findsNothing);
    await tester.pumpWidget(MaterialApp(home:SettlementScreen(key:const ValueKey('admin'),request:request,isAdmin:true)));
    await tester.pumpAndSettle();
    await tester.scrollUntilVisible(find.text('Calculate test settlement'),200,scrollable:find.byType(Scrollable).first);
    expect(find.text('Calculate test settlement'),findsOneWidget);
    await tester.scrollUntilVisible(find.text('Simulate payout'),200,scrollable:find.byType(Scrollable).first);
    expect(find.text('Simulate payout'),findsOneWidget);
  });
  testWidgets('Fails closed for non-test API', (tester) async {
    await tester.pumpWidget(MaterialApp(home:SettlementScreen(isAdmin:true,
      request:(String path,{required String method,Map<String,dynamic>? body}) async => {'test_only':false,'live_payouts':true})));
    await tester.pumpAndSettle();
    expect(find.textContaining('unavailable'),findsOneWidget);
    expect(find.text('Calculate test settlement'),findsNothing);
  });
}
