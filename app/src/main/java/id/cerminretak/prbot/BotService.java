package id.cerminretak.prbot;
import android.app.*; import android.content.Intent; import android.os.*;
import com.chaquo.python.*; import com.chaquo.python.android.AndroidPlatform;
import java.io.*;
public class BotService extends Service {
 Thread thread; PowerManager.WakeLock wake;
 static volatile boolean RUNNING=false;
 static boolean isRunning(){return RUNNING;}
 public IBinder onBind(Intent i){return null;}
 public int onStartCommand(Intent intent,int flags,int startId){
  if(intent!=null&&"STOP".equals(intent.getAction())){
   try{new FileWriter(new File(getFilesDir(),"stop.flag")).close();}catch(Exception ignored){}
   return START_NOT_STICKY;}
  String ch="prbot";
  NotificationManager nm=(NotificationManager)getSystemService(NOTIFICATION_SERVICE);
  nm.createNotificationChannel(new NotificationChannel(ch,"pr.social Bot",NotificationManager.IMPORTANCE_LOW));
  Intent stopI=new Intent(this,BotService.class);stopI.setAction("STOP");
  PendingIntent pi=PendingIntent.getService(this,2,stopI,PendingIntent.FLAG_UPDATE_CURRENT|PendingIntent.FLAG_IMMUTABLE);
  Intent openI=new Intent(this,MainActivity.class);
  PendingIntent po=PendingIntent.getActivity(this,3,openI,PendingIntent.FLAG_UPDATE_CURRENT|PendingIntent.FLAG_IMMUTABLE);
  Notification n=new Notification.Builder(this,ch).setContentTitle("pr.social Bot jalan")
    .setContentText("Bot bekerja di background — ketuk STOP buat berhenti bersih")
    .setSmallIcon(android.R.drawable.stat_notify_sync).setContentIntent(po)
    .addAction(android.R.drawable.ic_media_pause,"STOP",pi).build();
  startForeground(1,n);
  if(thread!=null&&thread.isAlive())return START_NOT_STICKY; // START dobel ditolak
  PowerManager pm=(PowerManager)getSystemService(POWER_SERVICE);
  wake=pm.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK,"prbot:bot");
  wake.acquire(12*60*60*1000L);
  int jedaMin=intent!=null?intent.getIntExtra("jedaMin",15):15;
  int jedaMax=intent!=null?intent.getIntExtra("jedaMax",30):30;
  String mode=intent!=null&&intent.getStringExtra("mode")!=null?intent.getStringExtra("mode"):"mix";
  boolean brutal=intent==null||intent.getBooleanExtra("brutal",true);
  boolean tanpaLike=intent!=null&&intent.getBooleanExtra("tanpaLike",false);
  boolean manasin=intent==null||intent.getBooleanExtra("manasin",true);
  boolean autoWd=intent==null||intent.getBooleanExtra("autoWd",true);
  RUNNING=true;
  thread=new Thread(()->{
   try{
    if(!Python.isStarted()) Python.start(new AndroidPlatform(this));
    Python py=Python.getInstance();
    py.getModule("sys").put("stdout",py.getBuiltins().callAttr("open",
      new File(getFilesDir(),"bot.log").getAbsolutePath(),"a",1));
    py.getModule("sys").put("stderr",py.getModule("sys").get("stdout"));
    py.getModule("bot_bridge").callAttr("run_bot",getFilesDir().getAbsolutePath(),jedaMin,jedaMax,mode,brutal,tanpaLike,manasin,autoWd);
   }catch(Exception e){try(FileWriter w=new FileWriter(new File(getFilesDir(),"bot.log"),true)){
     w.write("ERROR service: "+e+"\n");}catch(Exception ignored){}}
   RUNNING=false;
   if(wake!=null&&wake.isHeld())wake.release();
   stopForeground(true); stopSelf();
  }); thread.start();
  return START_NOT_STICKY;
 }
 public void onDestroy(){
  // Jangan bunuh thread Python di tengah tugas: minta berhenti bersih.
  try{new FileWriter(new File(getFilesDir(),"stop.flag")).close();}catch(Exception ignored){}
  if(thread==null||!thread.isAlive()){RUNNING=false;
   if(wake!=null&&wake.isHeld())wake.release();}
  super.onDestroy();}
}
