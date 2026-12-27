package id.cerminretak.prbot;
import android.app.Activity; import android.content.*; import android.graphics.Color;
import android.os.*; import android.text.InputType; import android.view.*; import android.widget.*;
import com.chaquo.python.*; import com.chaquo.python.android.AndroidPlatform;
import java.io.*; import java.nio.charset.StandardCharsets;
import org.json.JSONObject;
public class MainActivity extends Activity {
 EditText igCookie, prToken, igUser; TextView logView, statusView, dashView;
 Spinner speed, mode; Switch swBrutal, swTanpaLike, swManasin, swAutoWd;
 ProgressBar wdBar; Handler h=new Handler(Looper.getMainLooper());
 int dp(int v){return (int)(v*getResources().getDisplayMetrics().density);}
 TextView tv(String s,int size,int color,boolean bold){TextView t=new TextView(this);t.setText(s);t.setTextSize(size);t.setTextColor(color);if(bold)t.setTypeface(null,1);return t;}
 EditText field(String hint,boolean secret){EditText e=new EditText(this);e.setHint(hint);e.setHintTextColor(0xFF64748B);e.setTextColor(Color.WHITE);
  e.setBackgroundColor(0xFF111C30);e.setPadding(dp(14),dp(12),dp(14),dp(12));
  if(secret)e.setInputType(InputType.TYPE_CLASS_TEXT|InputType.TYPE_TEXT_VARIATION_PASSWORD);
  return e;}
 Button btn(String s,int bg){Button b=new Button(this);b.setText(s);b.setTextColor(Color.WHITE);b.setBackgroundColor(bg);return b;}
 Switch sw(String s,boolean on){Switch w=new Switch(this);w.setText(s);w.setTextColor(Color.WHITE);w.setChecked(on);return w;}
 protected void onCreate(Bundle b){super.onCreate(b);
  if(!Python.isStarted()) Python.start(new AndroidPlatform(this));
  ScrollView sv=new ScrollView(this); LinearLayout root=new LinearLayout(this);
  root.setOrientation(1); root.setPadding(dp(20),dp(24),dp(20),dp(24)); root.setBackgroundColor(0xFF0B1220);
  root.addView(tv("pr.social Bot",28,Color.WHITE,true));
  root.addView(tv("Dashboard • Setup • Log Live",14,0xFF94A3B8,false));
  statusView=tv("Status: berhenti",16,0xFF38BDF8,true); root.addView(statusView);
  root.addView(tv("\nDASHBOARD",13,0xFF38BDF8,true));
  dashView=tv("Memuat saldo…",15,Color.WHITE,false);
  dashView.setBackgroundColor(0xFF111C30); dashView.setPadding(dp(14),dp(12),dp(14),dp(12));
  root.addView(dashView);
  wdBar=new ProgressBar(this,null,android.R.attr.progressBarStyleHorizontal);
  wdBar.setMax(100); root.addView(wdBar);
  Button refresh=btn("↻ REFRESH DASHBOARD",0xFF1E3A5F); root.addView(refresh);
  root.addView(tv("\nSETUP SEKALI TEMPEL",13,0xFF38BDF8,true));
  igUser=field("Username IG (tanpa @)",false); root.addView(igUser);
  igCookie=field("Cookie IG (tersembunyi)",true); root.addView(igCookie);
  prToken=field("Token pr.social (tersembunyi)",true); root.addView(prToken);
  root.addView(tv("Boleh tempel gabungan cookie+token, otomatis dipecah. Kosongkan = pakai config lama.",12,0xFF94A3B8,false));
  Button save=btn("SIMPAN SETUP",0xFF2563EB); root.addView(save);
  root.addView(tv("\nKECEPATAN & MODE AKSI",13,0xFF38BDF8,true));
  speed=new Spinner(this); speed.setAdapter(new ArrayAdapter<>(this,android.R.layout.simple_spinner_dropdown_item,
    new String[]{"Kilat 5-15 detik","Brutal 15-30 detik","Cepat 45-90 detik","Aman 120-240 detik"})); root.addView(speed);
  mode=new Spinner(this); mode.setAdapter(new ArrayAdapter<>(this,android.R.layout.simple_spinner_dropdown_item,
    new String[]{"Mix","Follow only","Like only"})); root.addView(mode);
  swBrutal=sw("Brutal+Awet (budget 48/jam)",true); root.addView(swBrutal);
  swTanpaLike=sw("Tanpa like",false); root.addView(swTanpaLike);
  swManasin=sw("Manasin akun",true); root.addView(swManasin);
  swAutoWd=sw("Auto-WD (min $0.10)",true); root.addView(swAutoWd);
  LinearLayout row=new LinearLayout(this); row.setOrientation(0);
  Button start=btn("▶ START",0xFF16A34A); Button stop=btn("■ STOP",0xFFDC2626);
  row.addView(start,new LinearLayout.LayoutParams(0,-2,1)); row.addView(stop,new LinearLayout.LayoutParams(0,-2,1));
  root.addView(row);
  root.addView(tv("\nLOG LIVE",13,0xFF38BDF8,true));
  logView=tv("Belum ada log.",12,0xFFCBD5E1,false); logView.setBackgroundColor(0xFF020617); logView.setPadding(dp(12),dp(12),dp(12),dp(12));
  root.addView(logView);
  root.addView(tv("\nVersi 1.2 • update berikutnya install menimpa, config tetap aman.",12,0xFF64748B,false));
  sv.addView(root); setContentView(sv);
  save.setOnClickListener(v->{saveSetup(); refreshDash();});
  refresh.setOnClickListener(v->refreshDash());
  start.setOnClickListener(v->{
    String msg=saveSetup();
    if(msg.contains("kurang")){Toast.makeText(this,msg,Toast.LENGTH_LONG).show();return;}
    int[][] jeda={{5,15},{15,30},{45,90},{120,240}}; String[] modes={"mix","follow","like"};
    Intent i=new Intent(this,BotService.class);
    i.putExtra("jedaMin",jeda[speed.getSelectedItemPosition()][0]);
    i.putExtra("jedaMax",jeda[speed.getSelectedItemPosition()][1]);
    i.putExtra("mode",modes[mode.getSelectedItemPosition()]);
    i.putExtra("brutal",swBrutal.isChecked());
    i.putExtra("tanpaLike",swTanpaLike.isChecked());
    i.putExtra("manasin",swManasin.isChecked());
    i.putExtra("autoWd",swAutoWd.isChecked());
    if(Build.VERSION.SDK_INT>=33) requestPermissions(new String[]{"android.permission.POST_NOTIFICATIONS"},1);
    startForegroundService(i); statusView.setText("Status: jalan di background");});
  stop.setOnClickListener(v->{stopService(new Intent(this,BotService.class));statusView.setText("Status: berhenti");});
  h.postDelayed(this::refreshLog,1000);
  refreshDash();
 }
 String saveSetup(){try{String r=Python.getInstance().getModule("bot_bridge").callAttr("setup_config",
   getFilesDir().getAbsolutePath(),igCookie.getText().toString(),prToken.getText().toString(),igUser.getText().toString()).toString();
   Toast.makeText(this,r,Toast.LENGTH_LONG).show(); return r;
  }catch(Exception e){String r="Gagal simpan: "+e.getMessage();
   Toast.makeText(this,r,Toast.LENGTH_LONG).show(); return r;}}
 void refreshDash(){new Thread(()->{try{
   String s=Python.getInstance().getModule("bot_bridge").callAttr("dashboard_json",
     getFilesDir().getAbsolutePath()).toString();
   JSONObject o=new JSONObject(s);
   String bal=o.isNull("balance")?"-":String.format("$%.4f",o.getDouble("balance"));
   double pct=o.isNull("balance")?0:Math.min(100,o.getDouble("balance")/o.optDouble("wd_target",0.10)*100);
   String txt="Saldo: "+bal+"  (target WD $0.10)\n"
     +"Paid: "+num(o,"paid")+"   Review: "+num(o,"review")+"   Gagal: "+num(o,"gagal")+"\n"
     +"Total tugas: "+num(o,"total")+"   Sukses: "+num(o,"sukses_pct")+"%\n"
     +"Budget follow: "+str(o,"budget_follow")+"   like: "+str(o,"budget_like")+"\n"
     +"Freeze: "+o.optString("freeze","-")
     +(o.optJSONArray("missing")!=null&&o.optJSONArray("missing").length()>0
       ?"\n⚠ "+o.optJSONArray("missing").join(", ").replace("\"",""):"")
     +(o.optString("error","").isEmpty()?"":"\n⚠ "+o.optString("error"));
   h.post(()->{dashView.setText(txt); wdBar.setProgress((int)pct);});
  }catch(Exception e){h.post(()->dashView.setText("Dashboard gagal dimuat: "+e.getMessage()));}}).start();}
 String num(JSONObject o,String k){return o.isNull(k)?"-":String.valueOf(o.opt(k));}
 String str(JSONObject o,String k){return o.isNull(k)?"-":o.optString(k,"-");}
 void refreshLog(){try{File f=new File(getFilesDir(),"bot.log");
   if(f.exists()){String s=new String(java.nio.file.Files.readAllBytes(f.toPath()),StandardCharsets.UTF_8);
    if(s.length()>6000)s=s.substring(s.length()-6000); logView.setText(s);}
  }catch(Exception ignored){}
  h.postDelayed(this::refreshLog,2000);}
}
