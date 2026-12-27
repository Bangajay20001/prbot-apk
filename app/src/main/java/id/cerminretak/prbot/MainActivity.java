package id.cerminretak.prbot;
import android.app.*; import android.content.*; import android.graphics.Color;
import android.os.*; import android.text.InputType; import android.view.*; import android.widget.*;
import com.chaquo.python.*; import com.chaquo.python.android.AndroidPlatform;
import java.io.*; import java.nio.charset.StandardCharsets;
import org.json.*;
public class MainActivity extends Activity {
 EditText igCookie, prToken, igUser;
 TextView logView, statusView, dashView, freezeView, profileView, headerSub;
 Switch swBrutal, swTanpaLike, swManasin, swAutoWd;
 ProgressBar wdBar; Handler h=new Handler(Looper.getMainLooper());
 LinearLayout[] panels=new LinearLayout[4]; Button[] navBtns=new Button[4];
 Button[] speedBtns=new Button[4]; Button[] modeBtns=new Button[3];
 int speedIdx=1, modeIdx=0; boolean running=false, loadingSettings=false;
 String[] speedNames={"Kilat","Brutal","Cepat","Aman"};
 String[] modeNames={"Mix","Follow","Like"};
 int dp(int v){return (int)(v*getResources().getDisplayMetrics().density);}
 TextView tv(String s,int size,int color,boolean bold){TextView t=new TextView(this);t.setText(s);t.setTextSize(size);t.setTextColor(color);if(bold)t.setTypeface(null,1);return t;}
 EditText field(String hint,boolean secret){EditText e=new EditText(this);e.setHint(hint);e.setHintTextColor(0xFF64748B);e.setTextColor(Color.WHITE);
  e.setBackgroundColor(0xFF111C30);e.setPadding(dp(14),dp(12),dp(14),dp(12));
  if(secret)e.setInputType(InputType.TYPE_CLASS_TEXT|InputType.TYPE_TEXT_VARIATION_PASSWORD); return e;}
 Button btn(String s,int bg){Button b=new Button(this);b.setText(s);b.setTextColor(Color.WHITE);b.setBackgroundColor(bg);return b;}
 Switch sw(String s,boolean on){Switch w=new Switch(this);w.setText(s);w.setTextColor(Color.WHITE);w.setChecked(on);return w;}
 LinearLayout col(){LinearLayout l=new LinearLayout(this);l.setOrientation(1);return l;}
 void segRow(LinearLayout parent,Button[] btns,String[] names,View.OnClickListener[] ls){
  LinearLayout r=new LinearLayout(this);r.setOrientation(0);
  for(int i=0;i<names.length;i++){btns[i]=btn(names[i],0xFF1E293B);
   btns[i].setOnClickListener(ls[i]);
   r.addView(btns[i],new LinearLayout.LayoutParams(0,-2,1));}
  parent.addView(r);}
 void paintSeg(Button[] btns,int sel){for(int i=0;i<btns.length;i++)
  btns[i].setBackgroundColor(i==sel?0xFF7C3AED:0xFF1E293B);}
 String py(String fn,Object... args){try{return Python.getInstance().getModule("bot_bridge")
   .callAttr(fn,args).toString();}catch(Exception e){return "Gagal: "+e.getMessage();}}
 void toast(String s){Toast.makeText(this,s,Toast.LENGTH_LONG).show();}
 void bg(Runnable r){new Thread(r).start();}

 protected void onCreate(Bundle b){super.onCreate(b);
  if(!Python.isStarted()) Python.start(new AndroidPlatform(this));
  LinearLayout root=col(); root.setBackgroundColor(0xFF0B1220);
  LinearLayout head=col(); head.setPadding(dp(20),dp(20),dp(20),0);
  head.addView(tv("pr.social Bot",28,Color.WHITE,true));
  headerSub=tv("Dashboard • Setup • Log Live",14,0xFF94A3B8,false); head.addView(headerSub);
  statusView=tv("● BERHENTI",16,0xFF94A3B8,true); head.addView(statusView);
  root.addView(head);
  ScrollView sv=new ScrollView(this);
  LinearLayout body=col(); body.setPadding(dp(20),dp(8),dp(20),dp(20));
  for(int i=0;i<4;i++){panels[i]=col();body.addView(panels[i]);}
  sv.addView(body);
  root.addView(sv,new LinearLayout.LayoutParams(-1,0,1));
  LinearLayout nav=new LinearLayout(this);nav.setOrientation(0);
  nav.setBackgroundColor(0xFF111C30);nav.setPadding(dp(6),dp(6),dp(6),dp(6));
  String[] navNames={"⌂ Dashboard","☰ Log","👤 Profil","⚙ Setup"};
  for(int i=0;i<4;i++){navBtns[i]=btn(navNames[i],0xFF111C30);final int k=i;
   navBtns[i].setOnClickListener(v->showPanel(k));
   nav.addView(navBtns[i],new LinearLayout.LayoutParams(0,-2,1));}
  root.addView(nav); setContentView(root);

  LinearLayout d=panels[0];
  d.addView(tv("DASHBOARD",13,0xFF38BDF8,true));
  dashView=tv("Memuat saldo…",15,Color.WHITE,false);
  dashView.setBackgroundColor(0xFF111C30);dashView.setPadding(dp(14),dp(12),dp(14),dp(12));
  d.addView(dashView);
  wdBar=new ProgressBar(this,null,android.R.attr.progressBarStyleHorizontal);wdBar.setMax(100);d.addView(wdBar);
  Button refresh=btn("↻ REFRESH DASHBOARD",0xFF1E3A5F);d.addView(refresh);
  refresh.setOnClickListener(v->{refreshDash();toast("Dashboard dimuat ulang");});
  d.addView(tv("\nMODE AKSI",13,0xFF38BDF8,true));
  segRow(d,modeBtns,modeNames,new View.OnClickListener[]{
   v->{modeIdx=0;paintSeg(modeBtns,0);saveSettings();},
   v->{modeIdx=1;paintSeg(modeBtns,1);saveSettings();},
   v->{modeIdx=2;paintSeg(modeBtns,2);saveSettings();}});
  swBrutal=sw("Brutal+Awet (budget 48/jam)",true);d.addView(swBrutal);
  swTanpaLike=sw("Tanpa like",false);d.addView(swTanpaLike);
  LinearLayout row1=new LinearLayout(this);row1.setOrientation(0);
  Button start1=btn("▶ START BOT",0xFF16A34A);Button stop1=btn("■ STOP BOT",0xFFDC2626);
  row1.addView(start1,new LinearLayout.LayoutParams(0,-2,1));
  row1.addView(stop1,new LinearLayout.LayoutParams(0,-2,1));d.addView(row1);
  start1.setOnClickListener(v->startBot());stop1.setOnClickListener(v->stopBot());

  LinearLayout lg=panels[1];
  lg.addView(tv("LOG LIVE",13,0xFF38BDF8,true));
  logView=tv("Belum ada log.",12,0xFFCBD5E1,false);
  logView.setBackgroundColor(0xFF020617);logView.setPadding(dp(12),dp(12),dp(12),dp(12));
  lg.addView(logView);
  freezeView=tv("Freeze tracker: memuat…",14,Color.WHITE,false);
  freezeView.setBackgroundColor(0xFF111C30);freezeView.setPadding(dp(14),dp(12),dp(14),dp(12));
  lg.addView(freezeView);
  LinearLayout row2=new LinearLayout(this);row2.setOrientation(0);
  Button start2=btn("▶ START BOT",0xFF16A34A);Button stop2=btn("■ STOP BOT",0xFFDC2626);
  row2.addView(start2,new LinearLayout.LayoutParams(0,-2,1));
  row2.addView(stop2,new LinearLayout.LayoutParams(0,-2,1));lg.addView(row2);
  start2.setOnClickListener(v->startBot());stop2.setOnClickListener(v->stopBot());
  Button wd=btn("Withdraw Sekarang",0xFF334155);lg.addView(wd);
  wd.setOnClickListener(v->{toast("Cek saldo + withdraw…");
   bg(()->{String r=py("withdraw_now",getFilesDir().getAbsolutePath());
    h.post(()->{toast(r);refreshDash();});});});

  LinearLayout pf=panels[2];
  pf.addView(tv("PROFIL AKUN TUMBAL",13,0xFF38BDF8,true));
  pf.addView(tv("Jalan bergantian, jangan barengan (cookie sama = sesi mati).",12,0xFF94A3B8,false));
  profileView=tv("Memuat profil…",15,Color.WHITE,false);
  profileView.setBackgroundColor(0xFF111C30);profileView.setPadding(dp(14),dp(12),dp(14),dp(12));
  pf.addView(profileView);
  Button addP=btn("+ Tambah Profil",0xFF334155);pf.addView(addP);
  addP.setOnClickListener(v->{
   EditText in=field("Nama profil baru (mis. tumbak2)",false);
   new AlertDialog.Builder(this).setTitle("Tambah Profil").setView(in)
    .setPositiveButton("Tambah",(dlg,w)->{String r=py("add_profile",
      getFilesDir().getAbsolutePath(),in.getText().toString());
      toast(r);refreshProfiles();refreshDash();showPanel(3);})
    .setNegativeButton("Batal",null).show();});
  Button resetS=btn("Reset tanda SUSPEND (sesudah appeal berhasil)",0xFF7F1D1D);pf.addView(resetS);
  resetS.setOnClickListener(v->{toast(py("reset_suspend",getFilesDir().getAbsolutePath()));
   refreshProfiles();refreshDash();});

  LinearLayout st=panels[3];
  st.addView(tv("SETUP SEKALI TEMPEL",13,0xFF38BDF8,true));
  st.addView(tv("Tersimpan privat di HP ini. Boleh tempel gabungan cookie+token, otomatis dipecah. Kosongkan = pakai config lama.",12,0xFF94A3B8,false));
  igUser=field("Username IG (tanpa @)",false);st.addView(igUser);
  igCookie=field("Cookie IG (tersembunyi)",true);st.addView(igCookie);
  prToken=field("Token pr.social (tersembunyi)",true);st.addView(prToken);
  st.addView(tv("\nKECEPATAN",13,0xFF38BDF8,true));
  segRow(st,speedBtns,speedNames,new View.OnClickListener[]{
   v->{speedIdx=0;paintSeg(speedBtns,0);saveSettings();toast("Kilat 5-15 detik");},
   v->{speedIdx=1;paintSeg(speedBtns,1);saveSettings();toast("Brutal 15-30 detik");},
   v->{speedIdx=2;paintSeg(speedBtns,2);saveSettings();toast("Cepat 45-90 detik");},
   v->{speedIdx=3;paintSeg(speedBtns,3);saveSettings();toast("Aman 120-240 detik");}});
  swAutoWd=sw("Auto Withdraw (USDT BEP20, min $0.10)",true);st.addView(swAutoWd);
  swManasin=sw("Manasin akun (feed ringan tiap 25 tugas)",true);st.addView(swManasin);
  Button save=btn("SIMPAN & CEK SESI",0xFF16A34A);st.addView(save);
  save.setOnClickListener(v->{String r=saveSetup();toast(r);
   if(!r.contains("kurang")){toast("Cek sesi…");
    bg(()->{String c=py("check_session",getFilesDir().getAbsolutePath());
     h.post(()->{toast(c);refreshDash();refreshProfiles();});});}
   else refreshDash();});
  st.addView(tv("\nVersi 1.3 • update berikutnya install menimpa, config tetap aman.",12,0xFF64748B,false));

  CompoundButton.OnCheckedChangeListener tog=(v,on)->{if(!loadingSettings)saveSettings();};
  swBrutal.setOnCheckedChangeListener(tog);swTanpaLike.setOnCheckedChangeListener(tog);
  swManasin.setOnCheckedChangeListener(tog);swAutoWd.setOnCheckedChangeListener(tog);
  showPanel(0);loadSettings();refreshDash();refreshProfiles();
  h.postDelayed(this::refreshLog,1000);
 }
 void showPanel(int k){for(int i=0;i<4;i++){panels[i].setVisibility(i==k?View.VISIBLE:View.GONE);
   navBtns[i].setTextColor(i==k?0xFF34D399:0xFF94A3B8);}
  if(k==2)refreshProfiles(); if(k==0)refreshDash();}
 void loadSettings(){bg(()->{try{JSONObject o=new JSONObject(
   py("settings_json",getFilesDir().getAbsolutePath()));
  h.post(()->{loadingSettings=true;
   swBrutal.setChecked(o.optBoolean("brutal",true));
   swTanpaLike.setChecked(o.optBoolean("tanpa_like",false));
   swManasin.setChecked(o.optBoolean("manasin",true));
   swAutoWd.setChecked(o.optBoolean("auto_wd",true));
   String m=o.optString("mode","mix");
   modeIdx=m.equals("follow")?1:m.equals("like")?2:0;paintSeg(modeBtns,modeIdx);
   speedIdx=Math.max(0,Math.min(3,o.optInt("speed",1)));paintSeg(speedBtns,speedIdx);
   loadingSettings=false;});}catch(Exception ignored){}});}
 void saveSettings(){String[] modes={"mix","follow","like"};
  bg(()->py("save_settings",getFilesDir().getAbsolutePath(),swBrutal.isChecked(),
   swTanpaLike.isChecked(),swManasin.isChecked(),swAutoWd.isChecked(),
   modes[modeIdx],speedIdx));}
 String saveSetup(){String r=py("setup_config",getFilesDir().getAbsolutePath(),
   igCookie.getText().toString(),prToken.getText().toString(),igUser.getText().toString());
  igCookie.setText("");prToken.setText("");return r;}
 void startBot(){if(running){toast("Bot sudah jalan, jangan dobel");return;}
  String msg=saveSetup();
  if(msg.contains("kurang")||msg.startsWith("Gagal")){toast(msg);showPanel(3);return;}
  saveSettings();
  int[][] jeda={{5,15},{15,30},{45,90},{120,240}};String[] modes={"mix","follow","like"};
  Intent i=new Intent(this,BotService.class);
  i.putExtra("jedaMin",jeda[speedIdx][0]);i.putExtra("jedaMax",jeda[speedIdx][1]);
  i.putExtra("mode",modes[modeIdx]);i.putExtra("brutal",swBrutal.isChecked());
  i.putExtra("tanpaLike",swTanpaLike.isChecked());i.putExtra("manasin",swManasin.isChecked());
  i.putExtra("autoWd",swAutoWd.isChecked());
  if(Build.VERSION.SDK_INT>=33)requestPermissions(new String[]{"android.permission.POST_NOTIFICATIONS"},1);
  startForegroundService(i);running=true;
  statusView.setText("● JALAN");statusView.setTextColor(0xFF34D399);
  toast("Bot jalan di background");showPanel(1);}
 void stopBot(){String r=py("request_stop",getFilesDir().getAbsolutePath());
  stopService(new Intent(this,BotService.class));running=false;
  statusView.setText("● BERHENTI");statusView.setTextColor(0xFF94A3B8);toast(r);}
 void refreshProfiles(){bg(()->{try{JSONObject o=new JSONObject(
   py("profiles_json",getFilesDir().getAbsolutePath()));
  JSONArray arr=o.optJSONArray("profiles");StringBuilder sb=new StringBuilder();
  for(int i=0;i<arr.length();i++){JSONObject p=arr.getJSONObject(i);
   sb.append(p.optBoolean("active")?"▶ ":"  ").append(p.optString("name"))
     .append(p.optString("username").isEmpty()?"":"  @"+p.optString("username"))
     .append("  [").append(p.optString("status")).append("]")
     .append(p.optBoolean("active")?"  <- aktif":"").append("\n");}
  h.post(()->{profileView.setText(sb.toString());
   LinearLayout pf=panels[2];
   for(int i=pf.getChildCount()-1;i>=0;i--)
    if("switchbtn".equals(pf.getChildAt(i).getTag()))pf.removeViewAt(i);
   try{for(int i=0;i<arr.length();i++){JSONObject p=arr.getJSONObject(i);
    if(p.optBoolean("active"))continue;
    Button b=btn("Pindah ke "+p.optString("name")+" ["+p.optString("status")+"]",0xFF1E3A5F);
    b.setTag("switchbtn");final String nm=p.optString("name");
    b.setOnClickListener(v->{if(running){toast("STOP bot dulu sebelum pindah profil");return;}
     toast(py("switch_profile_bridge",getFilesDir().getAbsolutePath(),nm));
     refreshProfiles();refreshDash();loadSettings();});
    pf.addView(b);}}catch(Exception ignored){}});}catch(Exception e){
  h.post(()->profileView.setText("Profil gagal dimuat: "+e.getMessage()));}});}
 void refreshDash(){bg(()->{try{
   JSONObject o=new JSONObject(py("dashboard_json",getFilesDir().getAbsolutePath()));
   String bal=o.isNull("balance")?"-":String.format("$%.4f",o.getDouble("balance"));
   double pct=o.isNull("balance")?0:Math.min(100,o.getDouble("balance")/o.optDouble("wd_target",0.10)*100);
   String txt="Saldo: "+bal+"  (target WD $0.10 USDT BEP20)\n"
    +"Total earned: "+money(o,"total_earned")+"  •  beku "+money(o,"freeze_beku")
    +"  •  siap WD "+money(o,"freeze_siap")+"\n"
    +"Paid: "+num(o,"paid")+"   Review: "+num(o,"review")+"   Gagal: "+num(o,"gagal")+"\n"
    +"Total tugas: "+num(o,"total")+"   Sukses: "+num(o,"sukses_pct")+"%\n"
    +"Budget follow: "+str(o,"budget_follow")+"/jam   like: "+str(o,"budget_like")+"/jam\n"
    +"Auto-WD: "+(o.optBoolean("auto_wd")?"ON":"OFF")+" — "+o.optString("wd_status","")+"\n"
    +"Sesi IG: "+o.optString("session","-")
    +(o.optBoolean("suspended")?"\n⚠ AKUN IG SUSPEND — pindah profil sehat":"")
    +(o.optJSONArray("missing")!=null&&o.optJSONArray("missing").length()>0
      ?"\n⚠ "+o.optJSONArray("missing").join(", ").replace("\"",""):"")
    +(o.optString("error","").isEmpty()?"":"\n⚠ "+o.optString("error"));
   String frz="Freeze tracker (24–48 jam, estimasi ledger)\nBeku: "+money(o,"freeze_beku")
    +"\nSiap WD: "+money(o,"freeze_siap")+"\nBerikutnya cair: "+o.optString("freeze_next","-");
   String sub=(o.optString("pr_username").isEmpty()?"":o.optString("pr_username")+" · ")
    +"profil "+o.optString("profile","utama")
    +(o.optString("username").isEmpty()?"":" · @"+o.optString("username"));
   h.post(()->{dashView.setText(txt);wdBar.setProgress((int)pct);
    freezeView.setText(frz);headerSub.setText(sub);});
  }catch(Exception e){h.post(()->dashView.setText("Dashboard gagal dimuat: "+e.getMessage()));}});}
 String num(JSONObject o,String k){return o.isNull(k)?"-":String.valueOf(o.opt(k));}
 String str(JSONObject o,String k){return o.isNull(k)?"-":o.optString(k,"-");}
 String money(JSONObject o,String k){return o.isNull(k)?"-":String.format("$%.4f",o.optDouble(k));}
 void refreshLog(){try{File f=new File(getFilesDir(),"bot.log");
   if(f.exists()){String s=new String(java.nio.file.Files.readAllBytes(f.toPath()),StandardCharsets.UTF_8);
    if(s.length()>6000)s=s.substring(s.length()-6000);logView.setText(s);}
  }catch(Exception ignored){}
  h.postDelayed(this::refreshLog,2000);}
}
