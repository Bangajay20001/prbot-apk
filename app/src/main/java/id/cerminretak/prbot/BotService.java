package id.cerminretak.prbot;
import android.app.*; import android.content.*; import android.os.*;
import com.chaquo.python.*; import com.chaquo.python.android.AndroidPlatform;
import java.io.*;
/** v2.0 pause/resume + v1.8 background fix:
 * - Swipe tutup app / onDestroy TIDAK menulis stop.flag (itu biang mati v1.7).
 * - stop.flag hanya dari tombol STOP / notifikasi STOP.
 * - START_STICKY + restart terjadwal kalau dibunuh sistem, setting terakhir
 *   disimpan di SharedPreferences. STOP manual = tidak nyala lagi. */
public class BotService extends Service {
 static volatile boolean RUNNING=false;
 static PowerManager.WakeLock wake;
 Thread thread;
 static boolean isRunning(){return RUNNING;}
 public IBinder onBind(Intent i){return null;}

 SharedPreferences prefs(){return getSharedPreferences("botrun",0);}
 boolean desired(){return prefs().getBoolean("desired",false);}

 void scheduleRestart(long delayMs){
  if(!desired())return;
  try{
   Intent i=new Intent(this,BotService.class);i.setAction("RESTART");
   PendingIntent pi=PendingIntent.getService(this,7,i,
    PendingIntent.FLAG_UPDATE_CURRENT|PendingIntent.FLAG_IMMUTABLE);
   AlarmManager am=(AlarmManager)getSystemService(ALARM_SERVICE);
   am.setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP,
    System.currentTimeMillis()+delayMs,pi);
  }catch(Exception ignored){}}
 void cancelRestart(){
  try{
   Intent i=new Intent(this,BotService.class);i.setAction("RESTART");
   PendingIntent pi=PendingIntent.getService(this,7,i,
    PendingIntent.FLAG_UPDATE_CURRENT|PendingIntent.FLAG_IMMUTABLE);
   ((AlarmManager)getSystemService(ALARM_SERVICE)).cancel(pi);
  }catch(Exception ignored){}}

 Notification buildNotif(String text){
  String ch="prbot";
  NotificationManager nm=(NotificationManager)getSystemService(NOTIFICATION_SERVICE);
  nm.createNotificationChannel(new NotificationChannel(ch,"pr.social Bot",
   NotificationManager.IMPORTANCE_LOW));
  Intent stopI=new Intent(this,BotService.class);stopI.setAction("STOP");
  PendingIntent pi=PendingIntent.getService(this,2,stopI,
   PendingIntent.FLAG_UPDATE_CURRENT|PendingIntent.FLAG_IMMUTABLE);
  boolean paused=new File(getFilesDir(),"pause.flag").exists();
  Intent pauseI=new Intent(this,BotService.class);
  pauseI.setAction(paused?"RESUME":"PAUSE");
  PendingIntent pp=PendingIntent.getService(this,4,pauseI,
   PendingIntent.FLAG_UPDATE_CURRENT|PendingIntent.FLAG_IMMUTABLE);
  Intent openI=new Intent(this,MainActivity.class);
  PendingIntent po=PendingIntent.getActivity(this,3,openI,
   PendingIntent.FLAG_UPDATE_CURRENT|PendingIntent.FLAG_IMMUTABLE);
  return new Notification.Builder(this,ch)
   .setContentTitle("pr.social Bot jalan di background")
   .setContentText(text)
   .setSmallIcon(android.R.drawable.stat_notify_sync).setContentIntent(po)
   .setOngoing(true)
   .addAction(android.R.drawable.ic_media_pause,
    paused?"RESUME":"PAUSE",pp)
   .addAction(android.R.drawable.ic_media_pause,"STOP",pi).build();}

 public int onStartCommand(Intent intent,int flags,int startId){
  String action=intent!=null?intent.getAction():null;
  if("PAUSE".equals(action)){
   try{new FileWriter(new File(getFilesDir(),"pause.flag")).close();}
   catch(Exception ignored){}
   if(RUNNING)startForeground(1,buildNotif(
    "Worker PAUSE — grind dijeda, RESUME buat lanjut"));
   return START_STICKY;}
  if("RESUME".equals(action)){
   try{new File(getFilesDir(),"pause.flag").delete();}
   catch(Exception ignored){}
   if(RUNNING)startForeground(1,buildNotif(
    "Worker RESUME — grind lanjut di background"));
   return START_STICKY;}
  if("STOP".equals(action)){
   // v4.0 commit() bukan apply(): STOP harus persisten sebelum
   // proses bisa dibunuh OEM. stopGen menandai generasi run
   // yang dibatalkan, termasuk yang thread-nya belum masuk.
   SharedPreferences sp=prefs();
   sp.edit().putBoolean("desired",false)
    .putLong("stopGen",sp.getLong("stopGen",0)+1)
    .putLong("stopAtGen",sp.getLong("startGen",0)).commit();
   cancelRestart();
   try{new FileWriter(new File(getFilesDir(),"stop.flag")).close();}
   catch(Exception ignored){}
   if(thread==null||!thread.isAlive()){RUNNING=false;stopSelf();}
   return START_NOT_STICKY;}
  // START eksplisit / RESTART terjadwal / restart sistem (intent null)
  SharedPreferences p=prefs();
  boolean explicitStart=intent!=null&&intent.hasExtra("jedaMin");
  if(explicitStart){
   // START eksplisit dari UI = mulai jalan, bukan pause sisa.
   // Restart terjadwal/sistem tidak lewat sini, pause tetap persisten.
   try{new File(getFilesDir(),"pause.flag").delete();}
   catch(Exception ignored){}
   p.edit().putBoolean("desired",true)
    .putLong("startGen",p.getLong("startGen",0)+1)
    .putInt("jedaMin",intent.getIntExtra("jedaMin",15))
    .putInt("jedaMax",intent.getIntExtra("jedaMax",30))
    .putString("mode",intent.getStringExtra("mode"))
    .putBoolean("brutal",intent.getBooleanExtra("brutal",true))
    .putBoolean("tanpaLike",intent.getBooleanExtra("tanpaLike",false))
    .putBoolean("manasin",intent.getBooleanExtra("manasin",true))
    .putBoolean("autoWd",intent.getBooleanExtra("autoWd",true))
    .putLong("startedAt",System.currentTimeMillis()).commit();
  }
  if(!desired()){stopSelf();return START_NOT_STICKY;}
  startForeground(1,buildNotif("Bot bekerja di background — ketuk STOP buat berhenti bersih"));
  if(thread!=null&&thread.isAlive())return START_STICKY; // START dobel ditolak
  // stop.flag sisa STOP lama dibersihkan hanya saat start yang diinginkan
  try{new File(getFilesDir(),"stop.flag").delete();}catch(Exception ignored){}
  PowerManager pm=(PowerManager)getSystemService(POWER_SERVICE);
  if(wake==null){wake=pm.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK,"prbot:bot");
   wake.setReferenceCounted(false);}
  if(!wake.isHeld())wake.acquire(12*60*60*1000L);
  final int jedaMin=p.getInt("jedaMin",15), jedaMax=p.getInt("jedaMax",30);
  final String mode=p.getString("mode","mix")==null?"mix":p.getString("mode","mix");
  final boolean brutal=p.getBoolean("brutal",true);
  final boolean tanpaLike=p.getBoolean("tanpaLike",false);
  final boolean manasin=p.getBoolean("manasin",true);
  final boolean autoWd=p.getBoolean("autoWd",true);
  RUNNING=true;
  final long myGen=p.getLong("startGen",0);
  thread=new Thread(()->{
   long wakeAt=System.currentTimeMillis();
   Thread monitor=new Thread(()->{
    while(RUNNING){
     try{Thread.sleep(60000);}catch(Exception ignored){}
     if(!RUNNING)break;
     // perpanjang WakeLock sebelum 12 jam habis
     if(System.currentTimeMillis()-wakeAt>11*60*60*1000L&&wake!=null){
      try{if(wake.isHeld())wake.release();
       wake.acquire(12*60*60*1000L);}catch(Exception ignored){}}
     // notifikasi ongoing: aktivitas terakhir dari log
     try{File log=new File(getFilesDir(),"bot.log");
      String jam=new java.text.SimpleDateFormat("HH:mm:ss",
       java.util.Locale.US).format(new java.util.Date(log.lastModified()));
      NotificationManager nm=(NotificationManager)
       getSystemService(NOTIFICATION_SERVICE);
      nm.notify(1,buildNotif("Aktivitas terakhir "+jam+" — STOP buat berhenti bersih"));
     }catch(Exception ignored){}}});
   monitor.setDaemon(true);monitor.start();
   try{
    // v4.0 STOP yang ditekan sesudah START tapi sebelum thread
    // ini masuk: generasi stop lebih baru / desired mati =
    // run dibatalkan, stop.flag tidak dihapus sepihak.
    if(!desired()||prefs().getLong("stopGen",0)>0
      &&prefs().getLong("stopAtGen",-1)>=myGen){
     try(FileWriter w=new FileWriter(
       new File(getFilesDir(),"bot.log"),true)){
      w.write("STOP sebelum bot mulai, run dibatalkan\n");}
     catch(Exception ignored){}
     // START baru yang datang selagi thread lama ini belum masuk
     // tidak boleh hilang: jadwalkan nyala generasi baru.
     if(desired()&&prefs().getLong("startGen",0)>myGen)
      scheduleRestart(1000);
    }else{
    if(!Python.isStarted())Python.start(new AndroidPlatform(this));
    Python py=Python.getInstance();
    py.getModule("sys").put("stdout",py.getBuiltins().callAttr("open",
      new File(getFilesDir(),"bot.log").getAbsolutePath(),"a",1));
    py.getModule("sys").put("stderr",py.getModule("sys").get("stdout"));
    int rc=py.getModule("bot_bridge").callAttr("run_bot",
      getFilesDir().getAbsolutePath(),jedaMin,jedaMax,mode,
      brutal,tanpaLike,manasin,autoWd).toInt();
    if(rc==3){
     // lock eksekusi bridge: run manual lagi jalan, Auto
     // ditolak. desired dimatikan biar tidak restart sendiri
     // dan UI tidak mengklaim bot jalan.
     prefs().edit().putBoolean("desired",false).commit();}
    }
   }catch(Exception e){try(FileWriter w=new FileWriter(
     new File(getFilesDir(),"bot.log"),true)){
     w.write("ERROR service: "+e+"\n");}catch(Exception ignored){}}
   RUNNING=false;
   if(wake!=null&&wake.isHeld()){try{wake.release();}catch(Exception ignored){}}
   // kalau masih diinginkan (bukan STOP manual) tapi thread selesai
   // karena error/suspend: jangan restart membabi buta, laporkan di log.
   try{stopForeground(true);}catch(Exception ignored){}
   stopSelf();
  });thread.start();
  return START_STICKY;
 }
 public void onTaskRemoved(Intent rootIntent){
  // Swipe dari recents BUKAN STOP. Kalau OEM membunuh proses sesudah ini,
  // restart terjadwal menyalakan lagi dengan setting terakhir.
  if(desired()&&RUNNING)scheduleRestart(5000);
  super.onTaskRemoved(rootIntent);}
 // Android 15+ batas waktu FGS dataSync: berhenti foreground dengan jujur,
 // jadwalkan nyala lagi. Tanpa @Override biar tetap compile di SDK 34.
 public void onTimeout(int startId,int fgsType){
  try{FileWriter w=new FileWriter(new File(getFilesDir(),"bot.log"),true);
   w.write("[--:--] Batas waktu background Android tercapai, "
    +"bot dijadwalkan nyala lagi\n");w.close();}catch(Exception ignored){}
  scheduleRestart(60000);
  try{stopForeground(true);}catch(Exception ignored){}
  stopSelf();}
 public void onDestroy(){
  // v1.8: TIDAK menulis stop.flag di sini. Service disapu sistem/OEM
  // bukan perintah berhenti dari Ajayy.
  if(desired()&&RUNNING)scheduleRestart(5000);
  if(thread==null||!thread.isAlive()){RUNNING=false;
   if(wake!=null&&wake.isHeld()){try{wake.release();}catch(Exception ignored){}}}
  super.onDestroy();}
}
