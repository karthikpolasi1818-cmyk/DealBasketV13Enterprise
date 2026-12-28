import 'package:flutter_test/flutter_test.dart';
import 'package:dealbasket_delivery/gps_policy.dart';
void main(){
  test('GPS rate gate allows at most one update per 25 monotonic seconds',(){
    var now=0;final gate=GpsPolicy(seconds:()=>now);
    expect(gate.take(),isTrue);expect(gate.take(),isFalse);
    now=24;expect(gate.take(),isFalse);now=25;expect(gate.take(),isTrue);
    gate.reset();expect(gate.take(),isTrue);
  });
}
