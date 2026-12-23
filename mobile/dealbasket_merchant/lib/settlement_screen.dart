import 'package:flutter/material.dart';

typedef SettlementRequest = Future<dynamic> Function(String path, {required String method, Map<String, dynamic>? body});

/// Private test ledger only. Never initiate a real transfer from a mobile UI.
class SettlementScreen extends StatefulWidget {
  const SettlementScreen({super.key, required this.request, required this.isAdmin});
  final SettlementRequest request;
  final bool isAdmin;
  @override
  State<SettlementScreen> createState() => _SettlementScreenState();
}
class _SettlementScreenState extends State<SettlementScreen> {
  static const prefix = '/api/v23/settlements';
  final merchant = TextEditingController();
  final rider = TextEditingController();
  final subtotal = TextEditingController(text: '100000');
  final fee = TextEditingController(text: '5000');
  final commission = TextEditingController(text: '1000');
  final riderShare = TextEditingController(text: '8000');
  List<Map<String, dynamic>> records = [];
  bool busy = true, available = false;
  String notice = '';
  @override
  void initState() { super.initState(); refresh(); }
  @override
  void dispose() {
    for (final c in [merchant,rider,subtotal,fee,commission,riderShare]) { c.dispose(); }
    super.dispose();
  }
  String currency(dynamic v) => '₹${(num.parse(v.toString())/100).toStringAsFixed(2)}';
  Future<void> refresh() async {
    if (!mounted) return;
    setState(() { busy = true; notice = ''; });
    try {
      final status = await widget.request('$prefix/status',method:'GET');
      if (status is! Map || status['test_only'] != true || status['live_payouts'] != false) {
        throw StateError('Not an isolated rehearsal service.');
      }
      final data = await widget.request('$prefix/records',method:'GET');
      if (data is! List) throw const FormatException('Invalid settlement records.');
      if (mounted) setState(() { available = true; records = data.map((v) => Map<String,dynamic>.from(v as Map)).toList(); });
    } catch (_) {
      if (mounted) setState(() { available = false; records = []; notice = 'Settlement rehearsal unavailable. Sign in to the local V23 test API.'; });
    } finally { if (mounted) setState(() => busy = false); }
  }
  int value(TextEditingController c, int low, int high) {
    final n = int.tryParse(c.text.trim());
    if (n == null || n < low || n > high) throw const FormatException('Enter a valid amount in paise or rate in basis points.');
    return n;
  }
  Future<void> sample() async {
    if (!widget.isAdmin || busy || !available) return;
    try {
      if (!merchant.text.contains('@') || !rider.text.contains('@')) throw const FormatException('Enter approved fixture account emails.');
      final body = <String,dynamic>{
        'merchant_email':merchant.text.trim(), 'rider_email':rider.text.trim(),
        'subtotal_paise':value(subtotal,100,100000), 'delivery_fee_paise':value(fee,0,100000),
        'commission_bps':value(commission,0,10000), 'rider_bps':value(riderShare,0,10000),
      };
      setState(() => busy = true);
      final result = await widget.request('$prefix/admin/sample',method:'POST',body:body);
      await refresh();
      if (mounted && available && result is Map) setState(() => notice = 'TEST: Merchant ${currency(result['merchant_due'])}, rider ${currency(result['rider_due'])}, platform ${currency(result['platform_gross'])}.');
    } catch (_) {
      if (mounted) setState(() { busy = false; notice = 'Sample could not be created. Check fixture accounts and input values.'; });
    }
  }
  Future<void> simulate(Map<String,dynamic> row) async {
    if (!widget.isAdmin || busy || !available || row['state'] != 'READY') return;
    final confirmed = await showDialog<bool>(context:context,builder:(ctx)=>AlertDialog(
      title:const Text('Simulate payout?'),content:const Text('No real money will move. This records a local test simulation only.'),
      actions:[TextButton(onPressed:()=>Navigator.pop(ctx,false),child:const Text('Cancel')),FilledButton(onPressed:()=>Navigator.pop(ctx,true),child:const Text('Simulate'))]));
    if (!mounted || confirmed != true || busy) return;
    setState(() => busy = true);
    try {
      await widget.request('$prefix/admin/payout/${Uri.encodeComponent(row['id'].toString())}/run',method:'POST',body:{'mode':'simulation','confirmed':true});
      await refresh();
    } catch (_) {
      if (mounted) setState(() { busy = false; notice = 'Test payout could not be submitted. Refresh before retrying.'; });
    }
  }
  Widget field(TextEditingController c,String label,{bool numeric=false}) => Padding(
    padding:const EdgeInsets.only(bottom:9),child:TextField(controller:c,enabled:!busy,keyboardType:numeric?TextInputType.number:TextInputType.emailAddress,decoration:InputDecoration(labelText:label)));
  @override
  Widget build(BuildContext context) => Scaffold(
    appBar:AppBar(title:const Text('Settlement rehearsal'),actions:[IconButton(onPressed:busy?null:refresh,icon:const Icon(Icons.refresh),tooltip:'Refresh')]),
    body:ListView(padding:const EdgeInsets.all(16),children:[
      const Card(child:Padding(padding:EdgeInsets.all(16),child:Text('TEST ONLY — no actual bank funds are moved. This is separate from real accounting.'))),
      if(busy) const LinearProgressIndicator(),
      if(notice.isNotEmpty) Padding(padding:const EdgeInsets.all(10),child:Text(notice)),
      if(available && widget.isAdmin) Card(child:Padding(padding:const EdgeInsets.all(16),child:Column(children:[
        const Text('Rehearse merchant and rider settlement',style:TextStyle(fontWeight:FontWeight.bold)),
        field(merchant,'Merchant fixture email'),field(rider,'Rider fixture email'),
        field(subtotal,'Subtotal in paise',numeric:true),field(fee,'Delivery fee in paise',numeric:true),
        field(commission,'Merchant commission bps (1000 = 10%)',numeric:true),field(riderShare,'Rider fee share bps',numeric:true),
        FilledButton(onPressed:busy?null:sample,child:const Text('Calculate test settlement'))
      ]))),
      if(available && records.isEmpty) const Padding(padding:EdgeInsets.all(16),child:Text('No test settlement records.')),
      if(available) ...records.map((r)=>Card(child:Padding(padding:const EdgeInsets.all(12),child:Column(crossAxisAlignment:CrossAxisAlignment.start,children:[
        Text('${r['kind']} · ${currency(r['amount'])}',style:Theme.of(context).textTheme.titleMedium),
        Text('${r['state']} · TEST ONLY'),Text('Reference: ${r['id']}',style:Theme.of(context).textTheme.bodySmall),
        if(widget.isAdmin && r['state']=='READY') OutlinedButton(onPressed:busy?null:()=>simulate(r),child:const Text('Simulate payout')),
      ])))),
    ]));
}
