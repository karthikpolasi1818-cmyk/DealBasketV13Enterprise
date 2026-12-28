import 'settlement_screen.dart';
// DEALBASKET_V17_MOBILE
import 'dart:async';
import 'dart:convert';
import 'session_vault.dart';
import 'gps_policy.dart';
import 'package:firebase_core/firebase_core.dart';
import 'package:firebase_messaging/firebase_messaging.dart';
import 'dart:io';
import 'dart:math';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter/foundation.dart' show kReleaseMode;
import 'package:geolocator/geolocator.dart';

const role = String.fromEnvironment('DB_ROLE', defaultValue: 'delivery');
const base = String.fromEnvironment('DB_API', defaultValue: 'https://dealbasket-v26-api.onrender.com');
const names = {'customer':'DealBasket','vendor':'DealBasket Merchant','delivery':'DealBasket Delivery Partner','admin':'DealBasket Admin'};
const ink = Color(0xff62d9f4), mint = Color(0xff164563);
typedef J = Map<String,dynamic>;
J obj(dynamic x) => Map<String,dynamic>.from(x as Map);
List<J> rows(dynamic x) => (x as List).map(obj).toList();
String s(dynamic x) => x?.toString() ?? '';
String money(dynamic x) => '₹'+((num.tryParse(s(x))??0)/100).toStringAsFixed(2);
String enc(dynamic x) => Uri.encodeComponent(s(x));

class ApiError implements Exception { final int status; final String detail; ApiError(this.status,this.detail); @override String toString()=>detail; }
class Api {
  String token='', refresh='';
  final vault=SessionVault(base,role);
  bool rememberSession=false;
  Future<void> saveSession() async {
    if(!rememberSession)return;
    try { await vault.save(refresh); }
    catch (_) { rememberSession=false; try{await vault.clear();}catch(_){} }
  }

  int sessionGeneration=0;
  final client=HttpClient()..connectionTimeout=const Duration(seconds:12);
  Future<void>? refreshing;
  Future<dynamic> call(String path,{String method='GET',Object? data}) async {
    final previous=token;final generation=sessionGeneration;
    try{return await rawCall(path,method:method,data:data);}
    on ApiError catch(e){
      if(e.status!=401||previous.isEmpty||refresh.isEmpty||path.startsWith('/api/auth/'))rethrow;
      if(token==previous){
        final pending=refreshing;
        if(pending!=null){await pending;}
        else{
          final oldRefresh=refresh;
          final work=()async{
            final r=obj(await rawCall('/api/auth/refresh',method:'POST',data:{'refresh_token':oldRefresh}));
            if(refresh!=oldRefresh||token!=previous||sessionGeneration!=generation)throw Exception('Session changed. Sign in again.');
            token=s(r['access_token']);refresh=s(r['refresh_token']);await saveSession();
          }();
          refreshing=work;
          try{await work;}finally{refreshing=null;}
        }
      }
      if(token.isEmpty||generation!=sessionGeneration)throw Exception('Sign in again.');
      return rawCall(path,method:method,data:data);
    }
  }
  Future<dynamic> rawCall(String path,{String method='GET',Object? data}) async {
    final uri=Uri.parse(base+path);
    if(kReleaseMode && (uri.scheme!='https'||uri.host.isEmpty||['localhost','127.0.0.1','10.0.2.2'].contains(uri.host)))throw Exception('Release requires a public HTTPS API.');
    if(uri.scheme!='https' && !(uri.scheme=='http' && ['10.0.2.2','127.0.0.1','localhost'].contains(uri.host)))throw Exception('Use HTTPS for remote APIs; HTTP is allowed only for local emulator/loopback.');
    final req=await client.openUrl(method,uri).timeout(const Duration(seconds:15));
    req.followRedirects=false;
    req.headers.set('Accept','application/json');
    if(token.isNotEmpty) req.headers.set('Authorization','Bearer $token');
    if(data!=null){req.headers.contentType=ContentType.json;req.write(jsonEncode(data));}
    final res=await req.close().timeout(const Duration(seconds:30));
    final raw=await res.transform(utf8.decoder).join().timeout(const Duration(seconds:30));
    dynamic result;
    try {result=jsonDecode(raw);} catch(_){throw Exception('Server returned HTTP ${res.statusCode}');}
    if(res.statusCode<200||res.statusCode>=300) throw ApiError(res.statusCode,result is Map ? s(result['detail']) : 'HTTP ${res.statusCode}');
    return result;
  }
}
void main()=>runApp(MaterialApp(debugShowCheckedModeBanner:false,title:names[role]!,
  theme:ThemeData(useMaterial3:true,colorScheme:ColorScheme.fromSeed(seedColor:ink,brightness:Brightness.dark),scaffoldBackgroundColor:const Color(0xff081b31),
    inputDecorationTheme:InputDecorationTheme(filled:true,fillColor:const Color(0xff102d49),border:OutlineInputBorder(borderRadius:BorderRadius.circular(10),borderSide:BorderSide.none)),
    cardTheme:CardThemeData(color:const Color(0xff123451),elevation:0,shape:RoundedRectangleBorder(borderRadius:BorderRadius.circular(14)))),
  home:const DealApp()));
class DealApp extends StatefulWidget {const DealApp({super.key}); @override State<DealApp> createState()=>_DealAppState();}
class _DealAppState extends State<DealApp> with WidgetsBindingObserver {
  final api=Api(); final email=TextEditingController(), password=TextEditingController(), name=TextEditingController(), search=TextEditingController();
  J user={}, health={}, dashboard={}; List<J> products=[],stores=[],categories=[],cart=[],orders=[],inventory=[],applications=[],offers=[],earnings=[],notes=[];
  bool busy=false,register=false,onlyOffers=false,located=false; int tab=0,cat=0,offset=0; String selectedStore='',address='',message='';
  double lat=0,lon=0,radius=15; String? idem; J? pendingCheckout; 
  Timer? activityTimer;
  StreamSubscription<Position>? gpsStream;
  final gpsPolicy=GpsPolicy();
  int gpsGeneration=0;
  void stopGps(){
    gpsGeneration++;autoGps=false;activityTimer?.cancel();gpsStream?.cancel();gpsStream=null;
    gpsPolicy.reset();
  }
  Future<void> reportStreamPosition(Position p,int generation) async {
    if(!mounted||!autoGps||generation!=gpsGeneration||user.isEmpty||ticking)return;
    if(!gpsPolicy.take())return;
    ticking=true;
    try {
      final response=obj(await api.call('/api/v17/gps/heartbeat',method:'POST',data:{'lat':p.latitude,'lon':p.longitude}));
      if(!mounted||generation!=gpsGeneration)return;
      if(response['available']!=true&&(response['updated_orders'] as num? ?? 0)==0){
        setState(stopGps);toast('Location sharing stopped: no online or active delivery.');
      }
    }catch(_){if(mounted&&generation==gpsGeneration){setState(stopGps);toast('Location sharing paused. Check connection and permissions.');}}
    finally{ticking=false;}
  }

  bool autoGps=false, ticking=false;
  String? pushToken;
  StreamSubscription<String>? pushRefresh;
  StreamSubscription<RemoteMessage>? foregroundPush;
  bool remember=false;
  @override void initState(){super.initState();WidgetsBinding.instance.addObserver(this);ping();restoreSession();}
  Future<void> restoreSession() async {
    if(!api.vault.enabled)return;
    setState(()=>busy=true);
    try {
      final saved=await api.vault.take();
      if(saved==null||saved.isEmpty||!mounted)return;
      final data=obj(await api.rawCall('/api/auth/refresh',method:'POST',data:{'refresh_token':saved}));
      final account=obj(data['user']);
      if(account['role']!=role||s(data['access_token']).isEmpty||s(data['refresh_token']).isEmpty)throw Exception('Invalid saved session');
      if(!mounted)return;
      api.sessionGeneration++;api.token=s(data['access_token']);api.refresh=s(data['refresh_token']);
      api.rememberSession=true;remember=true;await api.saveSession();
      if(!mounted)return;
      setState(()=>user=account);
      try{await refreshAll();}catch(_){toast('Signed in. Refresh to load account data.');}
    }catch(_){
      api.token='';api.refresh='';api.rememberSession=false;
      try{await api.vault.clear();}catch(_){}
      if(mounted)toast('Saved session unavailable. Please sign in again.');
    }finally{if(mounted)setState(()=>busy=false);}
  }
  Future<void> rememberCurrentSession() async {
    api.rememberSession=remember&&api.vault.enabled;
    if(api.rememberSession){
      await api.saveSession();
      if(!api.rememberSession)toast('Secure session storage unavailable; sign in again next time.');
    }else{try{await api.vault.clear();}catch(_){toast('Could not clear old saved session.');}}
  }

  @override void didChangeAppLifecycleState(AppLifecycleState state){
    if(state==AppLifecycleState.detached){stopGps();return;}
    if(Platform.isAndroid)return; // Explicit Android foreground service owns the active stream.
    if(state==AppLifecycleState.resumed && autoGps){startActivity();}
    else if(state!=AppLifecycleState.resumed){activityTimer?.cancel();}
  }
  void startActivity(){
    activityTimer?.cancel();
    activityTimer=Timer.periodic(const Duration(seconds:25),(_)=>activityTick());
  }
  Future<void> activityTick() async {
    if(!mounted || busy || ticking || user.isEmpty || !autoGps || role!='delivery')return;
    ticking=true;
    try{
      final owner=user['id'];
      final p=await position();
      if(user['id']!=owner||!mounted||!autoGps||user.isEmpty||WidgetsBinding.instance.lifecycleState!=AppLifecycleState.resumed)return;
      await api.call('/api/v17/gps/heartbeat',method:'POST',data:{'lat':p.latitude,'lon':p.longitude});
      if(mounted&&autoGps&&user.isNotEmpty)await loadOrders();
    }catch(e){if(mounted){setState(()=>autoGps=false);activityTimer?.cancel();toast('Automatic GPS paused. Re-enable after checking connection or permissions.');}}
    finally{ticking=false;}
  }
  Future<void> toggleGps() async {
    if(autoGps){setState(stopGps);return;}
    if(!await confirm('Share delivery location',Platform.isAndroid?'While online or delivering, share GPS with DealBasket about every 25 seconds. Android may continue while the app is minimized with a visible service notification. Stop sharing or go offline at any time. Force-stop ends tracking.':'Share current location only while this app is visible. Stop whenever you wish.'))return;
    final initial=await position();
    if(!mounted||user.isEmpty)return;
    setState(()=>autoGps=true);
    if(!Platform.isAndroid){startActivity();return;}
    final generation=++gpsGeneration;
    gpsStream=Geolocator.getPositionStream(locationSettings:AndroidSettings(
      accuracy:LocationAccuracy.high,distanceFilter:0,intervalDuration:const Duration(seconds:25),
      foregroundNotificationConfig:const ForegroundNotificationConfig(
        notificationTitle:'DealBasket delivery location',notificationText:'Location sharing active. Open DealBasket to stop.',setOngoing:true)
    )).listen((p)=>reportStreamPosition(p,generation),onError:(Object error){
      if(mounted&&generation==gpsGeneration){setState(stopGps);toast('GPS service stopped. Re-enable when ready.');}
    },onDone:(){if(mounted&&generation==gpsGeneration)setState(stopGps);});
    await reportStreamPosition(initial,generation);
  }
  Future<void> enablePush() async {
    final st=obj(await api.call('/api/v17/status'));
    if(st['fcm_configured']!=true)throw Exception('Firebase server is not configured.');
    if(Firebase.apps.isEmpty){
      const appId=String.fromEnvironment('DB_FIREBASE_APP_ID');
      const apiKey=String.fromEnvironment('DB_FIREBASE_API_KEY');
      const project=String.fromEnvironment('DB_FIREBASE_PROJECT');
      const sender=String.fromEnvironment('DB_FIREBASE_SENDER');
      if([appId,apiKey,project,sender].any((v)=>v.isEmpty))throw Exception('Firebase client build configuration is missing.');
      await Firebase.initializeApp(options:const FirebaseOptions(apiKey:apiKey,appId:appId,messagingSenderId:sender,projectId:project));
    }
    final m=FirebaseMessaging.instance;
    final p=await m.requestPermission();
    if(![AuthorizationStatus.authorized,AuthorizationStatus.provisional].contains(p.authorizationStatus))throw Exception('Notification permission not granted.');
    final t=await m.getToken();
    if(t==null)throw Exception('Firebase token unavailable.');
    await api.call('/api/v17/devices',method:'PUT',data:{'token':t});
    pushToken=t;
    await pushRefresh?.cancel();
    pushRefresh=m.onTokenRefresh.listen((newToken) async {
      if(user.isEmpty)return;
      try{
        if(pushToken!=null)await api.call('/api/v17/devices/remove',method:'POST',data:{'token':pushToken});
        await api.call('/api/v17/devices',method:'PUT',data:{'token':newToken});
        pushToken=newToken;
      }catch(_){if(mounted)toast('Push registration needs attention.');}
    });
    await foregroundPush?.cancel();
    foregroundPush=FirebaseMessaging.onMessage.listen((_) {if(mounted&&user.isNotEmpty)toast('New activity — refresh orders or inbox.');});
    if(mounted)setState((){});
    toast('Notifications enabled on this device.');
  }
  Future<void> disablePush() async {
    await pushRefresh?.cancel();await foregroundPush?.cancel();
    final t=pushToken;
    if(t!=null)await api.call('/api/v17/devices/remove',method:'POST',data:{'token':t});
    if(Firebase.apps.isNotEmpty)await FirebaseMessaging.instance.deleteToken();
    pushToken=null;
    if(mounted)setState((){});
  }
  Future<void> supportDesk() async {
    while(mounted){
      final tickets=rows(await api.call('/api/v17/support'));
      if(!mounted)return;
      final selected=await showDialog<String>(context:context,builder:(c)=>AlertDialog(title:const Text('Support'),content:SizedBox(width:350,child:ListView(shrinkWrap:true,children:tickets.map((t)=>ListTile(title:Text(s(t['subject'])),subtitle:Text(s(t['status'])),onTap:()=>Navigator.pop(c,s(t['id'])))).toList())),actions:[TextButton(onPressed:()=>Navigator.pop(c),child:const Text('Close')),if(role!='admin')TextButton(onPressed:()=>Navigator.pop(c,'NEW'),child:const Text('New ticket'))]));
      if(selected==null)return;
      if(selected=='NEW'){
        final subject=await prompt('Subject');if(subject==null)return;
        final body=await prompt('Describe your issue (do not include passwords, OTPs or bank details)',multi:true);if(body==null)return;
        final oid=await prompt('Order ID (optional)');
        await api.call('/api/v17/support',method:'POST',data:{'subject':subject,'body':body,if(oid!=null&&oid.trim().isNotEmpty)'order_id':oid.trim()});
      }else{
        final ticket=obj(await api.call('/api/v17/support/${enc(selected)}'));
        if(!mounted)return;
        final choice=await showDialog<String>(context:context,builder:(c)=>AlertDialog(title:Text(s(ticket['subject'])),content:SizedBox(width:350,child:ListView(shrinkWrap:true,children:rows(ticket['messages']).map((m)=>ListTile(title:Text(s(m['body'])),subtitle:Text(s(m['role'])))).toList())),actions:[TextButton(onPressed:()=>Navigator.pop(c),child:const Text('Back')),if(ticket['status']=='OPEN')TextButton(onPressed:()=>Navigator.pop(c,'reply'),child:const Text('Reply')),if(role=='admin')TextButton(onPressed:()=>Navigator.pop(c,'state'),child:Text(ticket['status']=='OPEN'?'Close ticket':'Reopen ticket'))]));
        if(choice=='reply'){final body=await prompt('Reply',multi:true);if(body!=null)await api.call('/api/v17/support/${enc(selected)}/messages',method:'POST',data:{'body':body});}
        if(choice=='state')await api.call('/api/v17/support/${enc(selected)}/state',method:'PUT',data:{'closed':ticket['status']=='OPEN'});
      }
    }
  }
  Future<void> showJson(String title,dynamic data) async {
    if(!mounted)return;
    await showDialog<void>(context:context,builder:(c)=>AlertDialog(title:Text(title),content:SingleChildScrollView(child:Text(const JsonEncoder.withIndent('  ').convert(data))),actions:[TextButton(onPressed:()=>Navigator.pop(c),child:const Text('Close'))]));
  }
  Future<void> testQr() async {
    final raw=await prompt('TEST amount in paise (100 = ₹1)');
    if(raw==null)return;
    final amount=int.tryParse(raw);
    if(amount==null||amount<100||amount>100000)throw Exception('Enter 100–100000 paise.');
    if(!await confirm('Sandbox QR only','This is isolated from real checkout. Do not make a real payment.'))return;
    final q=obj(await api.call('/api/v15/test/qr',method:'POST',data:{'amount_paise':amount}));
    if(!mounted)return;
    await showDialog<void>(context:context,builder:(c)=>AlertDialog(title:const Text('TEST QR — not a live order'),content:SingleChildScrollView(child:Column(mainAxisSize:MainAxisSize.min,children:[Text(s(q['id'])),Text(money(q['amount'])),Image.network(s(q['image_url']),errorBuilder:(_,__,___)=>const Text('QR image unavailable'))])),actions:[TextButton(onPressed:()=>Navigator.pop(c),child:const Text('Close'))]));
  }
  Future<void> reconcileTest() async {
    final ref=await prompt('Test QR reference');if(ref==null)return;
    await showJson('Test reconciliation',await api.call('/api/v15/test/qr/${enc(ref)}/reconcile',method:'POST'));
  }
  Future<void> refundTest() async {
    final ref=await prompt('Test QR reference');if(ref==null)return;
    final raw=await prompt('Test refund amount in paise');if(raw==null)return;
    final amount=int.tryParse(raw);if(amount==null||amount<1)throw Exception('Invalid amount');
    if(!await confirm('Test refund only','No real payout or live refund will occur.'))return;
    await showJson('Test refund',await api.call('/api/v15/test/qr/${enc(ref)}/refund',method:'POST',data:{'amount_paise':amount}));
  }
  Future<void> recordSettlement(String kind) async {
    final oid=await prompt('Delivered order ID');if(oid==null)return;
    final raw=await prompt('Actual amount in paise');if(raw==null)return;
    final amt=int.tryParse(raw);if(amt==null||amt<0)throw Exception('Invalid amount');
    final ref=await prompt('Verified external transaction / cash reference');if(ref==null)return;
    if(!await confirm('Record only','Confirm this cash reconciliation or external payment really occurred. DealBasket will not transfer money.'))return;
    await showJson('Accounting record',await api.call(kind=='rider'?'/api/v15/admin/rider-earnings/${enc(oid)}':'/api/launch/admin/merchant-ledger/${enc(oid)}/$kind',method:kind=='rider'?'POST':'PUT',data:kind=='rider'?{'amount_paise':amt,'external_reference':ref,'confirmed_external_payment':true}:{'amount':amt,'reference':ref,'confirmed':true}));
  }
  @override void dispose(){stopGps();pushRefresh?.cancel();foregroundPush?.cancel();WidgetsBinding.instance.removeObserver(this);for(final c in [email,password,name,search]){c.dispose();}api.client.close(force:true);super.dispose();}
  void toast(String v){if(mounted) ScaffoldMessenger.of(context).showSnackBar(SnackBar(content:Text(v)));}
  Future<void> ping() async {try{health=obj(await api.call('/api/health'));if(mounted)setState((){});}catch(e){if(mounted)setState(()=>message='Unable to connect to DealBasket. Check your internet connection and try again.');}}
  Future<void> run(Future<void> Function() f) async {if(busy)return;setState(()=>busy=true);try{await f();}catch(e){toast(e.toString().replaceFirst('Exception: ',''));}finally{if(mounted)setState(()=>busy=false);}}
  String get loc=>'lat=$lat&lon=$lon&radius=$radius';
  Future<void> signIn() async {final data=obj(await api.call('/api/auth/${register?'register':'login'}',method:'POST',data:{'email':email.text.trim(),'password':password.text,if(register)'name':name.text.trim()}));
    final u=obj(data['user']);if(u['role']!=role){api.token='';throw Exception('This application requires a ${names[role]} account.');}
    api.sessionGeneration++;api.token=s(data['access_token']);api.refresh=s(data['refresh_token']);await rememberCurrentSession();TextInput.finishAutofillContext(shouldSave:true);password.clear();setState(()=>user=u);await refreshAll();}
  Future<void> signOut() async {stopGps();api.sessionGeneration++;api.rememberSession=false;remember=false;try{await api.vault.clear();}catch(_){toast('Saved session removal failed; server logout will still be attempted.');}stopGps();try{await disablePush();}catch(_){try{if(Firebase.apps.isNotEmpty)await FirebaseMessaging.instance.deleteToken();}catch(_){}toast('Could not confirm push removal; generic notifications may persist until expiry.');pushToken=null;}try{await api.call('/api/auth/logout',method:'POST',data:{'refresh_token':api.refresh});}catch(_){} api.token='';api.refresh='';setState((){user={};tab=0;cart=[];orders=[];products=[];stores=[];inventory=[];dashboard={};applications=[];offers=[];earnings=[];notes=[];pendingCheckout=null;idem=null;located=false;address='';search.clear();});}
  Future<Position> position() async {if(!await Geolocator.isLocationServiceEnabled())throw Exception('Enable device location.');var permission=await Geolocator.checkPermission();if(permission==LocationPermission.denied)permission=await Geolocator.requestPermission();if(permission==LocationPermission.denied||permission==LocationPermission.deniedForever)throw Exception('Grant location permission in Android settings.');return Geolocator.getCurrentPosition(locationSettings:const LocationSettings(accuracy:LocationAccuracy.high,timeLimit:Duration(seconds:20)));}
  Future<void> chooseLocation() async {final a=TextEditingController(text:address), x=TextEditingController(text:located?'$lat':''), y=TextEditingController(text:located?'$lon':'');
    final result=await showDialog<bool>(context:context,builder:(ctx)=>StatefulBuilder(builder:(ctx,ss)=>AlertDialog(title:const Text('Delivery location'),content:SingleChildScrollView(child:Column(mainAxisSize:MainAxisSize.min,children:[TextField(controller:a,decoration:const InputDecoration(labelText:'Full delivery address')),const SizedBox(height:8),TextField(controller:x,keyboardType:const TextInputType.numberWithOptions(decimal:true,signed:true),decoration:const InputDecoration(labelText:'Latitude')),TextField(controller:y,keyboardType:const TextInputType.numberWithOptions(decimal:true,signed:true),decoration:const InputDecoration(labelText:'Longitude')),TextButton.icon(onPressed:()async{try{final p=await position();x.text='${p.latitude}';y.text='${p.longitude}';}catch(e){toast('$e');}},icon:const Icon(Icons.my_location),label:const Text('Use GPS')),TextButton(onPressed:()async{try{final r=obj(await api.call('/api/location/resolve',method:'POST',data:{'address':a.text}));final results=rows(r['results']);if(results.isEmpty)throw Exception('Address not found');x.text=s(results.first['lat']);y.text=s(results.first['lon']);if(x.text.isEmpty||y.text.isEmpty)throw Exception('Coordinates not returned');}catch(e){toast('$e');}},child:const Text('Find address using Maps'))])),actions:[TextButton(onPressed:()=>Navigator.pop(ctx,false),child:const Text('Cancel')),FilledButton(onPressed:()=>Navigator.pop(ctx,true),child:const Text('Confirm'))])));
    if(result==true){final xx=double.tryParse(x.text),yy=double.tryParse(y.text);if(xx==null||yy==null||!xx.isFinite||!yy.isFinite||xx.abs()>90||yy.abs()>180||a.text.trim().length<4){toast('Enter a valid address and coordinates');}else{setState((){address=a.text.trim();lat=xx;lon=yy;located=true;selectedStore='';cat=0;});if(busy){await loadShop();}else{await run(loadShop);}}}a.dispose();x.dispose();y.dispose();}
  Future<void> loadShop({bool more=false}) async {if(!located)return;if(!more)offset=0;final data=rows(await api.call('/api/products?$loc&q=${enc(search.text)}&store_id=${enc(selectedStore)}&category=$cat&price_filter=${onlyOffers?'offers':'all'}&limit=60&offset=$offset'));
    if(!more){stores=rows(await api.call('/api/stores?$loc'));categories=rows(await api.call('/api/categories'));if(selectedStore.isNotEmpty&&!stores.any((st)=>s(st['id'])==selectedStore)){selectedStore='';}}
    setState((){products=more?[...products,...data]:data;offset+=data.length;});}
  Future<void> loadOrders() async {orders=rows(await api.call('/api/orders'));if(mounted)setState((){});}
  Future<void> refreshAll() async {await ping();await loadOrders();
    if(role=='customer'){cart=rows(await api.call('/api/cart'));await loadShop();}
    if(role=='vendor'){dashboard=obj(await api.call('/api/platform/vendor'));inventory=rows(await api.call('/api/vendor/inventory'));}
    if(role=='delivery'){dashboard=obj(await api.call('/api/platform/rider'));if(health['launch_mode']==true){offers=rows(await api.call('/api/v15/rider/offers'));earnings=rows(await api.call('/api/v15/rider-earnings'));}}
    if(role=='admin'){dashboard=obj(await api.call('/api/admin/metrics'));applications=rows(await api.call('/api/platform/applications'));}
    if(mounted)setState((){});}
  int qty(String id){for(final group in cart){for(final item in rows(group['items'])){if(s(item['id'])==id)return item['quantity'] as int;}}return 0;}
  Future<void> change(J p,int delta) async {if(pendingCheckout!=null)throw Exception('Resolve unconfirmed checkout first.');if(!located)throw Exception('Select your delivery location first');cart=rows(await api.call('/api/cart/${enc(p['id'])}?$loc',method:'PUT',data:{'quantity':max(0,min(99,qty(s(p['id']))+delta))}));setState((){});}
  Future<void> submitCheckout() async {try{final result=obj(await api.call('/api/checkout',method:'POST',data:pendingCheckout));pendingCheckout=null;idem=null;await refreshAll();toast('Order confirmed: ${s(obj(result['parent'])['id'])}');setState(()=>tab=2);} on ApiError catch(e){if(e.status>=400&&e.status<500&&e.status!=401){pendingCheckout=null;idem=null;} rethrow;}}
  Future<void> checkout() async {if(pendingCheckout!=null){await submitCheckout();return;}
    if(!located||cart.isEmpty)throw Exception('Choose location and add products');
    if(cart.length>3&&health['launch_mode']==true)throw Exception('Live checkout allows up to three stores. Remove other items or order separately.');
    final dest=cart.map((g)=>{'store_id':g['store_id'],'label':'Home','address':address,'lat':lat,'lon':lon,'radius':radius,'slot':'ASAP','substitution':false}).toList();
    J quote={};if(health['launch_mode']==true)quote=obj(await api.call('/api/launch/quote',method:'POST',data:{'stores':dest}));
    if(!mounted)return;
    final total=quote['total']??cart.fold<num>(0,(a,g)=>a+(g['total'] as num));
    final confirmed=await confirm('Confirm cash on delivery','${cart.length} store orders • ${money(total)}\n$address\n${rows(quote['stores']??[]).map((g)=>"${g['store_name']}: estimated ${g['eta_minutes']} min").join('\n')}');
    if(!confirmed)return;
    idem=List.generate(24,(_)=>Random.secure().nextInt(16).toRadixString(16)).join();
    pendingCheckout={'stores':dest,'method':'COD','idempotency_key':idem,'quote_id':s(quote['quote_id'])};
    await submitCheckout();
  }
  Future<bool> confirm(String title,String body) async => await showDialog<bool>(context:context,builder:(c)=>AlertDialog(title:Text(title),content:Text(body),actions:[TextButton(onPressed:()=>Navigator.pop(c,false),child:const Text('Cancel')),FilledButton(onPressed:()=>Navigator.pop(c,true),child:const Text('Confirm'))]))??false;
  Future<String?> prompt(String title,{String initial='',bool multi=false}) async {final c=TextEditingController(text:initial);final value=await showDialog<String>(context:context,builder:(ctx)=>AlertDialog(title:Text(title),content:TextField(controller:c,maxLines:multi?8:1),actions:[TextButton(onPressed:()=>Navigator.pop(ctx),child:const Text('Cancel')),FilledButton(onPressed:()=>Navigator.pop(ctx,c.text),child:const Text('Continue'))]));c.dispose();return value;}
  Widget action(String label,Future<void> Function() f,{IconData? icon})=>FilledButton.tonalIcon(onPressed:busy?null:()=>run(f),icon:Icon(icon??Icons.arrow_forward),label:Text(label));
  Widget heading(String t)=>Padding(padding:const EdgeInsets.symmetric(vertical:10),child:Text(t,style:const TextStyle(fontSize:22,fontWeight:FontWeight.w800,color:ink)));
  Widget empty(String t)=>Padding(padding:const EdgeInsets.all(24),child:Center(child:Text(t,textAlign:TextAlign.center)));
  Widget panel(Widget w)=>Card(child:Padding(padding:const EdgeInsets.all(14),child:w));
  Widget login()=>Scaffold(body:SafeArea(child:Center(child:SingleChildScrollView(padding:const EdgeInsets.all(24),child:Column(crossAxisAlignment:CrossAxisAlignment.stretch,children:[const Icon(Icons.local_mall_rounded,color:ink,size:70),const SizedBox(height:18),Text(names[role]!,textAlign:TextAlign.center,style:const TextStyle(fontSize:32,fontWeight:FontWeight.w900,color:ink)),const SizedBox(height:8),Text(health['status']=='healthy'?'Connected to existing DealBasket API':message.isEmpty?'Checking connection…':message,textAlign:TextAlign.center),const SizedBox(height:30),if(register)TextField(controller:name,decoration:const InputDecoration(labelText:'Full name')),const SizedBox(height:8),AutofillGroup(onDisposeAction:AutofillContextAction.cancel,child:Column(children:[TextField(controller:email,autofillHints:const [AutofillHints.username],keyboardType:TextInputType.emailAddress,decoration:const InputDecoration(labelText:'Email')),const SizedBox(height:8),TextField(controller:password,autofillHints:const [AutofillHints.password],obscureText:true,decoration:const InputDecoration(labelText:'Password'))])),const SizedBox(height:16),if(api.vault.enabled)CheckboxListTile(value:remember,onChanged:busy?null:(v)=>setState(()=>remember=v??false),title:const Text('Keep me signed in on this private device'),controlAffinity:ListTileControlAffinity.leading),FilledButton(onPressed:busy?null:()=>run(signIn),child:Text(register?'Create account':'Sign in')),if(role=='customer')TextButton(onPressed:()=>setState(()=>register=!register),child:Text(register?'Already registered? Sign in':'Create customer account')),if(role=='vendor'||role=='delivery')TextButton(onPressed:busy?null:()=>run(apply),child:const Text('Become a delivery partner')),TextButton(onPressed:ping,child:const Text('Check connection')),if(busy)const LinearProgressIndicator()])))));
  Future<void> apply() async {
    final legal=TextEditingController(text:name.text), mail=TextEditingController(text:email.text), pass=TextEditingController(text:password.text), phone=TextEditingController(), vehicle=TextEditingController();
    try{
      final accepted=await showDialog<bool>(context:context,builder:(ctx)=>AlertDialog(
        title:const Text('Become a delivery partner'),
        content:SizedBox(width:480,child:SingleChildScrollView(child:Column(mainAxisSize:MainAxisSize.min,crossAxisAlignment:CrossAxisAlignment.stretch,children:[
          const Text('Complete your details for manual administrator review.'),
          const SizedBox(height:15),
          TextField(controller:legal,decoration:const InputDecoration(labelText:'Full name')),const SizedBox(height:10),
          TextField(controller:phone,keyboardType:TextInputType.phone,decoration:const InputDecoration(labelText:'Mobile number',hintText:'+91…')),const SizedBox(height:10),
          TextField(controller:mail,keyboardType:TextInputType.emailAddress,decoration:const InputDecoration(labelText:'Email')),const SizedBox(height:10),
          TextField(controller:pass,obscureText:true,decoration:const InputDecoration(labelText:'Password',helperText:'At least 12 characters')),const SizedBox(height:10),
          TextField(controller:vehicle,decoration:const InputDecoration(labelText:'Vehicle type / registration reference')),const SizedBox(height:10),
          const Text('Do not enter bank account numbers, government ID numbers or licence details here. Provide verified documents securely to the operator separately.')
        ]))),actions:[TextButton(onPressed:()=>Navigator.pop(ctx,false),child:const Text('Cancel')),FilledButton(onPressed:()=>Navigator.pop(ctx,true),child:const Text('Submit application'))]));
      if(accepted!=true)return;
      final full=legal.text.trim(),em=mail.text.trim(),ph=phone.text.trim(),vh=vehicle.text.trim();
      if(full.length<2||!em.contains('@')||pass.text.length<12||!RegExp(r'^\+?[0-9]{10,15}$').hasMatch(ph)||vh.isEmpty){toast('Enter valid contact details, vehicle reference and a 12-character password.');return;}
      final pos=await position();
      final r=await api.call('/api/platform/apply',method:'POST',data:{'phone':ph,'vehicle':vh,'kind':'delivery','name':full,'email':em,'password':pass.text,'lat':pos.latitude,'lon':pos.longitude});
      toast('Application submitted: ${s(obj(r)['id'])}. Await admin verification.');
    }finally{legal.dispose();mail.dispose();pass.dispose();phone.dispose();vehicle.dispose();}
  }
  Widget image(J p){final raw=s(p['image_url']);final u=Uri.tryParse(raw);if(u==null||(u.scheme!='https'&&!raw.startsWith('/')))return const Center(child:Icon(Icons.inventory_2_outlined,size:48,color:Color(0xff7aa99b)));return Image.network(raw.startsWith('/')?base+raw:raw,fit:BoxFit.contain,errorBuilder:(_,__,___)=>const Icon(Icons.inventory_2_outlined,size:42,color:Colors.grey));}
  Widget product(J p)=>panel(Column(crossAxisAlignment:CrossAxisAlignment.start,children:[Expanded(child:Stack(children:[Positioned.fill(child:image(p)),if(p['on_offer']==true)Align(alignment:Alignment.topLeft,child:Chip(backgroundColor:mint,label:Text('${p['discount_pct']}% off',style:const TextStyle(fontSize:10))))])),Text(s(p['name']),maxLines:2,overflow:TextOverflow.ellipsis,style:const TextStyle(fontWeight:FontWeight.w700)),Text('${p['pack']} · ${p['store_name']}',maxLines:1,overflow:TextOverflow.ellipsis,style:const TextStyle(fontSize:11)),Row(children:[Expanded(child:Text(money(p['price']),style:const TextStyle(fontWeight:FontWeight.w800,fontSize:16))),if(p['on_offer']==true)Text(money(p['mrp']),style:const TextStyle(decoration:TextDecoration.lineThrough,fontSize:11))]),Row(mainAxisAlignment:MainAxisAlignment.center,children:[if(qty(s(p['id']))>0)...[IconButton(onPressed:busy?null:()=>run(()=>change(p,-1)),icon:const Icon(Icons.remove_circle_outline)),Text('${qty(s(p['id']))}'),IconButton(onPressed:busy?null:()=>run(()=>change(p,1)),icon:const Icon(Icons.add_circle_outline))]else Expanded(child:OutlinedButton(onPressed:busy?null:()=>run(()=>change(p,1)),child:const Text('ADD +')))])]));
  Widget shop()=>ListView(padding:const EdgeInsets.all(14),children:[panel(Column(crossAxisAlignment:CrossAxisAlignment.start,children:[const Text('DELIVER TO',style:TextStyle(fontSize:11,fontWeight:FontWeight.w800,color:ink)),TextButton.icon(onPressed:chooseLocation,icon:const Icon(Icons.location_on_outlined),label:Text(located?address:'Choose delivery location')),const Text('Fresh finds from authorized local shops',style:TextStyle(fontSize:23,fontWeight:FontWeight.w900,color:ink)),const SizedBox(height:10),const Text('Shop groceries, everyday essentials and real offers. Delivery estimates depend on shop and rider availability.')])),
    TextField(controller:search,onSubmitted:(_)=>run(loadShop),decoration:InputDecoration(hintText:'Search products or brands',prefixIcon:const Icon(Icons.search),suffixIcon:IconButton(onPressed:()=>run(loadShop),icon:const Icon(Icons.arrow_forward)))),
    if(!located)empty('Set your location to browse orderable stock.')else ...[
    Row(children:[Expanded(child:DropdownButtonFormField<String>(initialValue:selectedStore,isExpanded:true,items:[const DropdownMenuItem(value:'',child:Text('All nearby shops')),...stores.map((st)=>DropdownMenuItem(value:s(st['id']),child:Text(s(st['name']),overflow:TextOverflow.ellipsis)))],onChanged:(v){selectedStore=v??'';run(loadShop);})),const SizedBox(width:8),FilterChip(label:const Text('Offers'),selected:onlyOffers,onSelected:(v){onlyOffers=v;run(loadShop);})]),
    SingleChildScrollView(scrollDirection:Axis.horizontal,child:Row(children:[ChoiceChip(label:const Text('All'),selected:cat==0,onSelected:(_){cat=0;run(loadShop);}),...categories.map((c)=>Padding(padding:const EdgeInsets.only(left:6),child:ChoiceChip(label:Text(s(c['name'])),selected:cat==c['id'],onSelected:(_){cat=int.tryParse(s(c['id']))??0;run(loadShop);}))) ])),
    heading('Shop nearby'),if(products.isEmpty)empty('No eligible products for this location. Try another address or check partner stock and launch settings.')else GridView.builder(physics:const NeverScrollableScrollPhysics(),shrinkWrap:true,gridDelegate:const SliverGridDelegateWithFixedCrossAxisCount(crossAxisCount:2,childAspectRatio:.69,crossAxisSpacing:5,mainAxisSpacing:5),itemCount:products.length,itemBuilder:(_,i)=>product(products[i])),
    if(products.isNotEmpty&&offset%60==0)action('Load more',()=>loadShop(more:true)),
    ]]);
  Widget cartPage()=>ListView(padding:const EdgeInsets.all(14),children:[heading('Your baskets'),if(cart.isEmpty)empty('Your cart is empty'),...cart.map((g)=>panel(Column(crossAxisAlignment:CrossAxisAlignment.start,children:[Text(s(g['store_name']),style:const TextStyle(fontWeight:FontWeight.bold,fontSize:18)),...rows(g['items']).map((p)=>ListTile(contentPadding:EdgeInsets.zero,title:Text(s(p['name'])),subtitle:Text('${money(p['price'])} × ${p['quantity']}${p['eligible']==false?' • Unavailable':''}'),trailing:Row(mainAxisSize:MainAxisSize.min,children:[IconButton(onPressed:busy?null:()=>run(()=>change(p,-1)),icon:const Icon(Icons.remove)),IconButton(onPressed:busy?null:()=>run(()=>change(p,1)),icon:const Icon(Icons.add))]))),Text('Delivery ${money(g['fee'])} • Total ${money(g['total'])}')]))),if(cart.isNotEmpty||pendingCheckout!=null)action(pendingCheckout!=null?'Retry previous checkout':'Review and place COD orders',checkout,icon:Icons.shopping_bag_outlined),if(pendingCheckout!=null)TextButton(onPressed:()=>run(()async{await loadOrders();toast('Check order history before abandoning an unconfirmed checkout.');setState(()=>tab=2);}),child:const Text('Check order history'))]);
  Future<void> advance(J o,String next) async {String otp='';bool paid=false;if(next=='DELIVERED'){otp=await prompt('Enter customer delivery OTP')??'';if(otp.length!=6)return;paid=o['payment_method']!='COD'||await confirm('Cash collection','Confirm you actually received ${money(o['total'])} in cash.');if(!paid)return;}
    await api.call('/api/orders/${enc(o['id'])}/status',method:'POST',data:{'status':next,'otp':otp,'cod_received':paid});await loadOrders();}
  Widget orderCard(J o){final state=s(o['status']);final next={'PLACED':'CONFIRMED','CONFIRMED':'PICKING','PICKING':'PACKED','PACKED':'READY','READY':'PICKED_UP','PICKED_UP':'OUT_FOR_DELIVERY','OUT_FOR_DELIVERY':'ARRIVING','ARRIVING':'DELIVERED'}[state];
    return panel(Column(crossAxisAlignment:CrossAxisAlignment.start,children:[Text(s(o['store_name']),style:const TextStyle(fontWeight:FontWeight.w800,fontSize:18)),Text('${o['id']} • $state'),Text('${money(o['total'])} · ${o['payment_method']}'),if(role!='vendor')Text(s(o['address'])),...rows(o['items']??[]).map((i)=>Text('${i['quantity']} × ${i['name']}')),if(role=='customer'&&state!='DELIVERED'&&state!='CANCELLED')Text('Delivery OTP: ${o['otp']} (share only when receiving order)'),if(o['tracking'] is Map)Text('Last reported rider GPS: ${o['tracking']['lat']}, ${o['tracking']['lon']} · ${o['tracking_source']}'),if(role=='customer'&&o['launch_estimate']!=null)Text('Original estimate: ${o['launch_estimate']['eta_minutes']} minutes'),
    if(role=='vendor'&&['PLACED','CONFIRMED','PICKING','PACKED'].contains(state)&&next!=null)action('Mark $next',()=>advance(o,next)),
    if(role=='delivery'&&['READY','PICKED_UP','OUT_FOR_DELIVERY','ARRIVING'].contains(state)&&next!=null)action('Mark $next',()=>advance(o,next)),
    if(role=='delivery'&&!['DELIVERED','CANCELLED'].contains(state))action('Send current GPS',()async{final p=await position();await api.call('/api/orders/${enc(o['id'])}/gps',method:'POST',data:{'lat':p.latitude,'lon':p.longitude});await loadOrders();}),
    if(role=='customer'&&['PLACED','CONFIRMED','PICKING','PACKED','READY'].contains(state))TextButton(onPressed:busy?null:()=>run(()async{if(await confirm('Cancel order','Cancel ${o['id']}?')){await api.call('/api/orders/${enc(o['id'])}/cancel',method:'POST');await refreshAll();}}),child:const Text('Request cancellation')),
    if(role=='customer'&&state=='DELIVERED')TextButton(onPressed:busy?null:()=>run(()async{final reason=await prompt('Return reason',multi:true);if(reason==null)return;await api.call('/api/platform/returns/${enc(o['id'])}',method:'POST',data:{'reason':reason});await loadOrders();}),child:const Text('Request return')),
    if(role=='admin'&&health['launch_mode']==true&&o['rider_id']==null&&!['DELIVERED','CANCELLED'].contains(state))action('Find available rider',()async{final r=obj(await api.call('/api/v15/dispatch/${enc(o['id'])}',method:'POST'));toast(r['assigned']==true?'Rider assigned':'No eligible rider');await loadOrders();}),
    ]));}
  Widget orderPage()=>ListView(padding:const EdgeInsets.all(14),children:[heading('Orders'),action('Refresh orders',loadOrders,icon:Icons.refresh),if(orders.isEmpty)empty('No orders yet.'),...orders.map(orderCard)]);
  Future<void> syncStock(J shop) async {final sid=enc(shop['id']);if(health['launch_mode']==true){final state=obj(await api.call('/api/launch/vendor/$sid/sync-state'));final csv=await prompt('Paste full authorized CSV snapshot (revision ${state['revision']})',multi:true);if(csv==null)return;if(!await confirm('Inventory confirmation','Confirm this snapshot contains only actual unreserved stock allocated exclusively to DealBasket. Existing reservations must be reconciled.'))return;
      await api.call('/api/launch/vendor/$sid/sync',method:'POST',data:{'expected_revision':state['revision'],'observed_at':DateTime.now().millisecondsSinceEpoch~/1000,'csv':csv,'confirmed_unreserved':true});}
    else{final csv=await prompt('Paste authorized catalog CSV',multi:true);if(csv==null)return;await api.call('/api/platform/vendor/stores/$sid/catalog',method:'POST',data:{'csv':csv,'snapshot':false});}await refreshAll();toast('Inventory synchronized');}
  Widget vendorPage()=>ListView(padding:const EdgeInsets.all(14),children:[heading('Merchant workspace'),...rows(dashboard['stores']??[]).map((st)=>panel(Column(crossAxisAlignment:CrossAxisAlignment.start,children:[Text(s(st['name']),style:const TextStyle(fontSize:19,fontWeight:FontWeight.bold)),Text(s(st['area'])),action('Synchronize inventory',()=>syncStock(st),icon:Icons.inventory),if(health['launch_mode']==true)action('Review merchant agreement',()async{final overview=obj(await api.call('/api/launch/merchant'));final terms=rows(overview['stores']).firstWhere((x)=>x['id']==st['id']);if(terms['agreement_ref']==null){toast('Admin has not recorded terms yet');return;}if(await confirm('Signed agreement','Reference: ${terms['agreement_ref']}\nCommission: ${(terms['commission_bps'] as num)/100}%\nConfirm you have reviewed and signed this agreement.')){await api.call('/api/launch/vendor/merchant-terms/${enc(st['id'])}/accept',method:'POST',data:{'proposal_version':terms['proposal_version'],'confirmed':true});toast('Agreement accepted');}})]))),heading('Inventory'),if(inventory.isEmpty)empty('No inventory yet'),...inventory.map((p)=>panel(ListTile(contentPadding:EdgeInsets.zero,title:Text(s(p['name'])),subtitle:Text('${p['pack']} • stock ${p['stock']}'),trailing:Text(money(p['price'])))))]);
  Future<void> availability(bool on) async {if(!on){setState(stopGps);}final p=await position();await api.call('/api/platform/rider/state',method:'PUT',data:{'available':on,'lat':p.latitude,'lon':p.longitude});await refreshAll();toast(on?'Available for orders':'Offline');}
  Widget riderPage()=>ListView(padding:const EdgeInsets.all(14),children:[heading('Delivery workspace'),action('Test settlements',() async {await Navigator.of(context).push(MaterialPageRoute<void>(builder:(_)=>SettlementScreen(isAdmin:false,request:(path,{method='GET',body})=>api.call(path,method:method,data:body))));},icon:Icons.account_balance_wallet),panel(Column(crossAxisAlignment:CrossAxisAlignment.start,children:[Text('Availability: ${obj(dashboard['state']??{})['available']==1?'Online':'Offline'}'),action('Go online / refresh GPS',()=>availability(true),icon:Icons.my_location),action('Go offline',()=>availability(false)),action(autoGps?'Stop location sharing':'Enable location sharing',toggleGps,icon:Icons.location_on),Text(Platform.isAndroid?'Android location service may continue while minimized; stop explicitly when finished.':'Keep this app visible for location updates.')])),heading('Assigned delivery offers'),...offers.map((o)=>panel(Column(crossAxisAlignment:CrossAxisAlignment.start,children:[Text('${o['store_name']} • ${o['response']}'),Text(s(o['id'])),if(o['response']=='PENDING')Wrap(children:[action('Accept',()async{await api.call('/api/v15/rider/offers/${enc(o['id'])}',method:'POST',data:{'accept':true});await refreshAll();}),TextButton(onPressed:busy?null:()=>run(()async{if(await confirm('Reject assignment','Release this order for another rider?')){await api.call('/api/v15/rider/offers/${enc(o['id'])}',method:'POST',data:{'accept':false});await refreshAll();}}),child:const Text('Reject'))])]))),if(offers.isEmpty)empty('No assigned offers'),if(health['launch_mode']!=true)...rows(dashboard['jobs']??[]).map((j)=>panel(Column(children:[Text(s(j['store_name'])),action('Claim job',()async{await api.call('/api/platform/rider/jobs/${enc(j['id'])}/claim',method:'POST');await refreshAll();})]))),heading('Recorded earnings'),Text(money(earnings.fold<num>(0,(a,e)=>a+(num.tryParse(s(e['amount_paise']))??0))))]);
  Future<void> configureLaunch() async {
    final data=obj(await api.call('/api/launch/admin'));final zone=obj(data['zone']??{});
    final choice=await prompt('Launch action: ZONE, STORE, TERMS or PAUSE',initial:'ZONE');if(choice==null)return;
    if(choice.toUpperCase()=='ZONE'||choice.toUpperCase()=='PAUSE'){
      final pause=choice.toUpperCase()=='PAUSE';
      final zname=pause?s(zone['name']):await prompt('Hyderabad pilot zone name',initial:s(zone['name']));
      final la=pause?s(zone['lat']):await prompt('Zone latitude',initial:s(zone['lat']));
      final lo=pause?s(zone['lon']):await prompt('Zone longitude',initial:s(zone['lon']));
      final ra=pause?s(zone['radius']):await prompt('Zone radius in km (up to 3)',initial:s(zone['radius']));
      if(zname==null||la==null||lo==null||ra==null)return;
      if(!await confirm(pause?'Pause orders':'Enable launch zone',pause?'Stop accepting new orders in this zone.':'Confirm actual retailer arrangements, delivery staffing and operational readiness.'))return;
      await api.call('/api/launch/admin/zone',method:'PUT',data:{'name':zname,'lat':double.parse(la),'lon':double.parse(lo),'radius':double.parse(ra),'enabled':!pause,'confirmed':!pause});
    }else if(['STORE','TERMS'].contains(choice.toUpperCase())){
      final list=rows(data['stores']);final sid=await prompt('Enter exact store ID',initial:list.length==1?s(list.first['id']):'');if(sid==null)return;
      if(!list.any((x)=>x['id']==sid))throw Exception('Select an authorized store ID from launch readiness.');
      if(choice.toUpperCase()=='STORE'){
        final prep=await prompt('Verified packing time in minutes (1–10)',initial:'5');if(prep==null)return;
        if(!await confirm('Enable shop','Confirm this retailer can actually pack within the specified time and operates inside the zone.'))return;
        await api.call('/api/launch/admin/stores/${enc(sid)}',method:'PUT',data:{'enabled':true,'prep_minutes':int.parse(prep),'confirmed':true});
      }else{
        final ref=await prompt('Signed external agreement reference');final bps=await prompt('Agreed commission in basis points',initial:'0');if(ref==null||bps==null)return;
        if(!await confirm('Record agreement','Confirm the externally signed merchant agreement and exact commission were verified.'))return;
        await api.call('/api/launch/admin/merchant-terms/${enc(sid)}',method:'PUT',data:{'agreement_ref':ref,'commission_bps':int.parse(bps),'signed_verified':true});
      }
    }else{throw Exception('Unknown action');}
    toast('Configuration saved by server');await refreshAll();
  }
  Widget adminPage()=>ListView(padding:const EdgeInsets.all(14),children:[heading('Operations overview'),Wrap(spacing:8,runSpacing:8,children:dashboard.entries.map((e)=>SizedBox(width:165,child:panel(Column(crossAxisAlignment:CrossAxisAlignment.start,children:[Text(e.key.replaceAll('_',' ')),Text(e.key.endsWith('paise')?money(e.value):s(e.value),style:const TextStyle(fontSize:21,fontWeight:FontWeight.bold))])))).toList()),heading('Partner applications'),...applications.map((a)=>panel(Column(crossAxisAlignment:CrossAxisAlignment.start,children:[Text('${a['name']} • ${a['kind']}'),Text('${a['email']} • ${a['status']}'),Text(s(a['payload'])),if(a['status']=='PENDING')Wrap(children:[action('Approve verified',()async{if(!await confirm('Manual verification','Confirm identity, business authorization and eligibility have actually been independently verified.'))return;await api.call('/api/platform/applications/${enc(a['id'])}/review',method:'POST',data:{'approve':true,'verified':true,'note':'Manually verified by operator'});await refreshAll();}),TextButton(onPressed:busy?null:()=>run(()async{final note=await prompt('Rejection reason');if(note==null)return;await api.call('/api/platform/applications/${enc(a['id'])}/review',method:'POST',data:{'approve':false,'verified':false,'note':note});await refreshAll();}),child:const Text('Reject'))])]))),if(applications.isEmpty)empty('No applications'),if(health['launch_mode']==true)action('Configure launch / agreements',configureLaunch),if(health['launch_mode']==true)action('Inspect live launch readiness',()async{final r=obj(await api.call('/api/launch/admin'));if(!mounted)return;await showDialog<void>(context:context,builder:(c)=>AlertDialog(title:const Text('Launch readiness'),content:SingleChildScrollView(child:Text(const JsonEncoder.withIndent('  ').convert(r))),actions:[TextButton(onPressed:()=>Navigator.pop(c),child:const Text('Close'))]));})]);
  Widget accountPage()=>ListView(padding:const EdgeInsets.all(14),children:[heading(s(user['name'])),Text(s(user['email'])),panel(Column(crossAxisAlignment:CrossAxisAlignment.start,children:[const Text('Service status',style:TextStyle(fontWeight:FontWeight.bold)),Text(health['status']=='healthy'?'Connected':'Connection unavailable'),Text(health['maps_configured']==true?'Maps configured':'Maps not configured; live route checkout may be unavailable.'),Text('Mode: ${health['mode']}')])),action('Refresh connection and data',refreshAll),if(role=='customer')action('Change delivery location',chooseLocation,icon:Icons.location_on),action('Support centre',supportDesk,icon:Icons.support_agent),action('Request account deletion',()async{if(await confirm('Request account deletion','Support will verify your request, resolve outstanding orders or obligations, and delete data except records required to be retained. Continue?')){final result=obj(await api.call('/api/v17/support',method:'POST',data:{'subject':'Account deletion request','body':'Please verify and process deletion of my account and associated personal data.'}));toast("Deletion request submitted: ${result['id']}");}},icon:Icons.delete_outline),action(pushToken==null?'Enable push notifications':'Disable push notifications',pushToken==null?enablePush:disablePush),if(role=='admin')action('Integration diagnostics',()async{await showJson('Integration status',await api.call('/api/v17/status'));}),if(role=='vendor'||role=='admin')action('Merchant settlement records',()async{await showJson('Settlement records',await api.call('/api/launch/merchant'));}),if(role=='admin')...[
      action('Operations queue',()async{await showJson('Operations',await api.call('/api/v17/admin/operations'));}),
      action('Record verified cash',()=>recordSettlement('cash')),action('Record external merchant payout',()=>recordSettlement('payout')),action('Record external rider payout',()=>recordSettlement('rider')),
      action('Create Razorpay TEST QR',testQr),action('Reconcile TEST QR',reconcileTest),action('Request TEST refund',refundTest)
    ],action('Activity inbox',()async{notes=rows(await api.call('/api/v15/notifications'));setState((){});}),...notes.map((n)=>panel(Text('${n['status']??n['message']??n}'))),const SizedBox(height:10),OutlinedButton(onPressed:busy?null:()=>run(signOut),child:const Text('Sign out'))]);
  @override Widget build(BuildContext context){if(user.isEmpty)return login();final customer=role=='customer';final pages=customer?[shop(),cartPage(),orderPage(),accountPage()]:[role=='vendor'?vendorPage():role=='delivery'?riderPage():adminPage(),orderPage(),accountPage()];return Scaffold(appBar:AppBar(backgroundColor:const Color(0xff0d2741),foregroundColor:ink,title:Text(names[role]!),actions:[IconButton(onPressed:busy?null:()=>run(refreshAll),icon:const Icon(Icons.refresh))]),body:Column(children:[if(busy)const LinearProgressIndicator(),Expanded(child:pages[tab])]),bottomNavigationBar:NavigationBar(selectedIndex:tab,onDestinationSelected:(i){setState(()=>tab=i);if((customer&&i==2)||(!customer&&i==1))run(loadOrders);},destinations:customer?[const NavigationDestination(icon:Icon(Icons.storefront),label:'Shop'),NavigationDestination(icon:Badge(label:Text('${cart.fold<int>(0,(n,g)=>n+rows(g['items']).length)}'),child:const Icon(Icons.shopping_basket_outlined)),label:'Cart'),const NavigationDestination(icon:Icon(Icons.receipt_long),label:'Orders'),const NavigationDestination(icon:Icon(Icons.person_outline),label:'Account')]:const [NavigationDestination(icon:Icon(Icons.dashboard_outlined),label:'Workspace'),NavigationDestination(icon:Icon(Icons.receipt_long),label:'Orders'),NavigationDestination(icon:Icon(Icons.person_outline),label:'Account')]));}
}
