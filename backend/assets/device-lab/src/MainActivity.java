package dev.farmlab.probe;

import android.Manifest;
import android.app.Activity;
import android.content.*;
import android.content.pm.PackageManager;
import android.graphics.*;
import android.hardware.*;
import android.location.*;
import android.net.*;
import android.os.*;
import android.security.keystore.*;
import android.util.Base64;
import android.view.*;
import android.widget.*;
import com.google.android.play.core.integrity.IntegrityManagerFactory;
import com.google.android.play.core.integrity.StandardIntegrityManager;
import org.json.*;
import java.io.*;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.security.*;
import java.security.cert.X509Certificate;
import java.security.spec.ECGenParameterSpec;
import java.util.*;
import java.util.concurrent.*;
import javax.net.ssl.HttpsURLConnection;

/** Explicit, visible diagnostic collection. No accessibility service, input injection or root hiding. */
public final class MainActivity extends Activity implements SensorEventListener {
    private static final String SESSION="dev.farmlab.probe.SESSION", EXPORT="dev.farmlab.probe.EXPORT";
    private static final String KEY_PREFIX="device-lab-v2-";
    private static final int MAX_REPORT=512*1024;
    private final JSONObject evidence=new JSONObject();
    private final ArrayDeque<JSONObject> touches=new ArrayDeque<>(), samples=new ArrayDeque<>();
    private final Handler handler=new Handler(Looper.getMainLooper());
    private final ExecutorService worker=Executors.newSingleThreadExecutor();
    private SensorManager sensors;
    private LocationManager locations;
    private TextView status, sensorStatus, sessionStatus;
    private TouchPad pad;
    private Button keyButton;
    private int touchCount, sampleCount, pending, permissionGeneration=-1;
    private volatile int generation;
    private boolean listening, saveRequested, signing, integrityPending;
    private long started, startedElapsedNs;
    private String sessionId="", challenge="", requestHash="", keyAlias="", lastReport="", lastMessage="";
    private JSONArray certificateChain=new JSONArray();
    private LocationListener locationListener;
    private Runnable locationTimeout;

    private static void put(JSONObject object,String key,Object value){
        try{object.put(key,value);}catch(JSONException ex){throw new IllegalArgumentException(ex);}
    }
    private static String hex(byte[] value){StringBuilder out=new StringBuilder();for(byte b:value)out.append(String.format(Locale.ROOT,"%02x",b&255));return out.toString();}
    private static String b64(byte[] value){return Base64.encodeToString(value,Base64.NO_WRAP);}
    private int dp(int value){return (int)(value*getResources().getDisplayMetrics().density);}
    private TextView label(String text,int size){TextView v=new TextView(this);v.setText(text);v.setTextSize(size);v.setTextColor(Color.rgb(25,35,48));v.setPadding(0,dp(8),0,dp(8));return v;}
    private Button button(LinearLayout layout,String text,View.OnClickListener action){Button b=new Button(this);b.setText(text);b.setAllCaps(false);b.setOnClickListener(action);layout.addView(b);return b;}
    @Override public void onCreate(Bundle state){
        super.onCreate(state);
        sensors=(SensorManager)getSystemService(SENSOR_SERVICE);locations=(LocationManager)getSystemService(LOCATION_SERVICE);
        getWindow().getDecorView().setSystemUiVisibility(View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR|View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR);
        ScrollView scroll=new ScrollView(this);LinearLayout layout=new LinearLayout(this);layout.setOrientation(LinearLayout.VERTICAL);layout.setPadding(dp(18),dp(16),dp(18),dp(20));scroll.addView(layout);
        scroll.setOnApplyWindowInsetsListener((view,insets)->{view.setPadding(insets.getSystemWindowInsetLeft(),insets.getSystemWindowInsetTop(),insets.getSystemWindowInsetRight(),insets.getSystemWindowInsetBottom());return insets;});
        layout.addView(label("Device Lab · 2",28));
        layout.addView(label("Проверка возможностей Android. Измерения не доказывают, что устройством управляет человек.",14));
        sessionStatus=label("",15);layout.addView(sessionStatus);status=label("",14);layout.addView(status);
        layout.addView(label("1. Касания и свайпы",20));layout.addView(label("Коснитесь панели, проведите по ней пальцем. Записываются координаты внутри панели, давление, источник и монотонное время события.",14));
        pad=new TouchPad();layout.addView(pad,new LinearLayout.LayoutParams(-1,dp(180)));
        layout.addView(label("2. Движение устройства",20));sensorStatus=label("Запись остановлена",14);layout.addView(sensorStatus);
        button(layout,"Начать / остановить запись датчиков",v->toggleSensors());
        layout.addView(label("3. Окружение и сеть",20));button(layout,"Обновить снимок окружения и VPN",v->{inspectEnvironment();render("Снимок окружения обновлён");});
        layout.addView(label("Сетевая проба работает только с настроенным HTTPS-сервером. Она отправляет один временный токен; касания и координаты туда не передаются.",14));
        layout.addView(label("4. Геолокация — по разрешению",20));button(layout,"Получить координаты",v->requestLocation());
        layout.addView(label("5. Подпись устройства",20));keyButton=button(layout,"Проверить Android Keystore",v->inspectKey());
        layout.addView(label("В серверной сессии отчёт подписывается ключом Android Keystore. Доверие к сертификатам и Google Integrity проверяет сервер. Локальная запись сама по себе этого не подтверждает.",14));
        button(layout,"Сохранить отчёт текущей сессии",v->saveReport());
        button(layout,"Посмотреть измерения",v->{snapshot();TextView text=label(evidence.toString(),13);text.setTextIsSelectable(true);ScrollView details=new ScrollView(this);details.setPadding(dp(16),dp(8),dp(16),dp(8));details.addView(text);new android.app.AlertDialog.Builder(this).setTitle("Измерения · могут содержать координаты").setView(details).setPositiveButton("Закрыть",null).show();});
        button(layout,"Скопировать сохранённый отчёт",v->{if(lastReport.isEmpty()){render("Сначала сохраните отчёт. Копия может содержать координаты.");return;}((android.content.ClipboardManager)getSystemService(CLIPBOARD_SERVICE)).setPrimaryClip(ClipData.newPlainText("Device Lab",lastReport));render("Отчёт скопирован; он может содержать координаты");});
        button(layout,"Очистить данные и завершить сессию",v->{reset();render("Данные очищены. Доступен локальный режим.");});
        setContentView(scroll);
        // Clean orphaned test aliases from a previous process before generating a new key.
        worker.execute(()->{try{KeyStore s=keyStore();Enumeration<String> names=s.aliases();while(names.hasMoreElements()){String a=names.nextElement();if(a.startsWith(KEY_PREFIX)||a.equals("device-lab-probe"))s.deleteEntry(a);}}catch(Exception ignored){}});
        reset();handleIntent(getIntent());
    }
    private void reset(){
        generation++;String old=keyAlias;keyAlias="";if(!old.isEmpty())worker.execute(()->deleteKey(old));
        stopLocation();stopSensors();touches.clear();samples.clear();touchCount=0;sampleCount=0;pending=0;permissionGeneration=-1;
        integrityPending=false;saveRequested=false;signing=false;sessionId="";challenge="";requestHash="";lastReport="";certificateChain=new JSONArray();
        Iterator<String> keys=evidence.keys();while(keys.hasNext()){keys.next();keys.remove();}
        new File(getFilesDir(),"report.json").delete();new File(getFilesDir(),"report.json.tmp").delete();
        started=SystemClock.elapsedRealtime();startedElapsedNs=SystemClock.elapsedRealtimeNanos();keyButton.setEnabled(true);pad.invalidate();inspectEnvironment();
        put(evidence,"google_integrity","not_configured");sessionStatus.setText("Локальный режим · неподписанный отчёт v1");render("Готово к сбору измерений");
    }
    private void handleIntent(Intent intent){
        if(SESSION.equals(intent.getAction())){
            reset();
            try{
                String id=extra(intent,"session_id",128), ch=extra(intent,"challenge",128), hash=extra(intent,"request_hash",128);
                if(!id.matches("[A-Za-z0-9_-]{1,128}")||!ch.matches("[A-Za-z0-9_-]{43}")||Base64.decode(ch,Base64.URL_SAFE|Base64.NO_PADDING|Base64.NO_WRAP).length!=32||!hash.matches("[A-Za-z0-9_-]{43}"))throw new IllegalArgumentException("session_fields");
                sessionId=id;challenge=ch;requestHash=hash;sessionStatus.setText("Серверная сессия · "+id+"\nНовые измерения · срок проверки ограничен сервером");
                inspectKey();startIntegrity(extra(intent,"cloud_project",24));startNetwork(extra(intent,"network_url",2048),extra(intent,"network_token",4096));
                render("Сессия начата. Выполните касания и запись датчиков, затем сохраните отчёт.");
            }catch(RuntimeException ex){reset();render("Параметры сессии отклонены. Доступен только локальный режим.");}
        }else if(EXPORT.equals(intent.getAction()))saveReport();
    }
    private String extra(Intent i,String name,int max){String s=i.getStringExtra(name);if(s==null)return "";if(s.length()>max)throw new IllegalArgumentException(name);return s;}
    private void render(String message){lastMessage=message;status.setText(message+"\nКасаний: "+touchCount+" · Сэмплов: "+sampleCount+(pending>0?" · Подготовка: "+pending:""));}
    private boolean current(int g){return g==generation&&!isDestroyed();}
    private void done(int g){if(!current(g))return;pending=Math.max(0,pending-1);if(saveRequested&&pending==0)saveReport();else render(lastMessage);}
    private final class TouchPad extends View {
        final Paint paint=new Paint(Paint.ANTI_ALIAS_FLAG);
        TouchPad(){super(MainActivity.this);setContentDescription("Тестовая панель касаний");setFocusable(true);}
        protected void onDraw(Canvas c){c.drawColor(Color.rgb(222,235,248));paint.setColor(Color.rgb(25,65,110));paint.setTextSize(dp(18));c.drawText("Касания: "+touchCount,dp(18),dp(48),paint);paint.setTextSize(dp(14));c.drawText("Свайпайте внутри панели",dp(18),dp(80),paint);}
        public boolean onTouchEvent(MotionEvent event){
            getParent().requestDisallowInterceptTouchEvent(event.getActionMasked()!=MotionEvent.ACTION_UP&&event.getActionMasked()!=MotionEvent.ACTION_CANCEL);
            JSONObject row=new JSONObject();put(row,"event_time_ms",event.getEventTime());put(row,"event_elapsed_ns",SystemClock.elapsedRealtimeNanos()-(SystemClock.uptimeMillis()-event.getEventTime())*1000000L);put(row,"action",event.getActionMasked());put(row,"source",event.getSource());put(row,"device_id",event.getDeviceId());put(row,"tool_type",event.getToolType(0));
            put(row,"x",event.getX());put(row,"y",event.getY());put(row,"pressure",event.getPressure());put(row,"size",event.getSize());put(row,"flags",event.getFlags());put(row,"history_size",event.getHistorySize());put(row,"pointer_count",event.getPointerCount());
            touches.add(row);if(touches.size()>240)touches.removeFirst();touchCount++;invalidate();render("Событие ввода записано");if(event.getActionMasked()==MotionEvent.ACTION_UP)performClick();return true;
        }
        public boolean performClick(){super.performClick();return true;}
    }
    private void toggleSensors(){
        if(listening){stopSensors();return;}JSONArray inventory=new JSONArray();int registered=0;
        for(int type:new int[]{Sensor.TYPE_ACCELEROMETER,Sensor.TYPE_GYROSCOPE,Sensor.TYPE_MAGNETIC_FIELD,Sensor.TYPE_ROTATION_VECTOR}){
            Sensor sensor=sensors.getDefaultSensor(type);JSONObject item=new JSONObject();put(item,"type",type);put(item,"available",sensor!=null);
            if(sensor!=null){put(item,"name",sensor.getName());if(sensors.registerListener(this,sensor,SensorManager.SENSOR_DELAY_NORMAL))registered++;}inventory.put(item);
        }put(evidence,"sensor_inventory",inventory);listening=registered>0;sensorStatus.setText("Подключено датчиков: "+registered);
    }
    private void stopSensors(){if(sensors!=null)sensors.unregisterListener(this);listening=false;if(sensorStatus!=null)sensorStatus.setText("Запись остановлена · сэмплов: "+sampleCount);}
    public void onSensorChanged(SensorEvent event){
        if(!listening||event.timestamp<started*1000000L)return;
        JSONObject row=new JSONObject();put(row,"type",event.sensor.getType());put(row,"timestamp_ns",event.timestamp);put(row,"accuracy",event.accuracy);JSONArray values=new JSONArray();
        for(int i=0;i<Math.min(event.values.length,16);i++){float value=event.values[i];values.put(Float.isNaN(value)||Float.isInfinite(value)?JSONObject.NULL:Double.valueOf(value));}
        put(row,"values",values);samples.add(row);if(samples.size()>600)samples.removeFirst();sampleCount++;if(sampleCount%10==0)sensorStatus.setText("Запись идёт · сэмплов: "+sampleCount);
    }
    public void onAccuracyChanged(Sensor sensor,int accuracy){}
    private void inspectEnvironment(){
        JSONObject env=new JSONObject();JSONArray hints=new JSONArray();for(String p:new String[]{"/system/bin/su","/system/xbin/su","/sbin/su"})if(new File(p).exists())hints.put("su_path:"+p);
        try{Class.forName("de.robv.android.xposed.XposedBridge",false,getClassLoader());hints.put("xposed_class");}catch(ClassNotFoundException ignored){}catch(LinkageError err){hints.put("xposed_class_linkage_error");}
        boolean readable=false;try(BufferedReader r=new BufferedReader(new FileReader("/proc/self/maps"))){String line;int bytes=0;while((line=r.readLine())!=null&&bytes<1048576){bytes+=line.length();String low=line.toLowerCase(Locale.ROOT);if(hints.length()<32&&(low.contains("frida")||low.contains("xposed")||low.contains("lsposed")))hints.put("instrumentation_marker_in_self_maps");}readable=true;}catch(IOException ignored){}
        put(env,"instrumentation_hints",hints);put(env,"self_maps_readable",readable);put(env,"debugger_connected",Debug.isDebuggerConnected());put(env,"build_tags",Build.TAGS);put(env,"app_debuggable_expected",true);put(env,"meaning","Absence of hints does not establish absence of root or instrumentation.");put(evidence,"environment",env);
        JSONObject net=evidence.optJSONObject("network");if(net==null)net=new JSONObject();boolean vpn=false;int count=0;
        try{ConnectivityManager manager=(ConnectivityManager)getSystemService(CONNECTIVITY_SERVICE);for(Network n:manager.getAllNetworks()){NetworkCapabilities cap=manager.getNetworkCapabilities(n);if(cap!=null){count++;if(cap.hasTransport(NetworkCapabilities.TRANSPORT_VPN))vpn=true;}}}catch(SecurityException ignored){}
        put(net,"visible_networks",count);put(net,"vpn_transport_observed",vpn);put(net,"public_ip","not_measured");put(net,"tls_tcp","requires_test_server");if(!net.has("probe_status"))put(net,"probe_status","not_configured");put(net,"meaning","VPN presence alone is not a rejection reason. Visibility may be incomplete.");put(evidence,"network",net);
    }
    private void requestLocation(){
        if(checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION)!=PackageManager.PERMISSION_GRANTED&&checkSelfPermission(Manifest.permission.ACCESS_COARSE_LOCATION)!=PackageManager.PERMISSION_GRANTED){permissionGeneration=generation;requestPermissions(new String[]{Manifest.permission.ACCESS_FINE_LOCATION,Manifest.permission.ACCESS_COARSE_LOCATION},10);return;}
        stopLocation();final int g=generation;
        locationListener=new LocationListener(){public void onLocationChanged(Location location){if(!current(g))return;JSONObject data=new JSONObject();put(data,"latitude",location.getLatitude());put(data,"longitude",location.getLongitude());put(data,"accuracy_m",location.getAccuracy());put(data,"provider",location.getProvider());put(data,"age_ms",(SystemClock.elapsedRealtimeNanos()-location.getElapsedRealtimeNanos())/1000000);put(data,"mock_flag",location.isFromMockProvider());put(evidence,"location",data);stopLocation();render("Координаты получены. Включаются только в локальный отчёт.");}public void onProviderEnabled(String n){}public void onProviderDisabled(String n){}public void onStatusChanged(String n,int s,Bundle b){}};
        boolean requested=false;for(String provider:new String[]{LocationManager.GPS_PROVIDER,LocationManager.NETWORK_PROVIDER})try{if(locations.isProviderEnabled(provider)){locations.requestLocationUpdates(provider,1000,0,locationListener);requested=true;}}catch(SecurityException|IllegalArgumentException ignored){}
        if(requested){locationTimeout=()->{if(current(g)){stopLocation();render("Координаты не получены за 20 секунд; результат неизвестен.");}};handler.postDelayed(locationTimeout,20000);render("Ожидание координат, до 20 секунд");}else render("Геолокация недоступна: проверьте разрешение и настройки");
    }
    private void stopLocation(){if(locationTimeout!=null)handler.removeCallbacks(locationTimeout);locationTimeout=null;if(locations!=null&&locationListener!=null)try{locations.removeUpdates(locationListener);}catch(SecurityException ignored){}locationListener=null;}
    @Override public void onRequestPermissionsResult(int code,String[] permissions,int[] results){super.onRequestPermissionsResult(code,permissions,results);if(code==10&&permissionGeneration==generation){permissionGeneration=-1;if(checkSelfPermission(Manifest.permission.ACCESS_COARSE_LOCATION)==PackageManager.PERMISSION_GRANTED)requestLocation();else render("Геолокация не разрешена; результат неизвестен");}}
    private static KeyStore keyStore()throws Exception{KeyStore store=KeyStore.getInstance("AndroidKeyStore");store.load(null);return store;}
    private static void deleteKey(String alias){try{KeyStore s=keyStore();if(s.containsAlias(alias))s.deleteEntry(alias);}catch(Exception ignored){}}
    private static KeyPair generateKey(String alias,byte[] challenge)throws Exception{
        KeyPairGenerator generator=KeyPairGenerator.getInstance(KeyProperties.KEY_ALGORITHM_EC,"AndroidKeyStore");KeyGenParameterSpec.Builder spec=new KeyGenParameterSpec.Builder(alias,KeyProperties.PURPOSE_SIGN|KeyProperties.PURPOSE_VERIFY).setAlgorithmParameterSpec(new ECGenParameterSpec("secp256r1")).setDigests(KeyProperties.DIGEST_SHA256);
        if(challenge!=null)spec.setAttestationChallenge(challenge);generator.initialize(spec.build());return generator.generateKeyPair();
    }
    private void inspectKey(){
        if(!keyAlias.isEmpty()){render("Ключ текущей сессии уже создан или создаётся");return;}
        keyButton.setEnabled(false);final int g=generation;final boolean session=!sessionId.isEmpty();final String alias=KEY_PREFIX+UUID.randomUUID();keyAlias=alias;
        final byte[] nonce=session?Base64.decode(challenge,Base64.URL_SAFE|Base64.NO_PADDING|Base64.NO_WRAP):new byte[32];if(!session)new SecureRandom().nextBytes(nonce);pending++;render("Запрос Android Keystore…");
        worker.execute(()->{
            if(g!=generation)return;
            JSONObject data=new JSONObject();JSONArray chainOut=new JSONArray();boolean retain=false;
            try{
                KeyPair pair;
                try{pair=generateKey(alias,nonce);put(data,"attestation_status","evidence_collected");}
                catch(Exception ex){put(data,"attestation_status","unavailable");put(data,"attestation_error_type",ex.getClass().getSimpleName());deleteKey(alias);pair=generateKey(alias,null);}
                KeyStore store=keyStore();KeyInfo info=KeyFactory.getInstance("EC","AndroidKeyStore").getKeySpec(pair.getPrivate(),KeyInfo.class);put(data,"inside_secure_hardware",info.isInsideSecureHardware());if(Build.VERSION.SDK_INT>=31)put(data,"security_level",info.getSecurityLevel());
                java.security.cert.Certificate[] chain=store.getCertificateChain(alias);if(chain==null||chain.length<1||chain.length>16)throw new GeneralSecurityException("certificate_count");
                for(java.security.cert.Certificate cert:chain){byte[] der=cert.getEncoded();if(der.length>32768)throw new GeneralSecurityException("certificate_size");chainOut.put(b64(der));}
                put(data,"certificate_count",chain.length);put(data,"attestation_extension_present",((X509Certificate)chain[0]).getExtensionValue("1.3.6.1.4.1.11129.2.1.17")!=null);put(data,"server_verification","not_performed");put(data,"status","evidence_collected");retain=session&&g==generation;
            }catch(Exception ex){put(data,"status","unavailable");put(data,"error_type",ex.getClass().getSimpleName());}
            if(!retain)deleteKey(alias);put(data,"key_deleted",!retain);final JSONArray certs=chainOut;final boolean kept=retain;
            runOnUiThread(()->{if(!current(g))return;if(!kept){keyAlias="";keyButton.setEnabled(true);}certificateChain=certs;put(evidence,"keystore",data);render("Keystore: "+("evidence_collected".equals(data.optString("status"))?"измерения получены":"недоступен")+". Доверие проверяет сервер.");done(g);});
        });
    }
    private void startIntegrity(String project){
        if(project.isEmpty()){put(evidence,"google_integrity","not_configured");return;}final long number;
        try{if(!project.matches("[0-9]{1,19}"))throw new IllegalArgumentException();number=Long.parseLong(project);if(number<=0)throw new IllegalArgumentException();}catch(RuntimeException ex){put(evidence,"google_integrity","invalid_configuration");return;}
        final int g=generation;final String hash=requestHash;pending++;integrityPending=true;put(evidence,"google_integrity","pending");
        handler.postDelayed(()->finishIntegrity(g,null,"timeout"),65000);
        try{StandardIntegrityManager manager=IntegrityManagerFactory.createStandard(getApplicationContext());
            manager.prepareIntegrityToken(StandardIntegrityManager.PrepareIntegrityTokenRequest.builder().setCloudProjectNumber(number).build())
                .addOnSuccessListener(provider->{if(!current(g)||!integrityPending)return;provider.request(StandardIntegrityManager.StandardIntegrityTokenRequest.builder().setRequestHash(hash).build())
                    .addOnSuccessListener(result->finishIntegrity(g,result.token(),null)).addOnFailureListener(ex->finishIntegrity(g,null,ex.getClass().getSimpleName()));})
                .addOnFailureListener(ex->finishIntegrity(g,null,ex.getClass().getSimpleName()));
        }catch(RuntimeException ex){finishIntegrity(g,null,ex.getClass().getSimpleName());}
    }
    private void finishIntegrity(int g,String token,String error){
        if(!current(g)||!integrityPending)return;integrityPending=false;
        if(token!=null&&!token.isEmpty()&&token.getBytes(StandardCharsets.UTF_8).length<=65536){put(evidence,"integrity_token",token);put(evidence,"google_integrity","token_received_unverified");}
        else{put(evidence,"google_integrity","unavailable");put(evidence,"integrity_error_type",error==null?"invalid_token_size":error);}
        render("Google Integrity: "+(token!=null?"ответ получен; проверяет сервер":"недоступен"));done(g);
    }
    private void startNetwork(String endpoint,String token){
        JSONObject net=evidence.optJSONObject("network");if(endpoint.isEmpty()||token.isEmpty()){put(net,"probe_status","not_configured");return;}
        final URL url;try{url=new URL(endpoint);if(!"https".equalsIgnoreCase(url.getProtocol())||url.getHost().isEmpty()||url.getUserInfo()!=null||url.getRef()!=null)throw new IllegalArgumentException();}catch(Exception ex){put(net,"probe_status","invalid_configuration");return;}
        final int g=generation;pending++;put(net,"probe_status","pending");
        worker.execute(()->{if(g!=generation)return;String receipt=null,error=null;HttpsURLConnection conn=null;try{
            conn=(HttpsURLConnection)url.openConnection();conn.setConnectTimeout(10000);conn.setReadTimeout(10000);conn.setInstanceFollowRedirects(false);conn.setUseCaches(false);conn.setRequestMethod("POST");conn.setDoOutput(true);conn.setRequestProperty("Content-Type","application/json");conn.setRequestProperty("Accept","application/json");
            JSONObject body=new JSONObject();put(body,"token",token);byte[] bytes=body.toString().getBytes(StandardCharsets.UTF_8);conn.setFixedLengthStreamingMode(bytes.length);try(OutputStream out=conn.getOutputStream()){out.write(bytes);}
            if(conn.getResponseCode()!=200)throw new IOException("http_status");if(conn.getContentLengthLong()>32768)throw new IOException("response_size");
            ByteArrayOutputStream data=new ByteArrayOutputStream();long deadline=SystemClock.elapsedRealtime()+15000;try(InputStream in=conn.getInputStream()){byte[] chunk=new byte[2048];int count;while((count=in.read(chunk))!=-1){if(data.size()+count>32768||SystemClock.elapsedRealtime()>deadline)throw new IOException("response_limit");data.write(chunk,0,count);}}
            JSONObject result=new JSONObject(new String(data.toByteArray(),StandardCharsets.UTF_8));Object value=result.opt("receipt");if(!(value instanceof String)||((String)value).isEmpty()||((String)value).length()>16384)throw new IOException("receipt_size");receipt=(String)value;
        }catch(Exception ex){error=ex.getClass().getSimpleName();}finally{if(conn!=null)conn.disconnect();}
            final String answer=receipt,fail=error;runOnUiThread(()->{if(!current(g))return;JSONObject network=evidence.optJSONObject("network");put(network,"probe_status",answer==null?"unavailable":"receipt_received_unverified");if(answer!=null)put(network,"probe_receipt",answer);else put(network,"probe_error_type",fail);render("Сетевая проба: "+(answer==null?"недоступна":"квитанция получена; проверяет сервер"));done(g);});
        });
    }
    private void snapshot(){
        put(evidence,"schema_version",sessionId.isEmpty()?1:2);put(evidence,"session_elapsed_ms",SystemClock.elapsedRealtime()-started);put(evidence,"human_verdict","not_established");put(evidence,"touch_event_count",touchCount);put(evidence,"sensor_sample_count",sampleCount);put(evidence,"touch_time_basis","uptime_millis");put(evidence,"sensor_time_basis","elapsed_realtime_nanos");put(evidence,"event_elapsed_clock_conversion","approximate_uptime_to_elapsed; millisecond_quantization_and_sampling_skew");put(evidence,"capture_start_elapsed_ns",startedElapsedNs);put(evidence,"capture_end_elapsed_ns",SystemClock.elapsedRealtimeNanos());
        put(evidence,"touches",new JSONArray(touches));put(evidence,"sensor_samples",new JSONArray(samples));if(!sessionId.isEmpty()){put(evidence,"session_id",sessionId);put(evidence,"challenge",challenge);put(evidence,"request_hash",requestHash);}
    }
    private void saveReport(){
        saveRequested=true;if(pending>0){render("Сохранение начнётся после завершения подготовки");return;}if(signing)return;saveRequested=false;snapshot();final String payload=evidence.toString();
        if(payload.getBytes(StandardCharsets.UTF_8).length>384*1024){render("Отчёт слишком велик; очистите данные и повторите");return;}
        if(sessionId.isEmpty()){persist(payload,generation);return;}
        if(keyAlias.isEmpty()||certificateChain.length()==0){render("Подпись недоступна. Повторите проверку Keystore и сохранение.");return;}
        signing=true;final int g=generation;final String id=sessionId,ch=challenge,alias=keyAlias;final JSONArray certs=certificateChain;render("Подписание отчёта текущей сессии…");
        worker.execute(()->{String output=null,error=null;try{
            String hash=hex(MessageDigest.getInstance("SHA-256").digest(payload.getBytes(StandardCharsets.UTF_8)));Signature signature=Signature.getInstance("SHA256withECDSA");signature.initSign((PrivateKey)keyStore().getKey(alias,null));signature.update((id+"\n"+ch+"\n"+hash).getBytes(StandardCharsets.UTF_8));
            JSONObject envelope=new JSONObject();put(envelope,"schema_version",2);put(envelope,"session_id",id);put(envelope,"challenge",ch);put(envelope,"payload",payload);put(envelope,"signature",b64(signature.sign()));put(envelope,"certificate_chain",certs);output=envelope.toString();if(output.getBytes(StandardCharsets.UTF_8).length>MAX_REPORT)throw new IOException("envelope_size");
        }catch(Exception ex){error=ex.getClass().getSimpleName();}final String result=output,fail=error;runOnUiThread(()->{if(!current(g))return;signing=false;if(fail!=null)render("Не удалось подписать отчёт: "+fail);else persist(result,g);if(saveRequested)saveReport();});});
    }
    private void persist(String output,int g){
        if(!current(g))return;File tmp=new File(getFilesDir(),"report.json.tmp");try{byte[] bytes=output.getBytes(StandardCharsets.UTF_8);if(bytes.length>MAX_REPORT)throw new IOException("report_size");try(FileOutputStream file=new FileOutputStream(tmp)){file.write(bytes);file.getFD().sync();}if(!tmp.renameTo(new File(getFilesDir(),"report.json")))throw new IOException("rename");lastReport=output;render("Отчёт сохранён: files/report.json · "+bytes.length+" байт");}catch(IOException ex){tmp.delete();render("Не удалось сохранить отчёт: "+ex.getClass().getSimpleName());}
    }
    @Override protected void onNewIntent(Intent intent){super.onNewIntent(intent);setIntent(intent);handleIntent(intent);}
    @Override protected void onPause(){super.onPause();stopSensors();stopLocation();}
    @Override protected void onDestroy(){generation++;stopLocation();stopSensors();handler.removeCallbacksAndMessages(null);String old=keyAlias;if(!old.isEmpty())worker.execute(()->deleteKey(old));worker.shutdown();super.onDestroy();}
}
