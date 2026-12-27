package id.cerminretak.prbot;
import android.app.Activity; import android.content.*; import android.graphics.Color;
import android.os.*; import android.view.*; import android.widget.*;
import com.chaquo.python.*; import com.chaquo.python.android.AndroidPlatform;
import java.io.*; import java.nio.charset.StandardCharsets;
public class MainActivity extends Activity {
 EditText igCookie, prToken, igUser; TextView logView, statusView; Spinner speed, mode;
 Handler h=new Handler(Looper.getMainLooper());
 int dp(int v){return (int)(v*getResources().getDisplayMetrics().density);}
 TextView tv(String s,int size,int color,boolean bold){TextView t=new TextView(this);t.setText(s);t.setTextSize(size);t.setTextColor(color);if(bold)t.setTypeface(null,1);return t;}
 EditText field(String hint){EditText e=new EditText(this);e.setHint(hint);e.setHintTextColor(0xFF64748B);e.setTextColor(Color.WHITE);
  e.setBackgroundColor(0xFF111C30);e.setPadding(dp(14),dp(12),dp(14),dp(12));return e;}
 Button btn(String s,int bg){Button b=new Button(this);b.setText(s);b.setTextColor(Color.WHITE);b.setBackgroundColor(bg);return b;}
 protected void onCreate(Bundle b){super.onCreate(b);
  if(!Python.isStarted()) Python.start(new AndroidPlatform(this));
  ScrollView sv=new ScrollView(this); LinearLayout root=new LinearLayout(this);
  root.setOrientation(1); root.setPadding(dp(20),dp(24),dp(20),dp(24)); root.setBackgroundColor(0xFF0B1220);
  root.addView(tv("pr.social Bot",28,Color.WHITE,true));
  root.addView(tv("Dashboard • Setup • Log Live",14,0xFF94A3B8,false));
  statusView=tv("Status: berhenti",16,0xFF38BDF8,true); root.addView(statusView);
  root.addView(tv("\nSETUP SEKALI TEMPEL",13,0xFF38BDF8,true));
  igUser=field("Username IG (tanpa @)"); root.addView(igUser);
  igCookie=field("Cookie IG"); root.addView(igCookie);
  prToken=field("Token / cookie pr.social"); root.addView(prToken);
  root.addView(tv("Kosongkan kolom = pakai config lama. Config tersimpan privat di aplikasi.",12,0xFF94A3B8,false));
  Button save=btn("SIMPAN SETUP",0xFF2563EB); root.addView(save);
  root.addView(tv("\nKECEPATAN & MODE AKSI",13,0xFF38BDF8,true));
  speed=new Spinner(this); speed.setAdapter(new ArrayAdapter<>(this,android.R.layout.simple_spinner_dropdown_item,
    new String[]{"Kilat 5-15 detik","Brutal 15-30 detik","Cepat 45-90 detik","Aman 120-240 detik"})); root.addView(speed);
  mode=new Spinner(this); mode.setAdapter(new ArrayAdapter<>(this,android.R.layout.simple_spinner_dropdown_item,
    new String[]{"Mix","Follow only","Like only"})); root.addView(mode);
  LinearLayout row=new LinearLayout(this); row.setOrientation(0);
  Button start=btn("▶ START",0xFF16A34A); Button stop=btn("■ STOP",0xFFDC2626);
  row.addView(start,new LinearLayout.LayoutParams(0,-2,1)); row.addView(stop,new LinearLayout.LayoutParams(0,-2,1));
  root.addView(row);
  root.addView(tv("\nLOG LIVE",13,0xFF38BDF8,true));
  logView=tv("Belum ada log.",12,0xFFCBD5E1,false); logView.setBackgroundColor(0xFF020617); logView.setPadding(dp(12),dp(12),dp(12),dp(12));
  root.addView(logView);
  root.addView(tv("\nVersi 1.0 • update berikutnya install menimpa, config tetap aman.",12,0xFF64748B,false));
  sv.addView(root); setContentView(sv);
  save.setOnClickListener(v->saveSetup());
  start.setOnClickListener(v->{saveSetup();
    int[][] jeda={{5,15},{15,30},{45,90},{120,240}}; String[] modes={"mix","follow","like"};
    Intent i=new Intent(this,BotService.class);
    i.putExtra("jedaMin",jeda[speed.getSelectedItemPosition()][0]);
    i.putExtra("jedaMax",jeda[speed.getSelectedItemPosition()][1]);
    i.putExtra("mode",modes[mode.getSelectedItemPosition()]);
    if(Build.VERSION.SDK_INT>=33) requestPermissions(new String[]{"android.permission.POST_NOTIFICATIONS"},1);
    startForegroundService(i); statusView.setText("Status: jalan di background");});
  stop.setOnClickListener(v->{stopService(new Intent(this,BotService.class));statusView.setText("Status: berhenti");});
  h.postDelayed(this::refreshLog,1000);
 }
 void saveSetup(){try{Python.getInstance().getModule("bot_bridge").callAttr("setup_config",
   getFilesDir().getAbsolutePath(),igCookie.getText().toString(),prToken.getText().toString(),igUser.getText().toString());
   Toast.makeText(this,"Setup tersimpan",Toast.LENGTH_SHORT).show();
  }catch(Exception e){Toast.makeText(this,"Gagal simpan: "+e.getMessage(),Toast.LENGTH_LONG).show();}}
 void refreshLog(){try{File f=new File(getFilesDir(),"bot.log");
   if(f.exists()){String s=new String(java.nio.file.Files.readAllBytes(f.toPath()),StandardCharsets.UTF_8);
    if(s.length()>6000)s=s.substring(s.length()-6000); logView.setText(s);}
  }catch(Exception ignored){}
  h.postDelayed(this::refreshLog,2000);}
}
