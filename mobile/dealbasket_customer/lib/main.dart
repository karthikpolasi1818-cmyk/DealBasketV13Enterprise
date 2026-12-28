// DEALBASKET_V17_MOBILE
import 'dart:async';
import 'dart:convert';
import 'session_vault.dart';
import 'shopping_preferences.dart';
import 'package:firebase_core/firebase_core.dart';
import 'package:firebase_auth/firebase_auth.dart';
import 'package:firebase_messaging/firebase_messaging.dart';
import 'dart:io';
import 'dart:math';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter/foundation.dart' show kReleaseMode;
import 'package:geolocator/geolocator.dart';

const role = String.fromEnvironment('DB_ROLE', defaultValue: 'customer');
const base = String.fromEnvironment('DB_API', defaultValue: 'https://dealbasket-v26-api.onrender.com');
const names = {'customer':'DealBasket','vendor':'DealBasket Merchant','delivery':'DealBasket Delivery Partner','admin':'DealBasket Admin'};
const ink = Color(0xff125a34), mint = Color(0xffe0f3e9);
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
  theme:ThemeData(useMaterial3:true,colorScheme:ColorScheme.fromSeed(seedColor:ink),scaffoldBackgroundColor:const Color(0xfffafbf8),
    inputDecorationTheme:InputDecorationTheme(filled:true,fillColor:Colors.white,border:OutlineInputBorder(borderRadius:BorderRadius.circular(16),borderSide:BorderSide.none)),
    cardTheme:CardThemeData(color:Colors.white,elevation:0,shape:RoundedRectangleBorder(borderRadius:BorderRadius.circular(20)))),
  home:const DealApp()));
class DealApp extends StatefulWidget {const DealApp({super.key}); @override State<DealApp> createState()=>_DealAppState();}
class _DealAppState extends State<DealApp> with WidgetsBindingObserver {
  final api=Api(); final email=TextEditingController(), password=TextEditingController(), name=TextEditingController(), search=TextEditingController();
  J user={}, health={}, dashboard={}; List<J> products=[],stores=[],categories=[],cart=[],orders=[],inventory=[],applications=[],offers=[],earnings=[],notes=[];
  bool busy=false,register=false,onlyOffers=false,located=false; int tab=0,cat=0,offset=0; String selectedStore='',address='',message='';
  double lat=0,lon=0,radius=15; String? idem; J? pendingCheckout; 
  Timer? activityTimer;
  bool autoGps=false, ticking=false;
  String? pushToken;
  StreamSubscription<String>? pushRefresh;
  StreamSubscription<RemoteMessage>? foregroundPush;
  bool remember=false;
  ShoppingPreferences preferences=ShoppingPreferences();
  ShoppingPreferencesVault? preferencesVault;
  J releaseStatus={};
  bool savedOnly=false;
  bool get checkoutAvailable => health['status']=='healthy' &&
      releaseStatus['ordering_paused']==false &&
      (health['launch_mode']!=true || health['maps_configured']==true);
  List<J> get visibleProducts => savedOnly
      ? products.where((p)=>preferences.favourites.contains(s(p['id']))).toList()
      : products;
  Future<void> openPreferences() async {
    preferences=ShoppingPreferences();preferencesVault=null;
    if(role!='customer'||!api.vault.enabled||s(user['id']).isEmpty)return;
    final vault=ShoppingPreferencesVault(base,s(user['id']));
    try {
      if(api.rememberSession){preferencesVault=vault;preferences=await vault.read();}
      else{await vault.clear();}
    }catch(_){toast('Saved items unavailable on this device.');}
    if(mounted)setState((){});
  }
  Future<void> persistPreferences() async {
    try{await preferencesVault?.write(preferences);}
    catch(_){toast('Saved for this session only; device storage unavailable.');}
  }
  Future<void> toggleSaved(J product) async {
    preferences.toggleFavourite(s(product['id']));
    if(mounted)setState((){});
    await persistPreferences();
  }
  Future<void> saveAddress() async {
    if(!located)throw Exception('Choose a delivery location first.');
    final label=(await prompt('Address label',initial:'Home'))?.trim();
    if(label==null||label.isEmpty)return;
    preferences.addAddress(DeliveryAddress(label,address,lat,lon));
    if(mounted)setState((){});
    await persistPreferences();
    toast(preferencesVault==null?'Address saved for this session':'Address saved on this private device');
  }
  Future<void> selectSavedAddress(DeliveryAddress entry) async {
    if(pendingCheckout!=null)throw Exception('Resolve the pending checkout before changing location.');
    setState((){address=entry.address;lat=entry.lat;lon=entry.lon;located=true;selectedStore='';cat=0;products=[];stores=[];});
    await loadShop();
    final updatedCart=rows(await api.call('/api/cart'));
    if(mounted)setState(()=>cart=updatedCart);
  }
  Future<void> removeSavedAddress(DeliveryAddress entry) async {
    preferences.addresses.remove(entry);
    if(mounted)setState((){});
    await persistPreferences();
  }
  Future<void> openSavedItems() async {
    setState((){savedOnly=true;tab=0;cat=0;selectedStore='';onlyOffers=false;search.clear();});
    if(located)await loadShop();
  }

  Future<void> cloudShopping() async {
    try{await api.call('/api/v31/release');}on ApiError catch(e){if(e.status==404)throw Exception('Cloud saved shopping requires the V31 backend deployment.');rethrow;}
    final snapshot=obj(await api.call('/api/v31/customer/shopping'));
    if(!mounted)return;
    final mode=await showDialog<String>(context:context,builder:(ctx)=>AlertDialog(
      title:const Text('Cloud saved shopping'),
      content:Text('Cloud revision ${snapshot['revision']}. This separate backup contains addresses and listing IDs, not prices or stock. Choose an action.'),
      actions:[TextButton(onPressed:()=>Navigator.pop(ctx),child:const Text('Cancel')),
        TextButton(onPressed:()=>Navigator.pop(ctx,'restore'),child:const Text('Restore')),
        TextButton(onPressed:()=>Navigator.pop(ctx,'clear'),child:const Text('Clear cloud')),
        FilledButton(onPressed:()=>Navigator.pop(ctx,'backup'),child:const Text('Back up'))]));
    if(mode==null||!mounted)return;
    if(mode=='restore'){
      if(!await confirm('Restore cloud saved data?','Replace only the saved addresses and favourites on this device. Cart, orders and current delivery location remain unchanged.'))return;
      final restored=ShoppingPreferences.decode(jsonEncode(snapshot));
      if(!mounted)return;
      setState(()=>preferences=restored);await persistPreferences();toast('Cloud saved data restored. Refresh shop for current prices and availability.');return;
    }
    if(!await confirm(mode=='clear'?'Clear cloud snapshot?':'Replace cloud snapshot?',mode=='clear'?'Remove saved addresses and favourites from this account cloud backup. Local saved data and orders stay unchanged.':'Upload your saved addresses and favourite listing IDs to your account. This replaces its previous cloud snapshot.'))return;
    final payload=mode=='clear'?{'addresses':[], 'favourites':[]}:obj(jsonDecode(preferences.encode()));
    await api.call('/api/v31/customer/shopping',method:'PUT',data:{...payload,'revision':snapshot['revision']});
    toast(mode=='clear'?'Cloud saved data cleared':'Cloud saved data backed up');
  }
  Future<void> clearShoppingPreferences() async {
    if(!await confirm('Clear saved items?','Remove addresses and favourites saved on this device. Orders and the cart are not affected.'))return;
    await preferencesVault?.clear();
    setState(()=>preferences=ShoppingPreferences());
  }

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
      await openPreferences();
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
    if(autoGps){activityTimer?.cancel();setState(()=>autoGps=false);return;}
    if(!await confirm('Foreground GPS','Share current location every 25 seconds while this app is visible. Stop whenever you wish. Background tracking is not enabled.'))return;
    await position();
    if(!mounted)return;
    setState(()=>autoGps=true);startActivity();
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
  @override void dispose(){activityTimer?.cancel();pushRefresh?.cancel();foregroundPush?.cancel();WidgetsBinding.instance.removeObserver(this);phoneTimer?.cancel();phoneGeneration++;for(final c in [email,password,name,search,phoneController,codeController]){c.dispose();}api.client.close(force:true);super.dispose();}
  void toast(String v){if(mounted) ScaffoldMessenger.of(context).showSnackBar(SnackBar(content:Text(v)));}
  Future<void> ping() async {
    try{health=obj(await api.call('/api/health'));message='';}
    catch(_){health={};message='Unable to connect to DealBasket. Check your internet connection and try again.';}
    try{releaseStatus=obj(await api.call('/api/v26/release'));}catch(_){releaseStatus={};}
    if(mounted)setState((){});
  }
  Future<void> run(Future<void> Function() f) async {if(busy)return;setState(()=>busy=true);try{await f();}catch(e){toast(e.toString().replaceFirst('Exception: ',''));}finally{if(mounted)setState(()=>busy=false);}}
  String get loc=>'lat=$lat&lon=$lon&radius=$radius';
  Future<void> signIn() async {final data=obj(await api.call('/api/auth/${register?'register':'login'}',method:'POST',data:{'email':email.text.trim(),'password':password.text,if(register)'name':name.text.trim()}));
    final u=obj(data['user']);if(u['role']!=role){api.token='';throw Exception('This application requires a ${names[role]} account.');}
    api.sessionGeneration++;api.token=s(data['access_token']);api.refresh=s(data['refresh_token']);await rememberCurrentSession();TextInput.finishAutofillContext(shouldSave:true);password.clear();setState(()=>user=u);await openPreferences();await refreshAll();}
  Future<void> signInWithEmailCode() async {
    final address=email.text.trim();
    if(address.isEmpty||!address.contains('@'))throw Exception('Enter your registered customer email.');
    final reply=obj(await api.call('/api/platform/otp/request',method:'POST',data:{'email':address}));
    if(!mounted)return;
    final code=await prompt('Enter the six-digit code sent to your email');
    if(code==null)return;
    if(!RegExp(r'^[0-9]{6}$').hasMatch(code.trim()))throw Exception('Enter a six-digit code.');
    final data=obj(await api.call('/api/platform/otp/verify',method:'POST',data:{'challenge':reply['challenge'],'code':code.trim()}));
    final u=obj(data['user']);
    if(u['role']!='customer'||s(data['access_token']).isEmpty||s(data['refresh_token']).isEmpty)throw Exception('Customer authentication failed.');
    if(!mounted)return;
    api.sessionGeneration++;api.token=s(data['access_token']);api.refresh=s(data['refresh_token']);await rememberCurrentSession();TextInput.finishAutofillContext(shouldSave:true);password.clear();
    setState(()=>user=u);await openPreferences();await refreshAll();
  }
  Future<void> signOut() async {try{await preferencesVault?.clear();}catch(_){toast('Could not remove saved shopping data.');}preferencesVault=null;preferences=ShoppingPreferences();savedOnly=false;api.sessionGeneration++;api.rememberSession=false;remember=false;try{await api.vault.clear();}catch(_){toast('Saved session removal failed; server logout will still be attempted.');}autoGps=false;activityTimer?.cancel();try{await disablePush();}catch(_){try{if(Firebase.apps.isNotEmpty)await FirebaseMessaging.instance.deleteToken();}catch(_){}toast('Could not confirm push removal; generic notifications may persist until expiry.');pushToken=null;}try{await api.call('/api/auth/logout',method:'POST',data:{'refresh_token':api.refresh});}catch(_){} api.token='';api.refresh='';setState((){user={};tab=0;cart=[];orders=[];products=[];stores=[];inventory=[];dashboard={};applications=[];offers=[];earnings=[];notes=[];pendingCheckout=null;idem=null;located=false;address='';search.clear();});}
  Future<Position> position() async {if(!await Geolocator.isLocationServiceEnabled())throw Exception('Enable device location.');var permission=await Geolocator.checkPermission();if(permission==LocationPermission.denied)permission=await Geolocator.requestPermission();if(permission==LocationPermission.denied||permission==LocationPermission.deniedForever)throw Exception('Grant location permission in Android settings.');return Geolocator.getCurrentPosition(locationSettings:const LocationSettings(accuracy:LocationAccuracy.high,timeLimit:Duration(seconds:20)));}
  Future<void> chooseLocation() async {if(pendingCheckout!=null){toast('Resolve the pending checkout before changing location.');return;}final a=TextEditingController(text:address), x=TextEditingController(text:located?'$lat':''), y=TextEditingController(text:located?'$lon':'');
    final result=await showDialog<bool>(context:context,builder:(ctx)=>StatefulBuilder(builder:(ctx,ss)=>AlertDialog(title:const Text('Delivery location'),content:SingleChildScrollView(child:Column(mainAxisSize:MainAxisSize.min,children:[TextField(controller:a,decoration:const InputDecoration(labelText:'Full delivery address')),const SizedBox(height:8),TextField(controller:x,keyboardType:const TextInputType.numberWithOptions(decimal:true,signed:true),decoration:const InputDecoration(labelText:'Latitude')),TextField(controller:y,keyboardType:const TextInputType.numberWithOptions(decimal:true,signed:true),decoration:const InputDecoration(labelText:'Longitude')),TextButton.icon(onPressed:()async{try{final p=await position();x.text='${p.latitude}';y.text='${p.longitude}';}catch(e){toast('$e');}},icon:const Icon(Icons.my_location),label:const Text('Use GPS')),TextButton(onPressed:health['maps_configured']!=true?null:()async{try{final r=obj(await api.call('/api/location/resolve',method:'POST',data:{'address':a.text}));final results=rows(r['results']);if(results.isEmpty)throw Exception('Address not found');x.text=s(results.first['lat']);y.text=s(results.first['lon']);if(x.text.isEmpty||y.text.isEmpty)throw Exception('Coordinates not returned');}catch(e){toast('$e');}},child:Text(health['maps_configured']==true?'Find address using Maps':'Address lookup unavailable — use GPS'))])),actions:[TextButton(onPressed:()=>Navigator.pop(ctx,false),child:const Text('Cancel')),FilledButton(onPressed:()=>Navigator.pop(ctx,true),child:const Text('Confirm'))])));
    if(result==true){final xx=double.tryParse(x.text),yy=double.tryParse(y.text);if(xx==null||yy==null||!xx.isFinite||!yy.isFinite||xx.abs()>90||yy.abs()>180||a.text.trim().length<4){toast('Enter a valid address and coordinates');}else{setState((){address=a.text.trim();lat=xx;lon=yy;located=true;selectedStore='';cat=0;});if(busy){await loadShop();}else{await run(loadShop);}}}a.dispose();x.dispose();y.dispose();}
  Future<void> loadShop({bool more=false}) async {
    if(!located)return;
    if(!more){
      setState((){offset=0;products=[];});
      stores=rows(await api.call('/api/stores?$loc'));
      categories=rows(await api.call('/api/categories'));
      if(selectedStore.isNotEmpty&&!stores.any((st)=>s(st['id'])==selectedStore)){selectedStore='';}
    }
    final data=rows(await api.call('/api/products?$loc&q=${enc(search.text)}&store_id=${enc(selectedStore)}&category=$cat&price_filter=${onlyOffers?'offers':'all'}&limit=60&offset=$offset'));
    if(mounted)setState((){products=more?[...products,...data]:data;offset+=data.length;});
  }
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
    await ping();if(!checkoutAvailable)throw Exception('Ordering is temporarily unavailable. Please check again later.');
    if(!located||cart.isEmpty)throw Exception('Choose location and add products');
    if(cart.length>3&&health['launch_mode']==true)throw Exception('Live checkout allows up to three stores. Remove other items or order separately.');
    final dest=cart.map((g)=>{'store_id':g['store_id'],'label':'Home','address':address,'lat':lat,'lon':lon,'radius':radius,'slot':'ASAP','substitution':false}).toList();
    J quote={};if(health['launch_mode']==true)quote=obj(await api.call('/api/launch/quote',method:'POST',data:{'stores':dest}));
    if(!mounted)return;
    final total=quote['total']??cart.fold<num>(0,(a,g)=>a+(g['total'] as num));
    if(health['launch_mode']==true){
      final status=obj(await api.call('/api/v22/release'));
      if(status['test_qr_configured']==true){
        if(!mounted)return;
        final choice=await showDialog<String>(context:context,builder:(ctx)=>AlertDialog(title:const Text('Payment method'),content:Text('${money(total)} • Test QR never places an order or moves real money.'),actions:[TextButton(onPressed:()=>Navigator.pop(ctx),child:const Text('Cancel')),OutlinedButton(onPressed:()=>Navigator.pop(ctx,'QR'),child:const Text('Test UPI QR')),FilledButton(onPressed:()=>Navigator.pop(ctx,'COD'),child:const Text('Cash on delivery'))]));
        if(choice==null)return;
        if(choice=='QR'){
          final qr=obj(await api.call('/api/v22/checkout/test-qr',method:'POST',data:{'quote_id':quote['quote_id']}));
          if(!mounted)return;
          final check=await showDialog<bool>(context:context,builder:(ctx)=>AlertDialog(title:const Text('Sandbox UPI QR — no fulfillment'),content:Column(mainAxisSize:MainAxisSize.min,children:[Text(money(qr['amount'] as num)),Image.network(s(qr['image_url']),width:200,height:200,errorBuilder:(_,__,___)=>const Text('QR image unavailable')),const Text('Do not scan with a real payment app. Only provider-supported test flows.')]),actions:[TextButton(onPressed:()=>Navigator.pop(ctx,false),child:const Text('Close')),FilledButton(onPressed:()=>Navigator.pop(ctx,true),child:const Text('Verify test capture'))]));
          if(check==true){final result=obj(await api.call('/api/v22/checkout/test-qr/${enc(qr['id'])}/verify',method:'POST'));toast(result['captured']==true?'Test capture verified; no order created.':'No test capture verified.');}
          return;
        }
      }
    }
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
  // V18 phone-first login. Firebase performs verification; backend exchanges signed ID token.
  final phoneController=TextEditingController(), codeController=TextEditingController();
  bool emailMode=const String.fromEnvironment('DB_TEST_PHONE').isEmpty, phoneConsent=false, phonePending=false;
  String verificationId='', requestedPhone=''; int? resendToken; int remaining=0, phoneGeneration=0;
  Timer? phoneTimer;
  Future<FirebaseAuth> phoneAuth() async {
    if(Firebase.apps.isEmpty){
      const appId=String.fromEnvironment('DB_FIREBASE_APP_ID');
      const apiKey=String.fromEnvironment('DB_FIREBASE_API_KEY');
      const project=String.fromEnvironment('DB_FIREBASE_PROJECT');
      const sender=String.fromEnvironment('DB_FIREBASE_SENDER');
      if([appId,apiKey,project,sender].any((v)=>v.isEmpty))throw Exception('Firebase phone sign-in is not configured.');
      await Firebase.initializeApp(options:const FirebaseOptions(apiKey:apiKey,appId:appId,messagingSenderId:sender,projectId:project));
    }
    return FirebaseAuth.instance;
  }
  void startResend(){phoneTimer?.cancel();setState(()=>remaining=30);phoneTimer=Timer.periodic(const Duration(seconds:1),(t){if(!mounted){t.cancel();return;}setState(()=>remaining=max(0,remaining-1));if(remaining==0)t.cancel();});}
  Future<void> sendPhoneCode() async {
    if(phonePending||remaining>0)return;
    final number=phoneController.text.trim();
    if(!RegExp(r'^[6-9][0-9]{9}$').hasMatch(number))throw Exception('Enter a valid 10-digit Indian mobile number.');
    if(!phoneConsent)throw Exception('Please confirm phone verification consent.');
    final status=obj(await api.call('/api/v18/phone/status'));
    if(status['enabled']!=true)throw Exception('Phone sign-in is unavailable. Use email sign-in.');
    final auth=await phoneAuth();
    if(!mounted)return;
    final full='+91$number';
    if(full!=const String.fromEnvironment('DB_TEST_PHONE'))throw Exception('Use the configured fictional Firebase test number.');
    final attempt=++phoneGeneration;
    setState((){phonePending=true;requestedPhone=full;});
    try{
      await auth.verifyPhoneNumber(phoneNumber:full,timeout:const Duration(seconds:60),forceResendingToken:resendToken,
        verificationCompleted:(credential)async{if(mounted&&attempt==phoneGeneration&&!emailMode){setState(()=>phonePending=false);try{await finishPhone(credential);}catch(e){if(mounted)toast('$e');}}},
        verificationFailed:(e){if(mounted&&attempt==phoneGeneration){setState(()=>phonePending=false);toast(e.message??'Phone verification failed.');}},
        codeSent:(id,token){if(mounted&&attempt==phoneGeneration){setState((){verificationId=id;resendToken=token;phonePending=false;});startResend();}},
        codeAutoRetrievalTimeout:(id){if(mounted&&attempt==phoneGeneration){setState((){verificationId=id;phonePending=false;});}});
    }catch(_){if(mounted&&attempt==phoneGeneration)setState(()=>phonePending=false);rethrow;}
  }
  Future<void> finishPhone(PhoneAuthCredential credential) async {
    final auth=await phoneAuth();
    final signed=await auth.signInWithCredential(credential);
    try{
      final token=await signed.user?.getIdToken(true);
      if(token==null)throw Exception('Phone verification returned no identity.');
      final data=obj(await api.call('/api/auth/firebase-phone',method:'POST',data:{'id_token':token}));
      final u=obj(data['user']);if(u['role']!='customer')throw Exception('Customer account required.');
      if(!mounted)return;
      phoneGeneration++;phoneTimer?.cancel();api.sessionGeneration++;api.token=s(data['access_token']);api.refresh=s(data['refresh_token']);await rememberCurrentSession();
      codeController.clear();setState((){user=u;verificationId='';resendToken=null;remaining=0;phonePending=false;});await openPreferences();await refreshAll();
    }finally{await auth.signOut();}
  }
  void resetPhone(){phoneGeneration++;phoneTimer?.cancel();codeController.clear();setState((){verificationId='';resendToken=null;remaining=0;phonePending=false;});}
  Widget phoneLogin()=>Scaffold(body:SafeArea(child:SingleChildScrollView(padding:const EdgeInsets.all(24),child:Column(crossAxisAlignment:CrossAxisAlignment.stretch,children:[
    if(verificationId.isEmpty)...[
      Container(height:180,decoration:BoxDecoration(color:ink,borderRadius:BorderRadius.circular(28)),padding:const EdgeInsets.all(24),child:const Column(mainAxisAlignment:MainAxisAlignment.center,children:[Icon(Icons.shopping_bag_outlined,size:54,color:Colors.white),SizedBox(height:12),Text('DealBasket',style:TextStyle(color:Colors.white,fontSize:30,fontWeight:FontWeight.w900)),Text('Your neighbourhood, delivered.',style:TextStyle(color:Colors.white70))])),
      const SizedBox(height:28),heading('Shop your neighbourhood'),const Text('Sign in or create a customer account with your mobile number.'),const SizedBox(height:20),
      TextField(controller:phoneController,keyboardType:TextInputType.phone,maxLength:10,enabled:!phonePending&&!busy,decoration:const InputDecoration(labelText:'Mobile number',prefixText:'+91  ')),
      if(api.vault.enabled)CheckboxListTile(value:remember,onChanged:busy?null:(v)=>setState(()=>remember=v??false),title:const Text('Keep me signed in on this private device'),controlAffinity:ListTileControlAffinity.leading),CheckboxListTile(contentPadding:EdgeInsets.zero,value:phoneConsent,onChanged:phonePending||busy?null:(v)=>setState(()=>phoneConsent=v??false),title:const Text('I agree to send my phone number to Firebase for authentication and abuse prevention.')),
      FilledButton(onPressed:busy||phonePending||!phoneConsent?null:()=>run(sendPhoneCode),child:const Text('Continue with mobile number')),
    ]else ...[
      Align(alignment:Alignment.centerLeft,child:TextButton.icon(onPressed:busy?null:resetPhone,icon:const Icon(Icons.arrow_back),label:const Text('Change number'))),heading('Verification code'),Text('Enter the 6-digit code for $requestedPhone.'),const SizedBox(height:24),
      TextField(controller:codeController,keyboardType:TextInputType.number,autofillHints:const [AutofillHints.oneTimeCode],maxLength:6,decoration:const InputDecoration(labelText:'6-digit OTP'),style:const TextStyle(fontSize:26,letterSpacing:8)),
      FilledButton(onPressed:busy||phonePending?null:()=>run(()async{final code=codeController.text.trim();if(!RegExp(r'^[0-9]{6}$').hasMatch(code))throw Exception('Enter six digits.');await finishPhone(PhoneAuthProvider.credential(verificationId:verificationId,smsCode:code));}),child:const Text('Verify and sign in')),
      TextButton(onPressed:busy||phonePending||remaining>0?null:()=>run(sendPhoneCode),child:Text(remaining>0?'Resend in ${remaining}s':'Resend code')),
    ],
    if(busy||phonePending)const LinearProgressIndicator(),const SizedBox(height:12),const Text('Private pilot: use your configured Firebase test number. No live SMS or payments enabled.',textAlign:TextAlign.center),
    TextButton(onPressed:busy||phonePending?null:(){resetPhone();setState(()=>emailMode=true);},child:const Text('Use email and password instead')),
  ]))));

  Widget login()=>Scaffold(body:SafeArea(child:Center(child:SingleChildScrollView(padding:const EdgeInsets.all(24),child:Column(crossAxisAlignment:CrossAxisAlignment.stretch,children:[const Icon(Icons.local_mall_rounded,color:ink,size:70),const SizedBox(height:18),Text(register?'Create your account':'Welcome to DealBasket',textAlign:TextAlign.center,style:const TextStyle(fontSize:28,fontWeight:FontWeight.w900,color:ink)),const SizedBox(height:8),Text(health['status']=='healthy'?'Connected to existing DealBasket API':message.isEmpty?'Checking connection…':message,textAlign:TextAlign.center),const SizedBox(height:30),if(register)TextField(controller:name,decoration:const InputDecoration(labelText:'Full name')),const SizedBox(height:8),AutofillGroup(onDisposeAction:AutofillContextAction.cancel,child:Column(children:[TextField(controller:email,autofillHints:const [AutofillHints.username],keyboardType:TextInputType.emailAddress,decoration:const InputDecoration(labelText:'Email')),const SizedBox(height:8),TextField(controller:password,autofillHints:const [AutofillHints.password],obscureText:true,decoration:const InputDecoration(labelText:'Password'))])),const SizedBox(height:16),if(api.vault.enabled)CheckboxListTile(value:remember,onChanged:busy?null:(v)=>setState(()=>remember=v??false),title:const Text('Keep me signed in on this private device'),controlAffinity:ListTileControlAffinity.leading),FilledButton(onPressed:busy?null:()=>run(signIn),child:Text(register?'Create account':'Sign in')),if(role=='customer'&&!register)TextButton(onPressed:busy?null:()=>run(signInWithEmailCode),child:const Text('Sign in with email code')),if(role=='customer')TextButton(onPressed:()=>setState(()=>register=!register),child:Text(register?'Already registered? Sign in':'Create customer account')),if(role=='vendor'||role=='delivery')TextButton(onPressed:busy?null:()=>run(apply),child:const Text('Apply as partner')),if(const String.fromEnvironment('DB_TEST_PHONE')!='')TextButton(onPressed:()=>setState(()=>emailMode=false),child:const Text('Use mobile number instead')),TextButton(onPressed:ping,child:const Text('Check connection')),if(busy)const LinearProgressIndicator()])))));
  Future<void> apply() async {final p=await position();String store='',addr='',place='';if(role=='vendor'){store=await prompt('Registered shop name')??'';addr=await prompt('Shop address')??'';place=await prompt('Verified Google Place ID')??'';if(!await confirm('Authorization','Confirm you are authorized by this retailer to apply.'))return;}
    if(name.text.isEmpty){name.text=await prompt('Full legal name')??'';}
    final r=await api.call('/api/platform/apply',method:'POST',data:{'kind':role,'name':name.text,'email':email.text.trim(),'password':password.text,'lat':p.latitude,'lon':p.longitude,'store_name':store,'address':addr,'place_id':place,'authorized':role=='vendor','shop_group':'general','radius':5,'fee':0,'minimum':0});toast('Application submitted: ${s(obj(r)['id'])}. Await admin verification.');}
  Widget image(J p){final raw=s(p['image_url']);final u=Uri.tryParse(raw);if(u==null||(u.scheme!='https'&&!raw.startsWith('/')))return const Center(child:Icon(Icons.inventory_2_outlined,size:48,color:Color(0xff7aa99b)));return Image.network(raw.startsWith('/')?base+raw:raw,fit:BoxFit.contain,errorBuilder:(_,__,___)=>const Icon(Icons.inventory_2_outlined,size:42,color:Colors.grey));}
  Widget product(J p){
    final count=qty(s(p['id']));
    return Card(margin:EdgeInsets.zero,shape:RoundedRectangleBorder(side:const BorderSide(color:Color(0xffe5eae2)),borderRadius:BorderRadius.circular(13)),
      child:Padding(padding:const EdgeInsets.all(10),child:Column(crossAxisAlignment:CrossAxisAlignment.start,children:[
        Expanded(child:ClipRRect(borderRadius:BorderRadius.circular(9),child:Stack(children:[
          Positioned.fill(child:ColoredBox(color:const Color(0xfff4f7f1),child:image(p))),
          Positioned(top:0,right:0,child:IconButton(tooltip:preferences.favourites.contains(s(p['id']))?'Remove from favourites':'Save to favourites',onPressed:busy?null:()=>run(()=>toggleSaved(p)),icon:Icon(preferences.favourites.contains(s(p['id']))?Icons.favorite:Icons.favorite_border,color:ink))),
          if(p['on_offer']==true)Positioned(top:0,left:0,child:Container(padding:const EdgeInsets.symmetric(horizontal:7,vertical:5),decoration:const BoxDecoration(color:Color(0xff075dcc),borderRadius:BorderRadius.only(bottomRight:Radius.circular(6))),child:Text('${p['discount_pct']}% OFF',style:const TextStyle(color:Colors.white,fontSize:10,fontWeight:FontWeight.bold))))
        ]))),
        const SizedBox(height:7),
        if(p['stock']!=null)Text('${p['stock']} left',style:const TextStyle(color:ink,fontSize:11,fontWeight:FontWeight.w600)),
        Text(s(p['name']),maxLines:2,overflow:TextOverflow.ellipsis,style:const TextStyle(fontWeight:FontWeight.w800,fontSize:14)),
        Text(s(p['pack']),maxLines:1,overflow:TextOverflow.ellipsis,style:const TextStyle(fontSize:12)),
        Text(s(p['store_name']),maxLines:1,overflow:TextOverflow.ellipsis,style:const TextStyle(fontSize:11,color:Colors.black54)),
        Row(children:[Expanded(child:Column(crossAxisAlignment:CrossAxisAlignment.start,children:[Text(money(p['price']),style:const TextStyle(fontWeight:FontWeight.w900,fontSize:16)),if(p['on_offer']==true)Text(money(p['mrp']),style:const TextStyle(decoration:TextDecoration.lineThrough,fontSize:11))])),if(count==0)OutlinedButton(style:OutlinedButton.styleFrom(padding:const EdgeInsets.symmetric(horizontal:9),minimumSize:const Size(0,38),foregroundColor:ink),onPressed:busy?null:()=>run(()=>change(p,1)),child:const Text('ADD',style:TextStyle(fontWeight:FontWeight.bold)))]),
        if(count>0)Row(mainAxisAlignment:MainAxisAlignment.spaceBetween,children:[IconButton(onPressed:busy?null:()=>run(()=>change(p,-1)),icon:const Icon(Icons.remove_circle_outline)),Text('$count'),IconButton(onPressed:busy?null:()=>run(()=>change(p,1)),icon:const Icon(Icons.add_circle_outline))])
      ])));
  }
  IconData categoryIcon(String label){
    final t=label.toLowerCase();
    if(t.contains('fruit')||t.contains('vegetable'))return Icons.eco_outlined;
    if(t.contains('dairy')||t.contains('milk')||t.contains('egg'))return Icons.breakfast_dining_outlined;
    if(t.contains('rice')||t.contains('grain')||t.contains('atta'))return Icons.rice_bowl_outlined;
    if(t.contains('drink')||t.contains('beverage'))return Icons.local_drink_outlined;
    if(t.contains('snack')||t.contains('chips'))return Icons.fastfood_outlined;
    if(t.contains('clean')||t.contains('home'))return Icons.cleaning_services_outlined;
    if(t.contains('electronic'))return Icons.electrical_services_outlined;
    return Icons.shopping_basket_outlined;
  }
  Widget categoryTile(int id,String label){
    final matches=products.where((p)=>s(p['category_id'])==s(id)&&s(p['image_url']).isNotEmpty);
    return InkWell(borderRadius:BorderRadius.circular(12),onTap:busy?null:(){cat=id;run(loadShop);},child:Container(width:100,padding:const EdgeInsets.all(8),decoration:BoxDecoration(color:cat==id?mint:Colors.white,borderRadius:BorderRadius.circular(12),border:Border.all(color:cat==id?ink:const Color(0xffe3e9e2))),child:Column(children:[
      SizedBox(height:46,width:62,child:id!=0&&matches.isNotEmpty?image(matches.first):Icon(id==0?Icons.grid_view_rounded:categoryIcon(label),color:ink,size:32)),
      const SizedBox(height:5),Text(label,textAlign:TextAlign.center,maxLines:2,overflow:TextOverflow.ellipsis,style:const TextStyle(fontSize:11,fontWeight:FontWeight.w700))
    ])));
  }
  Widget shop()=>ListView(padding:const EdgeInsets.all(14),children:[
    Row(children:[const Icon(Icons.location_on_outlined,color:ink),const SizedBox(width:8),Expanded(child:Column(crossAxisAlignment:CrossAxisAlignment.start,children:[const Text('Delivery location',style:TextStyle(fontWeight:FontWeight.w800)),Text(located?address:'Choose your delivery address',maxLines:1,overflow:TextOverflow.ellipsis)])),TextButton(onPressed:busy?null:chooseLocation,child:const Text('Change'))]),
    const SizedBox(height:10),
    TextField(controller:search,onSubmitted:(_)=>run(loadShop),decoration:InputDecoration(hintText:'Search milk, rice, vegetables…',prefixIcon:const Icon(Icons.search),suffixIcon:IconButton(onPressed:()=>run(loadShop),icon:const Icon(Icons.arrow_forward)))),
    const SizedBox(height:14),
    Container(width:double.infinity,padding:const EdgeInsets.all(20),decoration:BoxDecoration(gradient:const LinearGradient(colors:[Color(0xff104e2e),Color(0xff367d38)]),borderRadius:BorderRadius.circular(16)),child:const Column(crossAxisAlignment:CrossAxisAlignment.start,children:[Text('Fresh groceries & everyday essentials',style:TextStyle(fontSize:24,fontWeight:FontWeight.w900,color:Colors.white)),SizedBox(height:8),Text('Shop nearby partner stores. Delivery estimate at checkout.',style:TextStyle(color:Colors.white70))])),
    if(!checkoutAvailable)panel(const Text('Ordering temporarily unavailable. You can still explore products and saved items.')),
    if(!located)empty('Set your location to browse orderable stock.')else ...[
      const SizedBox(height:12),
      Row(children:[Expanded(child:DropdownButtonFormField<String>(initialValue:selectedStore,isExpanded:true,items:[const DropdownMenuItem(value:'',child:Text('All nearby shops')),...stores.map((st)=>DropdownMenuItem(value:s(st['id']),child:Text(s(st['name']),overflow:TextOverflow.ellipsis)))],onChanged:(v){selectedStore=v??'';run(loadShop);})),const SizedBox(width:8),FilterChip(label:const Text('Offers'),selected:onlyOffers,onSelected:(v){onlyOffers=v;run(loadShop);})]),
      heading('Shop by category'),
      SingleChildScrollView(scrollDirection:Axis.horizontal,child:Row(crossAxisAlignment:CrossAxisAlignment.start,children:[categoryTile(0,'All items'),...categories.map((c)=>Padding(padding:const EdgeInsets.only(left:7),child:categoryTile(int.tryParse(s(c['id']))??0,s(c['name']))))])),
      Row(children:[Expanded(child:heading(savedOnly?'Saved items':cat==0?'All items':'Products')),FilterChip(label:const Text('Saved'),selected:savedOnly,onSelected:busy?null:(v)=>setState(()=>savedOnly=v))]),
      if(savedOnly)Text('${preferences.favourites.length} saved listing(s). Only items in the current results are shown; load more to find other saved items.'),
      if(visibleProducts.isEmpty)empty(savedOnly?'No saved items match these results.':'No eligible products for this location. Try another address or check partner inventory.')else GridView.builder(physics:const NeverScrollableScrollPhysics(),shrinkWrap:true,gridDelegate:const SliverGridDelegateWithMaxCrossAxisExtent(maxCrossAxisExtent:240,mainAxisExtent:310,crossAxisSpacing:9,mainAxisSpacing:9),itemCount:visibleProducts.length,itemBuilder:(_,i)=>product(visibleProducts[i])),
      if(products.isNotEmpty&&offset%60==0)action('Load more',()=>loadShop(more:true)),
    ]]);
  Widget cartPage()=>ListView(padding:const EdgeInsets.all(14),children:[heading('Checkout'),if(!checkoutAvailable)panel(const Text('Ordering is currently unavailable. You can browse and review your basket.')),if(cart.isEmpty)empty('Your cart is empty'),...cart.map((g)=>panel(Column(crossAxisAlignment:CrossAxisAlignment.start,children:[Text(s(g['store_name']),style:const TextStyle(fontWeight:FontWeight.bold,fontSize:18)),...rows(g['items']).map((p)=>ListTile(contentPadding:EdgeInsets.zero,title:Text(s(p['name'])),subtitle:Text('${money(p['price'])} × ${p['quantity']}${p['eligible']==false?' • Unavailable':''}'),trailing:Row(mainAxisSize:MainAxisSize.min,children:[IconButton(onPressed:busy?null:()=>run(()=>change(p,-1)),icon:const Icon(Icons.remove)),IconButton(onPressed:busy?null:()=>run(()=>change(p,1)),icon:const Icon(Icons.add))]))),Text('Delivery ${money(g['fee'])} • Total ${money(g['total'])}')]))),if((cart.isNotEmpty&&checkoutAvailable)||pendingCheckout!=null)action(pendingCheckout!=null?'Retry previous checkout':'Review and place COD orders',checkout,icon:Icons.shopping_bag_outlined),if(pendingCheckout!=null)TextButton(onPressed:()=>run(()async{await loadOrders();toast('Check order history before abandoning an unconfirmed checkout.');setState(()=>tab=2);}),child:const Text('Check order history'))]);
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
  Future<void> availability(bool on) async {if(!on){autoGps=false;activityTimer?.cancel();}final p=await position();await api.call('/api/platform/rider/state',method:'PUT',data:{'available':on,'lat':p.latitude,'lon':p.longitude});await refreshAll();toast(on?'Available for orders':'Offline');}
  Widget riderPage()=>ListView(padding:const EdgeInsets.all(14),children:[heading('Delivery workspace'),panel(Column(crossAxisAlignment:CrossAxisAlignment.start,children:[Text('Availability: ${obj(dashboard['state']??{})['available']==1?'Online':'Offline'}'),action('Go online / refresh GPS',()=>availability(true),icon:Icons.my_location),action('Go offline',()=>availability(false)),action(autoGps?'Stop automatic GPS':'Enable foreground GPS',toggleGps,icon:Icons.location_on),const Text('Foreground only; keeping this app visible is required.')])),heading('Assigned delivery offers'),...offers.map((o)=>panel(Column(crossAxisAlignment:CrossAxisAlignment.start,children:[Text('${o['store_name']} • ${o['response']}'),Text(s(o['id'])),if(o['response']=='PENDING')Wrap(children:[action('Accept',()async{await api.call('/api/v15/rider/offers/${enc(o['id'])}',method:'POST',data:{'accept':true});await refreshAll();}),TextButton(onPressed:busy?null:()=>run(()async{if(await confirm('Reject assignment','Release this order for another rider?')){await api.call('/api/v15/rider/offers/${enc(o['id'])}',method:'POST',data:{'accept':false});await refreshAll();}}),child:const Text('Reject'))])]))),if(offers.isEmpty)empty('No assigned offers'),if(health['launch_mode']!=true)...rows(dashboard['jobs']??[]).map((j)=>panel(Column(children:[Text(s(j['store_name'])),action('Claim job',()async{await api.call('/api/platform/rider/jobs/${enc(j['id'])}/claim',method:'POST');await refreshAll();})]))),heading('Recorded earnings'),Text(money(earnings.fold<num>(0,(a,e)=>a+(num.tryParse(s(e['amount_paise']))??0))))]);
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
  Widget accountPage()=>ListView(padding:const EdgeInsets.all(14),children:[
      panel(ListTile(contentPadding:EdgeInsets.zero,leading:const CircleAvatar(radius:28,child:Icon(Icons.person_outline)),title:Text(s(user['name']),style:const TextStyle(fontSize:22,fontWeight:FontWeight.bold)),subtitle:Text(s(user['phone']??user['email'])))),
      if(role=='customer')...[
        heading('Shopping'),
        panel(Column(crossAxisAlignment:CrossAxisAlignment.stretch,children:[
          ListTile(contentPadding:EdgeInsets.zero,leading:const Icon(Icons.location_on_outlined),title:const Text('Delivery location'),subtitle:Text(located?address:'Choose your address'),trailing:TextButton(onPressed:busy?null:chooseLocation,child:const Text('Change'))),
          if(located)TextButton.icon(onPressed:busy?null:()=>run(saveAddress),icon:const Icon(Icons.bookmark_add_outlined),label:const Text('Save current address')),
          for(final entry in preferences.addresses)ListTile(contentPadding:EdgeInsets.zero,title:Text(entry.label),subtitle:Text(entry.address),onTap:busy?null:()=>run(()=>selectSavedAddress(entry)),trailing:IconButton(tooltip:'Remove saved address',onPressed:busy?null:()=>run(()=>removeSavedAddress(entry)),icon:const Icon(Icons.delete_outline))),
          if(preferencesVault==null)const Text('Saved addresses and favourites are session-only unless you opt into private-device sign-in.'),
          ListTile(contentPadding:EdgeInsets.zero,leading:const Icon(Icons.favorite_border),title:const Text('Saved items'),subtitle:Text('${preferences.favourites.length} items'),onTap:busy?null:()=>run(openSavedItems)),
          ListTile(contentPadding:EdgeInsets.zero,leading:const Icon(Icons.cloud_outlined),title:const Text('Cloud saved shopping'),subtitle:const Text('Back up or restore saved items and addresses'),onTap:busy?null:()=>run(cloudShopping)),
          if(preferences.addresses.isNotEmpty||preferences.favourites.isNotEmpty)TextButton(onPressed:busy?null:()=>run(clearShoppingPreferences),child:const Text('Clear saved addresses and favourites')),
        ])),
      ],
      heading('Service & support'),
      panel(Column(crossAxisAlignment:CrossAxisAlignment.start,children:[
        Text(health['status']=='healthy'?'Connected':'Connection unavailable',style:const TextStyle(fontWeight:FontWeight.w700)),
        if(role=='customer')Text(checkoutAvailable?'Cash on delivery at eligible stores':'Ordering temporarily unavailable'),
        if(health['maps_configured']!=true)const Text('Automatic address lookup and route estimates are unavailable.'),
        if(role=='admin')Text('${health['database']} · ${health['payments']} · ${health['source_release']}'),
      ])),
      action('Refresh connection',refreshAll,icon:Icons.refresh),
      action('Support centre',supportDesk,icon:Icons.support_agent),
      action(pushToken==null?'Enable notifications':'Disable notifications',pushToken==null?enablePush:disablePush,icon:Icons.notifications_outlined),
      if(role=='admin')action('Integration diagnostics',()async{await showJson('Integration status',await api.call('/api/v17/status'));}),
      heading('Privacy'),
      action('Request account deletion',()async{if(await confirm('Request account deletion','Support will verify your request, resolve outstanding orders or obligations, and delete data except records required to be retained. Continue?')){final result=obj(await api.call('/api/v17/support',method:'POST',data:{'subject':'Account deletion request','body':'Please verify and process deletion of my account and associated personal data.'}));toast("Deletion request submitted: ${result['id']}");}},icon:Icons.delete_outline),
      if(role=='vendor'||role=='admin')action('Merchant settlement records',()async{await showJson('Settlement records',await api.call('/api/launch/merchant'));}),if(role=='admin')...[
      action('Operations queue',()async{await showJson('Operations',await api.call('/api/v17/admin/operations'));}),
      action('Record verified cash',()=>recordSettlement('cash')),action('Record external merchant payout',()=>recordSettlement('payout')),action('Record external rider payout',()=>recordSettlement('rider')),
      action('Create Razorpay TEST QR',testQr),action('Reconcile TEST QR',reconcileTest),action('Request TEST refund',refundTest)
    ],action('Activity inbox',()async{notes=rows(await api.call('/api/v15/notifications'));setState((){});}),...notes.map((n)=>panel(Text('${n['status']??n['message']??n}'))),const SizedBox(height:10),OutlinedButton(onPressed:busy?null:()=>run(signOut),child:const Text('Sign out'))]);
  @override Widget build(BuildContext context){if(user.isEmpty)return emailMode?login():phoneLogin();final customer=role=='customer';final pages=customer?[shop(),cartPage(),orderPage(),accountPage()]:[role=='vendor'?vendorPage():role=='delivery'?riderPage():adminPage(),orderPage(),accountPage()];return Scaffold(appBar:AppBar(backgroundColor:ink,foregroundColor:Colors.white,title:Text(names[role]!),actions:[IconButton(onPressed:busy?null:()=>run(refreshAll),icon:const Icon(Icons.refresh))]),body:Column(children:[if(busy)const LinearProgressIndicator(),Expanded(child:pages[tab])]),bottomNavigationBar:NavigationBar(selectedIndex:tab,onDestinationSelected:(i){setState(()=>tab=i);if((customer&&i==2)||(!customer&&i==1))run(loadOrders);},destinations:customer?[const NavigationDestination(icon:Icon(Icons.storefront),label:'Home'),NavigationDestination(icon:Badge(label:Text('${cart.fold<int>(0,(n,g)=>n+rows(g['items']).length)}'),child:const Icon(Icons.shopping_basket_outlined)),label:'Cart'),const NavigationDestination(icon:Icon(Icons.receipt_long),label:'Orders'),const NavigationDestination(icon:Icon(Icons.person_outline),label:'Account')]:const [NavigationDestination(icon:Icon(Icons.dashboard_outlined),label:'Workspace'),NavigationDestination(icon:Icon(Icons.receipt_long),label:'Orders'),NavigationDestination(icon:Icon(Icons.person_outline),label:'Account')]));}
}
