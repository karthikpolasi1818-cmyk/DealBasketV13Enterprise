/// Monotonic rate gate for an explicitly enabled foreground location service.
class GpsPolicy {
  GpsPolicy({int Function()? seconds}) : _seconds=seconds ?? _monotonicSeconds;
  static final _clock=Stopwatch()..start();
  static int _monotonicSeconds()=>_clock.elapsed.inSeconds;
  final int Function() _seconds;
  int? _last;
  bool take(){
    final now=_seconds();
    if(_last!=null&&now-_last!<25)return false;
    _last=now;return true;
  }
  void reset()=>_last=null;
}
