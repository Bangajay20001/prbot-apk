package id.cerminretak.prbot;
import android.app.*; import android.content.Intent; import android.os.*;
import com.chaquo.python.*; import com.chaquo.python.android.AndroidPlatform;
import java.io.*;
public class BotService extends Service {
 Thread thread; PowerManager.WakeLock wake;
 public IBinder onBind(Intent i){return null;}
 public int onStartCommand(Intent intent,int flags,int startId){
  String ch="prbot";
  NotificationManager nm=(NotificationManager)getSystemService(NOTIFICATION_SERVICE);
  nm.createNotificationChannel(new NotificationChannel(ch,"pr.social Bot",NotificationManager.IMPORTANCE_LOW));
  Notification n=new Notification.Builder(this,ch).setContentTitle("pr.social Bot jalan")
    .setContentText("Bot bekerja di background").setSmallIcon(android.R.drawable.stat_notify_sync).build();
  startForeground(1,n);
  PowerManager pm=(PowerManager)getSystemService(POWER_SERVICE);
  wake=pm.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK,"prbot:bot"); wake.acquire();
  int jedaMin=intent!=null?intent.getIntExtra("jedaMin",15):15;
  int jedaMax=intent!=null?intent.getIntExtra("jedaMax",30):30;
  String mode=intent!=null?intent.getStringExtra("mode"):"mix";
  boolean brutal=intent==null||intent.getBooleanExtra("brutal",true);
  boolean tanpaLike=intent!=null&&intent.getBooleanExtra("tanpaLike",false);
  boolean manasin=intent==null||intent.getBooleanExtra("manasin",true);
  boolean autoWd=intent==null||intent.getBooleanExtra("autoWd",true);
  if(thread==null||!thread.isAlive()){
   thread=new Thread(()->{
    try{
     if(!Python.isStarted()) Python.start(new AndroidPlatform(this));
     Python py=Python.getInstance();
     // redirect python stdout to log file via bridge helper in python
     py.getModule("sys").put("stdout",py.getBuiltins().callAttr("open",
       new File(getFilesDir(),"bot.log").getAbsolutePath(),"a",1));
     py.getModule("sys").put("stderr",py.getModule("sys").get("stdout"));
     py.getModule("bot_bridge").callAttr("run_bot",getFilesDir().getAbsolutePath(),jedaMin,jedaMax,mode,brutal,tanpaLike,manasin,autoWd);
    }catch(Exception e){try(FileWriter w=new FileWriter(new File(getFilesDir(),"bot.log"),true)){
      w.write("ERROR service: "+e+"\n");}catch(Exception ignored){}}
    stopSelf();
   }); thread.start();
  }
  return START_STICKY;
 }
 public void onDestroy(){try{new FileWriter(new File(getFilesDir(),"stop.flag")).close();}catch(Exception ignored){}
  if(thread!=null)thread.interrupt();
  if(wake!=null&&wake.isHeld())wake.release(); super.onDestroy();}
}
