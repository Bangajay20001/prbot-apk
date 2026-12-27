package id.cerminretak.prbot;
import android.app.*; import android.content.*; import android.graphics.Color;
import android.os.*; import android.text.InputType; import android.view.*; import android.widget.*;
import com.chaquo.python.*; import com.chaquo.python.android.AndroidPlatform;
import java.io.*; import java.nio.charset.StandardCharsets;
import org.json.*;
public class MainActivity extends Activity {
 EditText igCookie, prToken, igUser;
 TextView statusView, dashView, freezeView, profileView, headerSub;
 Switch swBrutal, swTanpaLike, swManasin, swAutoWd, swPrOn, swIgOn; TextView prView, igView;
 ProgressBar wdBar; Handler h=new Handler(Looper.getMainLooper());
 LinearLayout[] panels=new LinearLayout[4]; Button[] navBtns=new Button[4];
 Button[] speedBtns=new Button[4]; Button[] modeBtns=new Button[3];
 int speedIdx=1, modeIdx=0, curPanel=0, logFilter=0; ScrollView scrollView; EditText logSearch; String logQuery=""; LinearLayout logCards; TextView logSummary; Button[] logFilterBtns=new Button[3]; java.util.List<String[]> logEntries=new java.util.ArrayList<>(); boolean running=false, loadingSettings=false, dashBusy=false; long lastDash=0,lastLogLen=-1; TextView step1Status,step2Status; TextView[] statCards=new TextView[4]; TextView[] statCardsDash=new TextView[4];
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

 LinearLayout statRow(TextView[] cards){
  LinearLayout r=new LinearLayout(this);r.setOrientation(0);
  String[] labels={"PAID\n(total)","REVIEW","TOTAL\nTUGAS","HARI INI"};
  int[] cols={0xFF0C2A1E,0xFF2A2410,0xFF0F2A44,0xFF2A1030};
  for(int i=0;i<4;i++){cards[i]=tv(labels[i]+"\n-",13,Color.WHITE,true);
   cards[i].setGravity(17);cards[i].setBackgroundColor(cols[i]);
   cards[i].setPadding(dp(4),dp(10),dp(4),dp(10));
   LinearLayout.LayoutParams lp=new LinearLayout.LayoutParams(0,-2,1);
   lp.setMargins(dp(2),dp(4),dp(2),dp(4));r.addView(cards[i],lp);}
  return r;}
 void paintStatCards(JSONObject o){
  String[] labels={"PAID\n(total)","REVIEW","TOTAL\nTUGAS","HARI INI"};
  String[] keys={"paid","review","total","hari_ini"};
  for(int i=0;i<4;i++){String v=labels[i]+"\n"+num(o,keys[i]);
   if(statCards[i]!=null)statCards[i].setText(v);
   if(statCardsDash[i]!=null)statCardsDash[i].setText(v);}}
 String py(String fn,Object... args){try{if(!Python.isStarted())Python.start(new AndroidPlatform(this));
   return Python.getInstance().getModule("bot_bridge")
   .callAttr(fn,args).toString();}catch(Exception e){return "Gagal: "+e.getMessage();}}
 void toast(String s){Toast.makeText(this,s,Toast.LENGTH_LONG).show();}
 void bg(Runnable r){new Thread(r).start();}

 protected void onCreate(Bundle b){super.onCreate(b);
  // v1.4: Python TIDAK start di UI thread (penyebab freeze/berat)
  LinearLayout root=col(); root.setBackgroundColor(0xFF0B1220);
  LinearLayout head=col(); head.setPadding(dp(20),dp(20),dp(20),0);
  head.addView(tv("pr.social Bot",28,Color.WHITE,true));
  headerSub=tv("Dashboard • Setup • Log Live",14,0xFF94A3B8,false); head.addView(headerSub);
  statusView=tv("● BERHENTI",16,0xFF94A3B8,true); head.addView(statusView);
  root.addView(head);
  ScrollView sv=new ScrollView(this);scrollView=sv;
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
  d.addView(tv("SPACE PR.SOCIAL",13,0xFF38BDF8,true));
  prView=tv("Memuat saldo…",15,Color.WHITE,false);
  prView.setBackgroundColor(0xFF0F2A44);prView.setPadding(dp(14),dp(12),dp(14),dp(12));
  d.addView(prView);
  d.addView(statRow(statCardsDash));
  swPrOn=sw("Token pr.social AKTIF",true);d.addView(swPrOn);
  d.addView(tv("\nSPACE INSTAGRAM",13,0xFFF472B6,true));
  igView=tv("Memuat sesi IG…",15,Color.WHITE,false);
  igView.setBackgroundColor(0xFF2A1030);igView.setPadding(dp(14),dp(12),dp(14),dp(12));
  d.addView(igView);
  swIgOn=sw("Cookie IG AKTIF",true);d.addView(swIgOn);
  dashView=prView;
  wdBar=new ProgressBar(this,null,android.R.attr.progressBarStyleHorizontal);wdBar.setMax(100);d.addView(wdBar);
  Button refresh=btn("↻ REFRESH DASHBOARD",0xFF1E3A5F);d.addView(refresh);
  refresh.setOnClickListener(v->{toast("Memuat dashboard…");refreshDash(true);});
  d.addView(tv("\n⚙ MODE & KECEPATAN (semua di sini)",15,0xFF34D399,true));
  d.addView(tv("Kecepatan",13,0xFF38BDF8,true));
  segRow(d,speedBtns,new String[]{"Kilat\n5-15s","Brutal\n15-30s","Cepat\n45-90s","Aman\n120-240s"},new View.OnClickListener[]{
   v->{speedIdx=0;paintSeg(speedBtns,0);saveSettings();toast("Kilat 5-15 detik");},
   v->{speedIdx=1;paintSeg(speedBtns,1);saveSettings();toast("Brutal 15-30 detik");},
   v->{speedIdx=2;paintSeg(speedBtns,2);saveSettings();toast("Cepat 45-90 detik");},
   v->{speedIdx=3;paintSeg(speedBtns,3);saveSettings();toast("Aman 120-240 detik");}});
  d.addView(tv("Mode aksi",13,0xFF38BDF8,true));
  segRow(d,modeBtns,new String[]{"Mix","Follow only","Like only"},new View.OnClickListener[]{
   v->{modeIdx=0;paintSeg(modeBtns,0);saveSettings();toast("Mode Mix");},
   v->{modeIdx=1;paintSeg(modeBtns,1);saveSettings();toast("Mode Follow only");},
   v->{modeIdx=2;paintSeg(modeBtns,2);saveSettings();toast("Mode Like only");}});
  swBrutal=sw("Brutal+Awet (budget follow 48/jam, like 60/jam)",true);d.addView(swBrutal);
  swTanpaLike=sw("Tanpa like",false);d.addView(swTanpaLike);
  swManasin=sw("Manasin akun (feed ringan tiap 25 tugas)",true);d.addView(swManasin);
  swAutoWd=sw("Auto-WD (USDT BEP20, min $0.10)",true);d.addView(swAutoWd);
  LinearLayout row1=new LinearLayout(this);row1.setOrientation(0);
  Button start1=btn("▶ START BOT",0xFF16A34A);Button stop1=btn("■ STOP BOT",0xFFDC2626);
  row1.addView(start1,new LinearLayout.LayoutParams(0,-2,1));
  row1.addView(stop1,new LinearLayout.LayoutParams(0,-2,1));d.addView(row1);
  start1.setOnClickListener(v->startBot());stop1.setOnClickListener(v->stopBot());
  Button wd1=btn("Withdraw Sekarang (konfirmasi dulu)",0xFF334155);d.addView(wd1);
  wd1.setOnClickListener(v->confirmWithdraw());
  Button batt=btn("Izinkan jalan di background (battery)",0xFF1E3A5F);d.addView(batt);
  batt.setOnClickListener(v->{try{Intent bi=new Intent(android.provider.Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS,
    android.net.Uri.parse("package:"+getPackageName()));startActivity(bi);}
   catch(Exception e){toast("Buka Pengaturan > Baterai > pr.social Bot > Tidak dibatasi");}});

  LinearLayout lg=panels[1];
  lg.addView(tv("Aktivitas Bot",22,Color.WHITE,true));
  lg.addView(tv("Terbaru di atas • ketuk filter buat saring",12,0xFF94A3B8,false));
  lg.addView(statRow(statCards));
  logSummary=tv("Belum ada aktivitas",13,Color.WHITE,true);
  logSummary.setBackgroundColor(0xFF111C30);logSummary.setPadding(dp(14),dp(12),dp(14),dp(12));
  lg.addView(logSummary);
  segRow(lg,logFilterBtns,new String[]{"Semua","✓ Sukses","✕ Gagal"},new View.OnClickListener[]{
   v->{logFilter=0;paintSeg(logFilterBtns,0);renderLogCards();},
   v->{logFilter=1;paintSeg(logFilterBtns,1);renderLogCards();},
   v->{logFilter=2;paintSeg(logFilterBtns,2);renderLogCards();}});
  paintSeg(logFilterBtns,0);
  logCards=col();lg.addView(logCards);
  freezeView=tv("Freeze tracker: memuat…",14,Color.WHITE,false);
  freezeView.setBackgroundColor(0xFF111C30);freezeView.setPadding(dp(14),dp(12),dp(14),dp(12));
  lg.addView(freezeView);
  LinearLayout row2=new LinearLayout(this);row2.setOrientation(0);
  Button start2=btn("▶ START BOT",0xFF16A34A);Button stop2=btn("■ STOP BOT",0xFFDC2626);
  row2.addView(start2,new LinearLayout.LayoutParams(0,-2,1));
  row2.addView(stop2,new LinearLayout.LayoutParams(0,-2,1));lg.addView(row2);
  start2.setOnClickListener(v->startBot());stop2.setOnClickListener(v->stopBot());
  Button wd=btn("Withdraw Sekarang (konfirmasi dulu)",0xFF334155);lg.addView(wd);
  wd.setOnClickListener(v->confirmWithdraw());
  logSearch=field("Cari di log (mis. follow / gagal / nama akun)",false);lg.addView(logSearch);
  LinearLayout logTools=new LinearLayout(this);logTools.setOrientation(0);
  Button ls=btn("Cari",0xFF1E3A5F);Button lc=btn("Salin log",0xFF334155);Button lx=btn("Bersihkan log",0xFF7F1D1D);
  logTools.addView(ls,new LinearLayout.LayoutParams(0,-2,1));
  logTools.addView(lc,new LinearLayout.LayoutParams(0,-2,1));
  logTools.addView(lx,new LinearLayout.LayoutParams(0,-2,1));lg.addView(logTools);
  ls.setOnClickListener(v->{logQuery=logSearch.getText().toString().toLowerCase();renderLogCards();});
  lc.setOnClickListener(v->{StringBuilder sb=new StringBuilder();
   for(String[] e:logEntries)sb.append("[").append(e[0]).append("] ").append(e[1]).append("\n");
   ClipboardManager cm=(ClipboardManager)getSystemService(CLIPBOARD_SERVICE);
   cm.setPrimaryClip(ClipData.newPlainText("log prbot",sb.toString()));
   toast("Log disalin ("+logEntries.size()+" baris)");});
  lx.setOnClickListener(v->new AlertDialog.Builder(this).setTitle("Bersihkan log?")
   .setMessage("Log aktivitas di HP ini dihapus. Saldo/tugas di server tidak berubah.")
   .setPositiveButton("Hapus",(dlg,w)->{try{new FileWriter(new File(getFilesDir(),"bot.log")).close();
     logEntries.clear();lastLogLen=0;renderLogCards();toast("Log dibersihkan");}catch(Exception e){toast("Gagal: "+e.getMessage());}})
   .setNegativeButton("Batal",null).show());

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
    .setPositiveButton("Tambah",(dlg,w)->{String nm=in.getText().toString();
      bg(()->{String r=py("add_profile",getFilesDir().getAbsolutePath(),nm);
       h.post(()->{toast(r);refreshProfiles();});});})
    .setNegativeButton("Batal",null).show();});
  Button resetS=btn("Reset tanda SUSPEND (sesudah appeal berhasil)",0xFF7F1D1D);pf.addView(resetS);
  resetS.setOnClickListener(v->bg(()->{String r=py("reset_suspend",getFilesDir().getAbsolutePath(),"");
   h.post(()->{toast(r);refreshProfiles();refreshDash(true);});}));

  LinearLayout st=panels[3];
  st.addView(tv("SETUP 2 LANGKAH TERPISAH",13,0xFF38BDF8,true));
  st.addView(tv("Tersimpan privat di HP ini. Kosongkan kolom = pakai config lama.",12,0xFF94A3B8,false));
  st.addView(tv("\nLANGKAH 1 — TOKEN PR.SOCIAL DULU",14,0xFF34D399,true));
  prToken=field("Token pr.social saja (tersembunyi)",true);st.addView(prToken);
  Button eye1=btn("👁 Intip / sembunyikan token",0xFF334155);st.addView(eye1);
  eye1.setOnClickListener(v->toggleEye(prToken));
  Button savePr=btn("SIMPAN TOKEN PR.SOCIAL",0xFF2563EB);st.addView(savePr);
  step1Status=tv("Belum disimpan di sesi ini",12,0xFF94A3B8,false);st.addView(step1Status);
  savePr.setOnClickListener(v->{step1Status.setText("Menyimpan token…");
   String tok=prToken.getText().toString();prToken.setText("");
   bg(()->{String r=py("setup_pr",getFilesDir().getAbsolutePath(),tok);
    h.post(()->{step1Status.setText(r);toast(r);refreshDash(true);});});});
  st.addView(tv("\nLANGKAH 2 — COOKIE INSTAGRAM",14,0xFF34D399,true));
  igUser=field("Username IG (tanpa @)",false);st.addView(igUser);
  igCookie=field("Cookie IG saja (tersembunyi)",true);st.addView(igCookie);
  Button eye2=btn("👁 Intip / sembunyikan cookie",0xFF334155);st.addView(eye2);
  eye2.setOnClickListener(v->toggleEye(igCookie));
  Button saveIg=btn("SIMPAN COOKIE IG",0xFF7C3AED);st.addView(saveIg);
  step2Status=tv("Belum disimpan di sesi ini",12,0xFF94A3B8,false);st.addView(step2Status);
  saveIg.setOnClickListener(v->{step2Status.setText("Menyimpan cookie…");
   String ck=igCookie.getText().toString(),us=igUser.getText().toString();igCookie.setText("");
   bg(()->{String r=py("setup_ig",getFilesDir().getAbsolutePath(),ck,us);
    h.post(()->{step2Status.setText(r);toast(r);refreshDash(true);});});});
  st.addView(tv("\nMode & kecepatan ada di Dashboard (semua mode di satu tempat).",12,0xFF94A3B8,false));
  Button save=btn("CEK SESI (sesudah langkah 1+2)",0xFF16A34A);st.addView(save);
  save.setOnClickListener(v->{toast("Cek sesi…");
   bg(()->{String c=py("check_session",getFilesDir().getAbsolutePath());
    h.post(()->{toast(c);refreshDash(true);refreshProfiles();});});});
  st.addView(tv("\nVersi 1.7 audit fix semua tombol • mode di Dashboard • update install menimpa, config tetap aman.",12,0xFF64748B,false));

  CompoundButton.OnCheckedChangeListener tog=(v,on)->{if(!loadingSettings)saveSettings();};
  swBrutal.setOnCheckedChangeListener(tog);swTanpaLike.setOnCheckedChangeListener(tog);
  swManasin.setOnCheckedChangeListener(tog);swAutoWd.setOnCheckedChangeListener(tog);
  CompoundButton.OnCheckedChangeListener tog2=(v,on)->{if(loadingSettings)return;
   saveSettings();toast((v==swPrOn?"Token pr.social ":"Cookie IG ")+(on?"DIAKTIFKAN":"DINONAKTIFKAN (tidak dihapus)"));};
  swPrOn.setOnCheckedChangeListener(tog2);swIgOn.setOnCheckedChangeListener(tog2);
  showPanel(0);loadDashCache();bg(()->{py("settings_json",getFilesDir().getAbsolutePath());});loadSettings();refreshDash(false);h.postDelayed(this::refreshProfiles,1500);
  h.postDelayed(this::refreshLog,1000);
 }
 void showPanel(int k){curPanel=k;for(int i=0;i<4;i++){panels[i].setVisibility(i==k?View.VISIBLE:View.GONE);
   navBtns[i].setTextColor(i==k?0xFF34D399:0xFF94A3B8);}
  if(scrollView!=null)scrollView.post(()->scrollView.scrollTo(0,0));
  syncRunning();
  if(k==2)refreshProfiles(); if(k==0)refreshDash(false); if(k==1)refreshLogNow();}
 void toggleEye(EditText e){boolean hidden=(e.getInputType()&InputType.TYPE_TEXT_VARIATION_PASSWORD)!=0;
  e.setInputType(InputType.TYPE_CLASS_TEXT|(hidden?InputType.TYPE_TEXT_VARIATION_VISIBLE_PASSWORD:InputType.TYPE_TEXT_VARIATION_PASSWORD));
  e.setSelection(e.getText().length());}
 void syncRunning(){running=BotService.isRunning();
  statusView.setText(running?"● JALAN":"● BERHENTI");
  statusView.setTextColor(running?0xFF34D399:0xFF94A3B8);}
 protected void onResume(){super.onResume();syncRunning();}
 protected void onSaveInstanceState(Bundle out){super.onSaveInstanceState(out);out.putInt("panel",curPanel);}
 void confirmWithdraw(){toast("Cek metode withdraw…");
  bg(()->{try{JSONObject o=new JSONObject(py("withdraw_info",getFilesDir().getAbsolutePath()));
   String msg="Metode: "+o.optString("method")+"\nAlamat: "+o.optString("address")
    +"\nAmbang: $"+o.optDouble("threshold")+"\nAuto-WD: "+(o.optBoolean("auto_wd")?"ON":"OFF (manual ini tidak menyalakannya permanen)")
    +"\n\nKirim withdraw sekarang kalau saldo cukup?";
   h.post(()->new AlertDialog.Builder(this).setTitle("Konfirmasi Withdraw").setMessage(msg)
    .setPositiveButton("Kirim",(dlg,w)->bg(()->{String r=py("withdraw_now",getFilesDir().getAbsolutePath());
      h.post(()->{toast(r);refreshDash(true);});}))
    .setNegativeButton("Batal",null).show());
  }catch(Exception e){h.post(()->toast("Gagal cek withdraw: "+e.getMessage()));}});}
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
   swPrOn.setChecked(o.optBoolean("pr_enabled",true));
   swIgOn.setChecked(o.optBoolean("ig_enabled",true));
   if(igUser.getText().toString().isEmpty())igUser.setText(o.optString("username",""));
   step1Status.setText(o.optBoolean("has_token")?"✓ Token pr.social tersimpan (profil "+o.optString("profile","utama")+")":"✗ Token pr.social belum diisi");
   step2Status.setText(o.optBoolean("has_cookie")?"✓ Cookie IG tersimpan":"✗ Cookie IG belum diisi");
   loadingSettings=false;});}catch(Exception ignored){}});}
 void saveSettings(){String[] modes={"mix","follow","like"};
  boolean b=swBrutal.isChecked(),t=swTanpaLike.isChecked(),m=swManasin.isChecked(),
   a=swAutoWd.isChecked(),pr=swPrOn.isChecked(),ig=swIgOn.isChecked();
  String mode=modes[modeIdx];int sp=speedIdx;
  bg(()->py("save_settings",getFilesDir().getAbsolutePath(),b,t,m,a,mode,sp,pr,ig));}
 String saveSetup(){String r=py("setup_config",getFilesDir().getAbsolutePath(),
   igCookie.getText().toString(),prToken.getText().toString(),igUser.getText().toString());
  igCookie.setText("");prToken.setText("");return r;}
 void startBot(){syncRunning();if(running){toast("Bot sudah jalan, jangan dobel");return;}
  toast("Menyiapkan bot…");
  bg(()->{String msg=py("validate_config",getFilesDir().getAbsolutePath());
   String miss="";try{JSONArray a=new JSONObject(msg).optJSONArray("missing");
    if(a!=null&&a.length()>0)miss=a.join("; ").replace("\"","");}catch(Exception e){miss=msg;}
   final String missF=miss;
   h.post(()->{if(!missF.isEmpty()){
     toast("Belum bisa START: "+missF);statusView.setText("● BERHENTI — "+missF);
     showPanel(missF.contains("NONAKTIF")?0:3);return;}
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
    toast("Bot jalan di background");showPanel(1);});});}
 void stopBot(){if(!BotService.isRunning()){syncRunning();toast("Bot memang sedang berhenti");return;}
  statusView.setText("● BERHENTI… (menunggu tugas aktif dibatalkan bersih)");
  statusView.setTextColor(0xFFFBBF24);toast("STOP diminta, tunggu konfirmasi…");
  bg(()->{String r=py("request_stop",getFilesDir().getAbsolutePath());
   for(int i=0;i<60&&BotService.isRunning();i++){try{Thread.sleep(1000);}catch(Exception ignored){}}
   h.post(()->{syncRunning();
    toast(BotService.isRunning()?"Bot masih menyelesaikan tugas aktif, jangan START dobel":"Bot BERHENTI bersih ✓");});});}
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
    final String nm=p.optString("name");
    Button b=btn("Pindah ke "+nm+" ["+p.optString("status")+"]",0xFF1E3A5F);
    b.setTag("switchbtn");
    b.setOnClickListener(v->{if(BotService.isRunning()){toast("STOP bot dulu sebelum pindah profil");return;}
     bg(()->{String r=py("switch_profile_bridge",getFilesDir().getAbsolutePath(),nm);
      h.post(()->{toast(r);refreshProfiles();refreshDash(true);loadSettings();});});});
    pf.addView(b);
    LinearLayout pr=new LinearLayout(this);pr.setOrientation(0);pr.setTag("switchbtn");
    Button rn=btn("Ganti nama",0xFF334155);Button del=btn("Hapus",0xFF7F1D1D);Button rs=btn("Reset SUSPEND",0xFF7F1D1D);
    pr.addView(rn,new LinearLayout.LayoutParams(0,-2,1));
    pr.addView(del,new LinearLayout.LayoutParams(0,-2,1));
    pr.addView(rs,new LinearLayout.LayoutParams(0,-2,1));pf.addView(pr);
    rn.setOnClickListener(v->{EditText inp=field("Nama baru buat "+nm,false);
     new AlertDialog.Builder(this).setTitle("Ganti nama profil").setView(inp)
      .setPositiveButton("Simpan",(dlg,w)->bg(()->{String r=py("rename_profile",
        getFilesDir().getAbsolutePath(),nm,inp.getText().toString());
        h.post(()->{toast(r);refreshProfiles();});}))
      .setNegativeButton("Batal",null).show();});
    del.setOnClickListener(v->new AlertDialog.Builder(this).setTitle("Hapus profil "+nm+"?")
     .setMessage("Config profil ini dihapus dari HP. Tidak bisa dibatalkan.")
     .setPositiveButton("Hapus",(dlg,w)->bg(()->{String r=py("delete_profile",
        getFilesDir().getAbsolutePath(),nm);
        h.post(()->{toast(r);refreshProfiles();});}))
     .setNegativeButton("Batal",null).show());
    rs.setOnClickListener(v->bg(()->{String r=py("reset_suspend",getFilesDir().getAbsolutePath(),nm);
     h.post(()->{toast(r);refreshProfiles();});}));
    }}catch(Exception ignored){}});}catch(Exception e){
  h.post(()->profileView.setText("Profil gagal dimuat: "+e.getMessage()));}});}
 void loadDashCache(){try{SharedPreferences sp=getSharedPreferences("dash",0);
  String t=sp.getString("txt",null);if(t!=null){prView.setText(t);
   igView.setText(sp.getString("igtxt",""));
   freezeView.setText(sp.getString("frz",""));headerSub.setText(sp.getString("sub",""));
   wdBar.setProgress(sp.getInt("pct",0));}}catch(Exception ignored){}}
 void refreshDash(){refreshDash(false);}
 void refreshDash(boolean force){long now=System.currentTimeMillis();
  if(dashBusy||(!force&&now-lastDash<45000))return;dashBusy=true;lastDash=now;
  bg(()->{try{
   JSONObject o=new JSONObject(py("dashboard_json",getFilesDir().getAbsolutePath()));
   String bal=o.isNull("balance")?"-":String.format("$%.4f",o.getDouble("balance"));
   double pct=o.isNull("balance")?0:Math.min(100,o.getDouble("balance")/o.optDouble("wd_target",0.10)*100);
   String txt="Saldo: "+bal+"  (target WD $0.10 USDT BEP20)\n"
    +"Total earned: "+money(o,"total_earned")+"  •  beku "+money(o,"freeze_beku")
    +"  •  siap WD "+money(o,"freeze_siap")+"\n"
    +"Paid (total): "+num(o,"paid")+"   Review: "+num(o,"review")+"   Gagal: "+num(o,"gagal")+"\n"
    +"Total tugas: "+num(o,"total")+"   Hari ini: "+num(o,"hari_ini")
    +"   Proses: "+num(o,"progress")+"   Tak dikenal: "+num(o,"unknown")+"\n"
    +"Sukses: "+num(o,"sukses_pct")+"%  •  sumber: "
    +(o.optString("sumber","").equals("ledger")?"ledger lokal — server gagal":"sinkron web")
    +(o.optString("sinkron","").isEmpty()?"":" "+o.optString("sinkron")+" WIB")
    +(o.optBoolean("truncated")?"\n⚠ history mungkin kepotong, angka bisa kurang dari web":"")+"\n"
    +"Auto-WD: "+(o.optBoolean("auto_wd")?"ON":"OFF")+" — "+o.optString("wd_status","")
    +"\nToken: "+(o.optBoolean("pr_enabled",true)?"AKTIF":"NONAKTIF")
    +(o.optString("error","").isEmpty()?"":"\n⚠ "+o.optString("error"));
   String igtxt="Akun: "+(o.optString("username").isEmpty()?"-":"@"+o.optString("username"))
    +"  •  profil "+o.optString("profile","utama")+"\n"
    +"Sesi IG: "+o.optString("session","-")+"\n"
    +"Budget follow: "+str(o,"budget_follow")+"/jam   like: "+str(o,"budget_like")+"/jam\n"
    +"Cookie: "+(o.optBoolean("ig_enabled",true)?"AKTIF":"NONAKTIF")
    +(o.optBoolean("suspended")?"\n⚠ AKUN IG SUSPEND — pindah profil sehat":"")
    +(o.optJSONArray("missing")!=null&&o.optJSONArray("missing").length()>0
      ?"\n⚠ "+o.optJSONArray("missing").join(", ").replace("\"",""):"");
   String frz="Freeze tracker (24–48 jam, estimasi ledger)\nBeku: "+money(o,"freeze_beku")
    +"\nSiap WD: "+money(o,"freeze_siap")+"\nBerikutnya cair: "+o.optString("freeze_next","-");
   String sub=(o.optString("pr_username").isEmpty()?"":o.optString("pr_username")+" · ")
    +"profil "+o.optString("profile","utama")
    +(o.optString("username").isEmpty()?"":" · @"+o.optString("username"));
   h.post(()->{dashBusy=false;paintStatCards(o);prView.setText(txt);igView.setText(igtxt);wdBar.setProgress((int)pct);
    loadingSettings=true;swPrOn.setChecked(o.optBoolean("pr_enabled",true));
    swIgOn.setChecked(o.optBoolean("ig_enabled",true));loadingSettings=false;
    freezeView.setText(frz);headerSub.setText(sub);
    getSharedPreferences("dash",0).edit().putString("txt",txt).putString("frz",frz)
     .putString("sub",sub).putString("igtxt",igtxt).putInt("pct",(int)pct).apply();});
  }catch(Exception e){h.post(()->{dashBusy=false;
    dashView.setText("Dashboard gagal dimuat: "+e.getMessage());});}});}
 String num(JSONObject o,String k){return o.isNull(k)?"-":String.valueOf(o.opt(k));}
 String str(JSONObject o,String k){return o.isNull(k)?"-":o.optString(k,"-");}
 String money(JSONObject o,String k){return o.isNull(k)?"-":String.format("$%.4f",o.optDouble(k));}
 String cleanLog(String x){return x.replaceAll("\u001B\\[[0-9;]*m","").replaceAll("[\\u2500-\\u257F]+"," ").trim();}
 int logKind(String m){String l=m.toLowerCase();
  if(l.contains("error")||l.contains("gagal")||l.contains("failed")||l.contains("suspend")||l.contains("block")||l.contains("429")||l.contains("ditolak"))return 2;
  if(l.contains("sukses")||l.contains("berhasil")||l.contains("queued")||l.contains("terverifikasi")||l.contains("paid")||l.contains(" ok")||l.contains("selesai"))return 1;
  return 0;}
 String logIcon(String m,int k){String l=m.toLowerCase();
  if(k==2)return "✕"; if(l.contains("follow"))return "👤"; if(l.contains("like"))return "❤";
  if(l.contains("saldo")||l.contains("withdraw")||l.contains(" wd"))return "💰";
  if(l.contains("jeda")||l.contains("cooldown")||l.contains("menunggu")||l.contains("tunggu"))return "⏳";
  if(k==1)return "✓"; return "•";}
 void renderLogCards(){if(logCards==null)return;logCards.removeAllViews();
  int ok=0,bad=0;for(String[] e:logEntries){int k=Integer.parseInt(e[2]);if(k==1)ok++;if(k==2)bad++;}
  logSummary.setText("✓ "+ok+" sukses    ✕ "+bad+" gagal    • "+logEntries.size()+" aktivitas");
  int shown=0;
  for(int i=logEntries.size()-1;i>=0&&shown<120;i--){String[] e=logEntries.get(i);int k=Integer.parseInt(e[2]);
   if(logFilter!=0&&k!=logFilter)continue;if(!logQuery.isEmpty()&&!e[1].toLowerCase().contains(logQuery))continue;shown++;
   LinearLayout card=new LinearLayout(this);card.setOrientation(0);
   card.setBackgroundColor(k==2?0xFF2A1218:k==1?0xFF0C2A1E:0xFF111C30);
   card.setPadding(dp(12),dp(10),dp(12),dp(10));
   LinearLayout.LayoutParams lp=new LinearLayout.LayoutParams(-1,-2);lp.setMargins(0,dp(4),0,dp(4));card.setLayoutParams(lp);
   TextView ic=tv(logIcon(e[1],k),18,k==2?0xFFF87171:k==1?0xFF34D399:0xFF38BDF8,true);
   ic.setGravity(17);ic.setMinWidth(dp(40));card.addView(ic);
   LinearLayout tx=col();tx.setLayoutParams(new LinearLayout.LayoutParams(0,-2,1));
   String msg=e[1];String title=msg.length()>90?msg.substring(0,90)+"…":msg;
   tx.addView(tv(title,14,Color.WHITE,true));
   tx.addView(tv(k==2?"Gagal — cek detail di atas":k==1?"Sukses":"Info",11,k==2?0xFFF87171:k==1?0xFF34D399:0xFF94A3B8,false));
   card.addView(tx);
   card.addView(tv(e[0],11,0xFF94A3B8,false));
   logCards.addView(card);}
  if(shown==0){TextView e=tv(logEntries.isEmpty()?"Belum ada aktivitas. Tekan START BOT, hasilnya muncul di sini sebagai kartu.":"Tidak ada aktivitas di filter ini.",13,0xFF94A3B8,false);
   e.setBackgroundColor(0xFF111C30);e.setPadding(dp(14),dp(14),dp(14),dp(14));logCards.addView(e);}}
 void refreshLogNow(){try{File f=new File(getFilesDir(),"bot.log");
   if(f.exists()&&f.length()!=lastLogLen){lastLogLen=f.length();
    RandomAccessFile raf=new RandomAccessFile(f,"r");
    long from=Math.max(0,raf.length()-64000);raf.seek(from);
    byte[] buf=new byte[(int)(raf.length()-from)];raf.readFully(buf);raf.close();
    String raw=new String(buf,StandardCharsets.UTF_8);
    logEntries.clear();
    for(String line:raw.split("\n")){String c=cleanLog(line);if(c.length()<3)continue;
     java.util.regex.Matcher m=java.util.regex.Pattern.compile("^\\[(\\d{2}:\\d{2}(?::\\d{2})?)\\]\\s*(.*)$").matcher(c);
     if(m.matches()){String msg=m.group(2).trim();if(msg.length()>2)
       logEntries.add(new String[]{m.group(1),msg,String.valueOf(logKind(msg))});}
     else if(!logEntries.isEmpty()&&c.length()>3){String[] last=logEntries.get(logEntries.size()-1);
       if(last[1].length()<160)last[1]=last[1]+" "+c;}}
    renderLogCards();}
  }catch(Exception ignored){}}
 void refreshLog(){if(curPanel==1)refreshLogNow();
  h.postDelayed(this::refreshLog,3000);}
}
