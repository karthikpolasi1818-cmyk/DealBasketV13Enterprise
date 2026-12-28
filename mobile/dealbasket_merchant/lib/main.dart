import 'settlement_screen.dart';
import 'dart:convert';
import 'session_vault.dart';
import 'dart:io';
import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:file_selector/file_selector.dart';
import 'package:url_launcher/url_launcher.dart';
import 'owner_tools.dart' as legacy;

const storeApp = false;
const appName = storeApp ? 'DealBasket Store' : 'DealBasket Merchant';
const base = String.fromEnvironment('DB_API', defaultValue: 'https://dealbasket-v26-api.onrender.com');
String money(num value) => '₹${(value / 100).toStringAsFixed(2)}';
String enc(Object? value) => Uri.encodeComponent('$value');
typedef J = Map<String, dynamic>;
J obj(dynamic v) => Map<String,dynamic>.from(v as Map);
List<J> rows(dynamic v) => (v as List).map(obj).toList();
String? nextStatus(String status) => {'PLACED':'CONFIRMED','CONFIRMED':'PICKING','PICKING':'PACKED','PACKED':'READY'}[status];

void main() => runApp(const DealBasketApp());
class DealBasketApp extends StatelessWidget {
  const DealBasketApp({super.key});
  @override Widget build(BuildContext context) => MaterialApp(
    debugShowCheckedModeBanner:false,title:appName,
    theme:ThemeData(useMaterial3:true,colorScheme:ColorScheme.fromSeed(seedColor:storeApp?const Color(0xff0b7285):const Color(0xff255d42)),scaffoldBackgroundColor:const Color(0xfff5f7f5)),
    home:const Workspace());
}
class ApiError implements Exception {
  final int status; final String detail;
  ApiError(this.status,this.detail);
  @override String toString()=>detail;
}
class Api {
  String token='', refreshToken='';
  final vault=SessionVault(base,storeApp?'store':'vendor');
  bool rememberSession=false;
  Future<void> saveSession() async {
    if(!rememberSession)return;
    try{await vault.save(storeApp?token:refreshToken);}
    catch(_){rememberSession=false;try{await vault.clear();}catch(_){}}
  }
  Future<void>? refreshing;
  int generation=0;
  Future<dynamic> call(String path,{String method='GET',J? body}) async {
    final previous=token, stamp=generation;
    try{return await rawCall(path,method:method,body:body);}
    on ApiError catch(e){
      if(storeApp||e.status!=401||previous.isEmpty||refreshToken.isEmpty||path.startsWith('/api/auth/'))rethrow;
      if(token==previous){
        final pending=refreshing;
        if(pending!=null){await pending;}
        else{
          final old=refreshToken;
          final work=()async{
            final data=obj(await rawCall('/api/auth/refresh',method:'POST',body:{'refresh_token':old}));
            if(generation!=stamp||refreshToken!=old||token!=previous)throw Exception('Session changed.');
            if(obj(data['user'])['role']!='vendor')throw Exception('Wrong account role.');
            token=data['access_token'] as String;refreshToken=data['refresh_token'] as String;
            await saveSession();
          }();
          refreshing=work;
          try{await work;}finally{refreshing=null;}
        }
      }
      if(generation!=stamp||token.isEmpty)throw Exception('Sign in again.');
      return rawCall(path,method:method,body:body);
    }
  }
  Future<dynamic> rawCall(String path,{String method='GET',J? body}) async {
    final uri=Uri.parse('$base$path');
    if(uri.host.isEmpty || (uri.scheme!='https' && (kReleaseMode || uri.scheme!='http' || !['10.0.2.2','127.0.0.1','localhost'].contains(uri.host)))) {
      throw Exception('Configure a secure API endpoint before connecting.');
    }
    final client=HttpClient()..connectionTimeout=const Duration(seconds:15);
    try {
      final req=await client.openUrl(method,uri).timeout(const Duration(seconds:15));
      req.followRedirects=false;
      req.headers.contentType=ContentType.json;
      if(token.isNotEmpty) req.headers.set(HttpHeaders.authorizationHeader,'Bearer $token');
      if(body!=null) req.write(jsonEncode(body));
      final res=await req.close().timeout(const Duration(seconds:30));
      final text=await utf8.decoder.bind(res).join().timeout(const Duration(seconds:30));
      final data=jsonDecode(text);
      if(res.statusCode<200||res.statusCode>=300) throw ApiError(res.statusCode,data is Map && data['detail'] is String ? data['detail'] : 'Request rejected (${res.statusCode})');
      return data;
    } finally {client.close(force:true);}
  }
}
class Workspace extends StatefulWidget {
  const Workspace({super.key});
  @override State<Workspace> createState()=>_WorkspaceState();
}
class _WorkspaceState extends State<Workspace> {
  final api=Api();
  final email=TextEditingController(), password=TextEditingController();
  J? user;
  J inventory={};
  List<J> branches=[],orders=[];
  int tab=0;
  bool busy=false,remember=false;
  @override void initState(){super.initState();restoreSession();}
  Future<void> restoreSession() async {
    if(!api.vault.enabled)return;
    setState(()=>busy=true);
    try{
      final saved=await api.vault.take();
      if(saved==null||saved.isEmpty||!mounted)return;
      J account;
      if(storeApp){
        api.token=saved;
        account=obj(await api.rawCall('/api/v21/store/me'));
        if(account['id']==null||account['store_id']==null)throw Exception('Invalid store session');
        account['role']='store';
      }else{
        final data=obj(await api.rawCall('/api/auth/refresh',method:'POST',body:{'refresh_token':saved}));
        account=obj(data['user']);
        if(account['role']!='vendor')throw Exception('Wrong role');
        api.token=data['access_token'] as String;api.refreshToken=data['refresh_token'] as String;
      }
      if(!mounted)return;
      api.generation++;api.rememberSession=true;remember=true;await api.saveSession();
      if(!mounted)return;
      setState(()=>user=account);
      try{await refresh();}catch(_){if(mounted)setState(()=>failure='Signed in. Refresh to load account data.');}
    }catch(_){
      api.token='';api.refreshToken='';api.rememberSession=false;
      try{await api.vault.clear();}catch(_){}
      if(mounted)setState(()=>failure='Saved session unavailable. Please sign in again.');
    }finally{if(mounted)setState(()=>busy=false);}
  }
  String? failure;
  String get sid=>enc(user?['store_id']);
  String get storePath=>'/api/v21/store/$sid';
  @override void dispose(){email.dispose();password.dispose();super.dispose();}
  Future<void> run(Future<void> Function() task) async {
    if(busy)return;
    setState((){busy=true;failure=null;});
    try{await task();}catch(e){if(mounted)setState(()=>failure=e.toString().replaceFirst('Exception: ',''));}
    finally{if(mounted)setState(()=>busy=false);}
  }
  Future<void> signIn() async {
    final data=obj(await api.call(storeApp?'/api/v21/store/login':'/api/auth/login',method:'POST',body:{'email':email.text.trim(),'password':password.text}));
    final account=obj(data['user']);
    if(account['role']!=(storeApp?'store':'vendor'))throw Exception('Use the account for this application.');
    api.token=data['access_token'] as String;
    api.refreshToken=storeApp?'':(data['refresh_token'] as String? ?? '');
    api.generation++;api.rememberSession=remember&&api.vault.enabled;
    if(api.rememberSession){await api.saveSession();}
    else{try{await api.vault.clear();}catch(_){}}
    if(remember&&!api.rememberSession&&mounted){ScaffoldMessenger.of(context).showSnackBar(const SnackBar(content:Text('Secure session storage unavailable; sign in again next time.')));}
    if(!mounted)return;
    TextInput.finishAutofillContext(shouldSave:true);
    setState((){user=account;tab=0;password.clear();});
    await refresh();
  }
  Future<void> refresh() async {
    if(storeApp){
      final a=obj(await api.call('$storePath/inventory'));
      final b=rows(await api.call('$storePath/orders'));
      if(mounted)setState((){inventory=a;orders=b;});
    }else{
      final a=rows(await api.call('/api/v21/merchant/branches'));
      if(mounted)setState(()=>branches=a);
    }
  }
  Future<bool> confirm(String title,String detail) async {
    return await showDialog<bool>(context:context,builder:(ctx)=>AlertDialog(title:Text(title),content:Text(detail),actions:[TextButton(onPressed:()=>Navigator.pop(ctx,false),child:const Text('Cancel')),FilledButton(onPressed:()=>Navigator.pop(ctx,true),child:const Text('Confirm'))]))??false;
  }
  Future<void> signOut() async {
    api.generation++;api.rememberSession=false;remember=false;try{await api.vault.clear();}catch(_){if(mounted)ScaffoldMessenger.of(context).showSnackBar(const SnackBar(content:Text('Saved session removal failed; server logout will still be attempted.')));}
    if(storeApp){try{await api.call('/api/v21/store/logout',method:'POST');}catch(_){if(mounted)ScaffoldMessenger.of(context).showSnackBar(const SnackBar(content:Text('Server logout not confirmed; session expires automatically.')));}}
    if(!storeApp && api.refreshToken.isNotEmpty){try{await api.call('/api/auth/logout',method:'POST',body:{'refresh_token':api.refreshToken});}catch(_){if(mounted)ScaffoldMessenger.of(context).showSnackBar(const SnackBar(content:Text('Server logout not confirmed.')));}}
    api.refreshToken='';api.token='';if(mounted)setState((){user=null;branches=[];orders=[];inventory={};tab=0;});
  }
  Future<void> addStaff(J branch) async {
    final name=TextEditingController(),mail=TextEditingController(),pw=TextEditingController();
    final ok=await showDialog<bool>(context:context,builder:(ctx)=>AlertDialog(title:const Text('Create branch operator'),content:SingleChildScrollView(child:Column(mainAxisSize:MainAxisSize.min,children:[TextField(controller:name,decoration:const InputDecoration(labelText:'Full name')),TextField(controller:mail,keyboardType:TextInputType.emailAddress,decoration:const InputDecoration(labelText:'Operator email')),TextField(controller:pw,obscureText:true,decoration:const InputDecoration(labelText:'Password (12+ characters)'))])),actions:[TextButton(onPressed:()=>Navigator.pop(ctx,false),child:const Text('Cancel')),FilledButton(onPressed:()=>Navigator.pop(ctx,true),child:const Text('Create'))]));
    final body={'name':name.text.trim(),'email':mail.text.trim(),'password':pw.text};
    name.dispose();mail.dispose();pw.dispose();
    if(ok!=true)return;
    await api.call('/api/v21/merchant/branches/${enc(branch['id'])}/staff',method:'POST',body:body);await refresh();
  }
  Future<void> revoke(J branch,J member) async {
    if(!await confirm('Revoke access?','This operator will immediately lose access to this branch.'))return;
    await api.call('/api/v21/merchant/branches/${enc(branch['id'])}/staff/${enc(member['id'])}',method:'DELETE');await refresh();
  }
  Future<void> branchOrders(J branch) async {
    final data=rows(await api.call('/api/v21/merchant/branches/${enc(branch['id'])}/orders'));
    if(!mounted)return;
    await showDialog<void>(context:context,builder:(ctx)=>AlertDialog(title:Text('${branch['name']} orders'),content:SizedBox(width:400,child:data.isEmpty?const Text('No orders yet'):ListView(shrinkWrap:true,children:data.map((o)=>ListTile(title:Text('${o['id']}'),subtitle:Text('${o['status']}'),trailing:Text(money(o['subtotal'] as num)))).toList())),actions:[TextButton(onPressed:()=>Navigator.pop(ctx),child:const Text('Close'))]));
  }
  Future<void> upload([J? branch]) async {
    final path=branch==null?storePath:'/api/launch/vendor/${enc(branch['id'])}';
    final state=branch==null?obj(await api.call('$path/inventory')):obj(await api.call('$path/sync-state'));
    final reservations=rows(state['reserved']??[]);
    final detail=reservations.isEmpty?'No active reservations.':reservations.map((r)=>'${r['sku']}: ${r['reserved']} reserved').join('\n');
    if(!await confirm('Reconcile physical inventory','$detail\n\nUpload only current unreserved stock allocated to DealBasket. Missing SKUs will be hidden.'))return;
    final file=await openFile(acceptedTypeGroups:const [XTypeGroup(label:'Excel workbook',extensions:['xlsx'],uniformTypeIdentifiers:['org.openxmlformats.spreadsheetml.sheet'])]);
    if(file==null)return;
    if(await file.length()>2097152)throw Exception('Workbook exceeds 2 MB.');
    final body={'expected_revision':state['revision'],'observed_at':DateTime.now().millisecondsSinceEpoch~/1000,'confirmed_unreserved':true,'workbook_b64':base64Encode(await file.readAsBytes())};
    final result=obj(await api.call('$path/preview-excel',method:'POST',body:body));
    if(!mounted)return;
    if(!await confirm('Publish inventory?','${result['rows']} SKUs · ${result['discounted']} discounts · ${result['out_of_stock']} out of stock. This replaces branch inventory visibility.'))return;
    await api.call('$path/sync-excel',method:'POST',body:body);await refresh();
  }
  Widget heading(String title,String detail)=>Padding(padding:const EdgeInsets.only(bottom:16),child:Column(crossAxisAlignment:CrossAxisAlignment.start,children:[Text(title,style:Theme.of(context).textTheme.headlineMedium?.copyWith(fontWeight:FontWeight.bold)),const SizedBox(height:6),Text(detail)]));
  Widget card(Widget child)=>Card(elevation:0,margin:const EdgeInsets.only(bottom:12),child:Padding(padding:const EdgeInsets.all(16),child:child));
  Future<void> settlements() async {
    final data=obj(await api.call('/api/launch/merchant'));
    if(!mounted)return;
    final items=rows(data['orders']);
    await showDialog<void>(context:context,builder:(ctx)=>AlertDialog(title:const Text('Merchant settlements'),content:SizedBox(width:400,child:items.isEmpty?const Text('No settlement records yet'):ListView(shrinkWrap:true,children:items.map((r)=>ListTile(title:Text('${r['store_name']} · ${r['order_id']}'),subtitle:Text('${r['settlement_state']}'),trailing:Text(money(r['merchant_due'] as num)))).toList())),actions:[TextButton(onPressed:()=>Navigator.pop(ctx),child:const Text('Close'))]));
  }

  Future<void> barcodeLookup(String path) async {
    try{await api.call('/api/v31/release');}on ApiError catch(e){if(e.status==404)throw Exception('Barcode lookup requires the V31 backend deployment.');rethrow;}
    if(!mounted)return;
    final controller=TextEditingController();
    String? code;
    try{
      code=await showDialog<String>(context:context,builder:(ctx)=>AlertDialog(title:const Text('Verified barcode'),content:TextField(controller:controller,keyboardType:TextInputType.number,decoration:const InputDecoration(labelText:'GTIN / barcode'),onSubmitted:(v)=>Navigator.pop(ctx,v.trim())),actions:[TextButton(onPressed:()=>Navigator.pop(ctx),child:const Text('Cancel')),FilledButton(onPressed:()=>Navigator.pop(ctx,controller.text.trim()),child:const Text('Look up'))]));
    }finally{controller.dispose();}
    if(code==null||code.isEmpty||!mounted)return;
    final found=rows(await api.call('$path?gtin=${Uri.encodeQueryComponent(code)}'));
    if(!mounted)return;
    await showDialog<void>(context:context,builder:(ctx)=>AlertDialog(title:const Text('Branch barcode result'),content:SizedBox(width:360,child:found.isEmpty?const Text('No verified matching listing in this branch. Ask the admin to verify catalogue identity.'):ListView(shrinkWrap:true,children:found.map((p)=>ListTile(title:Text('${p['name']} · ${p['pack']}'),subtitle:Text('Stock: ${p['stock']} · ${p['visible']==1?'Visible':'Hidden'}'))).toList())),actions:[TextButton(onPressed:()=>Navigator.pop(ctx),child:const Text('Close'))]));
  }
  Future<void> inventoryHealth(String path) async {
    try{await api.call('/api/v31/release');}on ApiError catch(e){if(e.status==404)throw Exception('Inventory health requires the V31 backend deployment.');rethrow;}
    final status=obj(await api.call(path));
    if(!mounted)return;
    await showDialog<void>(context:context,builder:(ctx)=>AlertDialog(title:const Text('Branch inventory health'),
      content:SingleChildScrollView(child:Column(mainAxisSize:MainAxisSize.min,crossAxisAlignment:CrossAxisAlignment.start,children:[
        Text("Listings: ${status['listings']}"),Text("Out of stock: ${status['out_of_stock']}"),
        Text("Low stock (1–5): ${status['low_stock']}"),Text("Hidden: ${status['hidden']}"),
        Text(status['snapshot_stale']==true?'Stock snapshot stale or missing — reconcile before accepting orders.':'Stock snapshot within freshness window.'),
        Text("Revision: ${status['revision']??'Not configured'}"),
        Text(status['pos_registered']==true?'POS credential registered':'POS credential not registered'),
        const Text('Counts describe recorded inventory, not physical stock.')])),
      actions:[TextButton(onPressed:()=>Navigator.pop(ctx),child:const Text('Close'))]));
  }
  Widget merchantView()=>ListView(padding:const EdgeInsets.all(20),children:[
    heading('Your branches','Manage people and performance across your business.'),
    OutlinedButton(onPressed:busy?null:()=>run(settlements),child:const Text('Settlement records')),
    OutlinedButton(onPressed:busy?null:()=>Navigator.of(context).push(MaterialPageRoute<void>(builder:(_)=>SettlementScreen(isAdmin:false,request:(path,{method='GET',body})=>api.call(path,method:method,body:body)))),child:const Text('Test settlements')),
    card(Row(children:[const Icon(Icons.store_mall_directory_outlined,size:36),const SizedBox(width:16),Expanded(child:Text('${branches.length} branches · ${branches.fold<int>(0,(n,b)=>n+(b['order_count'] as num).toInt())} orders',style:const TextStyle(fontWeight:FontWeight.w700,fontSize:19)))])),
    if(branches.isEmpty)const Text('Ask the DealBasket administrator to approve and register your first branch.'),
    ...branches.map((b)=>card(Column(crossAxisAlignment:CrossAxisAlignment.start,children:[
      Text('${b['name']}',style:Theme.of(context).textTheme.titleLarge?.copyWith(fontWeight:FontWeight.bold)),Text('${b['area']}'),const SizedBox(height:12),
      Text('Orders: ${b['order_count']} · Delivered subtotal: ${money(b['delivered_subtotal'] as num)}'),
      Text(b['enabled']==1?'Ordering configured':'Not enabled for launch'),
      OutlinedButton(onPressed:busy?null:()=>run(()=>inventoryHealth('/api/v31/merchant/branches/${enc(b['id'])}/inventory-health')),child:const Text('Inventory health')),
      OutlinedButton(onPressed:busy?null:()=>run(()=>barcodeLookup('/api/v31/merchant/branches/${enc(b['id'])}/barcode')),child:const Text('Barcode lookup')),
      const Divider(),const Text('Branch operators',style:TextStyle(fontWeight:FontWeight.bold)),
      ...rows(b['staff']).map((m)=>ListTile(contentPadding:EdgeInsets.zero,leading:const Icon(Icons.badge_outlined),title:Text('${m['name']}'),subtitle:Text('${m['email']} · ${m['active']==1?'Active':'Revoked'}'),trailing:m['active']==1?IconButton(tooltip:'Revoke operator',onPressed:busy?null:()=>run(()=>revoke(b,m)),icon:const Icon(Icons.person_remove_outlined)):null)),
      Wrap(spacing:10,children:[FilledButton.tonalIcon(onPressed:busy||b['active']!=1||b['verified']!=1?null:()=>run(()=>addStaff(b)),icon:const Icon(Icons.person_add_alt),label:const Text('Add operator')),OutlinedButton(onPressed:busy?null:()=>run(()=>branchOrders(b)),child:const Text('View orders')),OutlinedButton(onPressed:busy||b['revision']==null?null:()=>run(()=>upload(b)),child:const Text('Upload Excel'))])
    ])))
  ]);
  Widget inventoryView()=>ListView(padding:const EdgeInsets.all(20),children:[
    heading('Inventory','${user?['store_name']} · revision ${inventory['revision']??'—'}'),
    card(Column(crossAxisAlignment:CrossAxisAlignment.start,children:[const Text('Excel inventory',style:TextStyle(fontSize:20,fontWeight:FontWeight.bold)),const SizedBox(height:8),const Text('Reconcile allocated stock, preview the workbook and publish a complete snapshot for this branch.'),const SizedBox(height:12),Wrap(spacing:10,children:[FilledButton.icon(onPressed:busy?null:()=>run(upload),icon:const Icon(Icons.upload_file),label:const Text('Upload Excel')),OutlinedButton(onPressed:busy?null:()=>run(()async{if(!await launchUrl(Uri.parse('$base/api/launch/inventory-template.xlsx'),mode:LaunchMode.externalApplication))throw Exception('Unable to open template.');}),child:const Text('Template'))])])),
    ...rows(inventory['products']??[]).map((p)=>card(ListTile(contentPadding:EdgeInsets.zero,leading:const Icon(Icons.inventory_2_outlined),title:Text('${p['name']}'),subtitle:Text('${p['sku']} · ${p['pack']} · ${p['visible']==1?'Visible':'Hidden'}'),trailing:Column(mainAxisAlignment:MainAxisAlignment.center,crossAxisAlignment:CrossAxisAlignment.end,children:[Text(money(p['price'] as num)),Text('${p['stock']} units')]))))
  ]);
  Widget orderView()=>ListView(padding:const EdgeInsets.all(20),children:[heading('Order preparation','Only orders for your assigned branch. Refresh to check for new orders.'),if(orders.isEmpty)const Text('No orders to prepare right now. Orders appear after an eligible customer checkout.'),...orders.map((o){final next=nextStatus('${o['status']}');return card(Column(crossAxisAlignment:CrossAxisAlignment.start,children:[Text('${o['id']}',style:const TextStyle(fontWeight:FontWeight.bold)),Text('${o['status']}'),const Divider(),...rows(o['items']).map((i)=>Text('${i['quantity']} × ${i['name']} · ${i['pack']}')),if(next!=null)FilledButton(onPressed:busy?null:()=>run(()async{await api.call('$storePath/orders/${enc(o['id'])}/status',method:'POST',body:{'status':next});await refresh();}),child:Text('Mark $next'))]));})]);
  @override Widget build(BuildContext context)=>Scaffold(
    appBar:AppBar(title:const Text(appName),actions:user==null?[]:[IconButton(onPressed:busy?null:()=>run(refresh),tooltip:'Refresh',icon:const Icon(Icons.refresh)),IconButton(onPressed:busy?null:()=>run(signOut),tooltip:'Sign out',icon:const Icon(Icons.logout))]),
    body:SafeArea(child:Column(children:[if(busy)const LinearProgressIndicator(),if(failure!=null)Material(color:Theme.of(context).colorScheme.errorContainer,child:Padding(padding:const EdgeInsets.all(12),child:Row(children:[const Icon(Icons.error_outline),const SizedBox(width:8),Expanded(child:Text(failure!))]))),Expanded(child:user==null?Center(child:SingleChildScrollView(padding:const EdgeInsets.all(24),child:ConstrainedBox(constraints:const BoxConstraints(maxWidth:420),child:Column(crossAxisAlignment:CrossAxisAlignment.stretch,children:[Icon(storeApp?Icons.storefront_outlined:Icons.business_center_outlined,size:70,color:Theme.of(context).colorScheme.primary),const SizedBox(height:20),heading(storeApp?'Branch workspace':'Business workspace',storeApp?'Sign in with the operator account created by your merchant.':'Sign in with your approved merchant business account.'),AutofillGroup(onDisposeAction:AutofillContextAction.cancel,child:Column(children:[TextField(controller:email,autofillHints:const [AutofillHints.username],keyboardType:TextInputType.emailAddress,decoration:const InputDecoration(labelText:'Email',border:OutlineInputBorder())),const SizedBox(height:14),TextField(controller:password,autofillHints:const [AutofillHints.password],obscureText:true,decoration:const InputDecoration(labelText:'Password',border:OutlineInputBorder()))])),const SizedBox(height:20),if(api.vault.enabled)CheckboxListTile(value:remember,onChanged:busy?null:(v)=>setState(()=>remember=v??false),title:const Text('Keep me signed in on this private device'),controlAffinity:ListTileControlAffinity.leading),FilledButton(onPressed:busy?null:()=>run(signIn),child:const Text('Sign in')),TextButton(onPressed:busy?null:()=>Navigator.of(context).push(MaterialPageRoute<void>(builder:(_)=>const legacy.DealApp())),child:const Text('Merchant onboarding and account tools'))])))):storeApp?(tab==0?inventoryView():orderView()):merchantView())])),
    bottomNavigationBar:user!=null&&storeApp?NavigationBar(selectedIndex:tab,onDestinationSelected:(i)=>setState(()=>tab=i),destinations:const [NavigationDestination(icon:Icon(Icons.inventory_2_outlined),label:'Inventory'),NavigationDestination(icon:Icon(Icons.receipt_long_outlined),label:'Orders')]):null);
}
