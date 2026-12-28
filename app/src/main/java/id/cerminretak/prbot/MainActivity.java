package id.cerminretak.prbot;
import android.app.*; import android.content.*; import android.graphics.*;
import android.graphics.drawable.*; import android.os.*; import android.text.InputType;
import android.view.*; import android.widget.*;
import com.chaquo.python.*; import com.chaquo.python.android.AndroidPlatform;
import java.io.*; import java.nio.charset.StandardCharsets; import java.text.SimpleDateFormat;
import java.util.*; import org.json.*;
/** v1.9 log fix + v1.8 redesign dashboard terang ala fintech + background fix.
 * 4 tab: Dashboard / Mode / Aktivitas / Akun. Semua fitur v1.7 tetap ada. */
public class MainActivity extends Activity {
 static final int BG=0xFFF6F7FB, INK=0xFF111827, MUT=0xFF64748B,
  CARD=0xFFFFFFFF, LINE=0xFFE5E7EB, GREEN=0xFF16A34A, RED=0xFFDC2626,
  BLUE=0xFF2563EB, PURPLE=0xFF7C3AED, AMBER=0xFFD97706, NAVY=0xFF111827;
 EditText igCookie,prToken,igUser,logSearch;
 TextView headerSub,heroBalance,heroSync,statusPill,heartbeatView,detailView;
 TextView bgNotif,bgBattery,bgService,bgOem,budgetFollow,budgetLike;
 TextView freezeBeku,freezeSiap,freezeNext,logSummary,step1Status,step2Status;
 TextView[] statVals=new TextView[4],statSubs=new TextView[4];
 Switch swBrutal,swTanpaLike,swManasin,swAutoWd,swPrOn,swIgOn;
 ProgressBar wdBar; Handler h=new Handler(Looper.getMainLooper());
 ScrollView[] panels=new ScrollView[4]; Button[] navBtns=new Button[4];
 Button[] speedBtns=new Button[4],modeBtns=new Button[3],logFilterBtns=new Button[4];
 LinearLayout logCards,profileCards;
 int speedIdx=1,modeIdx=0,curPanel=0,logFilter=0;
 String logQuery=""; List<String[]> logEntries=new ArrayList<>();
 boolean loadingSettings=false,dashBusy=false,pendingStart=false;
 long lastDash=0,lastLogLen=-1;

 int dp(int v){return (int)(v*getResources().getDisplayMetrics().density);}
 GradientDrawable round(int bg,int r,int stroke){
  GradientDrawable g=new GradientDrawable();g.setColor(bg);
  g.setCornerRadius(dp(r));if(stroke!=0)g.setStroke(dp(1),stroke);return g;}
 TextView tv(String s,int size,int color,boolean bold){
  TextView t=new TextView(this);t.setText(s);t.setTextSize(size);
  t.setTextColor(color);if(bold)t.setTypeface(null,1);return t;}
 LinearLayout col(){LinearLayout l=new LinearLayout(this);l.setOrientation(1);return l;}
 LinearLayout row(){LinearLayout l=new LinearLayout(this);l.setOrientation(0);
  l.setGravity(Gravity.CENTER_VERTICAL);return l;}
 LinearLayout card(LinearLayout parent){
  LinearLayout c=col();c.setBackground(round(CARD,18,LINE));
  c.setPadding(dp(16),dp(14),dp(16),dp(14));
  LinearLayout.LayoutParams lp=new LinearLayout.LayoutParams(-1,-2);
  lp.setMargins(0,dp(6),0,dp(6));parent.addView(c,lp);return c;}
 TextView section(LinearLayout p,String s){
  TextView t=tv(s,15,INK,true);t.setPadding(0,dp(14),0,dp(2));p.addView(t);return t;}
 Button btn(String s,int bg,int fg){
  Button b=new Button(this);b.setText(s);b.setTextColor(fg);b.setTextSize(14);
  b.setTypeface(null,1);b.setAllCaps(false);
  b.setBackground(round(bg,14,bg==CARD?LINE:0));
  b.setPadding(dp(10),dp(12),dp(10),dp(12));return b;}
 EditText field(String hint,boolean secret){
  EditText e=new EditText(this);e.setHint(hint);e.setHintTextColor(MUT);
  e.setTextColor(INK);e.setTextSize(14);e.setBackground(round(0xFFF8FAFC,12,LINE));
  e.setPadding(dp(14),dp(12),dp(14),dp(12));
  if(secret)e.setInputType(InputType.TYPE_CLASS_TEXT
   |InputType.TYPE_TEXT_VARIATION_PASSWORD);return e;}
 Switch sw(){Switch w=new Switch(this);w.setChecked(true);return w;}
 void toggleRow(LinearLayout parent,String title,String desc,Switch w){
  LinearLayout r=row();r.setPadding(0,dp(8),0,dp(8));
  LinearLayout tx=col();tx.setLayoutParams(new LinearLayout.LayoutParams(0,-2,1));
  tx.addView(tv(title,14,INK,true));tx.addView(tv(desc,12,MUT,false));
  r.addView(tx);r.addView(w);parent.addView(r);}
 void segRow(LinearLayout parent,Button[] btns,String[] names,
   View.OnClickListener[] ls){
  LinearLayout r=row();r.setBackground(round(0xFFEEF2F7,14,0));
  r.setPadding(dp(4),dp(4),dp(4),dp(4));
  for(int i=0;i<names.length;i++){btns[i]=btn(names[i],0xFFEEF2F7,MUT);
   btns[i].setTextSize(12);btns[i].setOnClickListener(ls[i]);
   r.addView(btns[i],new LinearLayout.LayoutParams(0,-2,1));}
  LinearLayout.LayoutParams lp=new LinearLayout.LayoutParams(-1,-2);
  lp.setMargins(0,dp(4),0,dp(4));parent.addView(r,lp);}
 void paintSeg(Button[] btns,int sel){for(int i=0;i<btns.length;i++){
  btns[i].setBackground(round(i==sel?CARD:0xFFEEF2F7,11,0));
  btns[i].setTextColor(i==sel?INK:MUT);}}
 LinearLayout screenHead(LinearLayout p,String title,String sub,String icon){
  LinearLayout r=row();
  TextView ic=tv(icon,18,Color.WHITE,true);ic.setGravity(17);
  ic.setBackground(round(PURPLE,13,0));
  r.addView(ic,new LinearLayout.LayoutParams(dp(44),dp(44)));
  LinearLayout tx=col();tx.setPadding(dp(12),0,0,0);
  tx.setLayoutParams(new LinearLayout.LayoutParams(0,-2,1));
  tx.addView(tv(title,20,INK,true));tx.addView(tv(sub,12,MUT,false));
  r.addView(tx);p.addView(r);return r;}
 String py(String fn,Object... args){try{
   if(!Python.isStarted())Python.start(new AndroidPlatform(this));
   return Python.getInstance().getModule("bot_bridge")
    .callAttr(fn,args).toString();
  }catch(Exception e){return "Gagal: "+e.getMessage();}}
 void toast(String s){Toast.makeText(this,s,Toast.LENGTH_LONG).show();}
 void bg(Runnable r){new Thread(r).start();}

 protected void onCreate(Bundle b){super.onCreate(b);
  LinearLayout root=col();root.setBackgroundColor(BG);
  FrameLayout content=new FrameLayout(this);
  LinearLayout[] bodies=new LinearLayout[4];
  for(int i=0;i<4;i++){panels[i]=new ScrollView(this);
   panels[i].setFillViewport(true);
   bodies[i]=col();bodies[i].setPadding(dp(18),dp(18),dp(18),dp(24));
   panels[i].addView(bodies[i]);content.addView(panels[i]);}
  root.addView(content,new LinearLayout.LayoutParams(-1,0,1));
  LinearLayout nav=row();nav.setBackground(round(NAVY,22,0));
  nav.setPadding(dp(6),dp(6),dp(6),dp(6));
  LinearLayout.LayoutParams nlp=new LinearLayout.LayoutParams(-1,-2);
  nlp.setMargins(dp(14),dp(4),dp(14),dp(14));root.addView(nav,nlp);
  String[] navNames={"⌂ Dashboard","⚙ Mode","☰ Aktivitas","◎ Akun"};
  for(int i=0;i<4;i++){navBtns[i]=btn(navNames[i],NAVY,0xFF94A3B8);
   navBtns[i].setTextSize(12);final int k=i;
   navBtns[i].setOnClickListener(v->showPanel(k));
   nav.addView(navBtns[i],new LinearLayout.LayoutParams(0,-2,1));}
  setContentView(root);
  buildDashboard(bodies[0]);buildMode(bodies[1]);
  buildAktivitas(bodies[2]);buildAkun(bodies[3]);
  CompoundButton.OnCheckedChangeListener tog=(v,on)->{
   if(!loadingSettings){saveSettings();toast("Pengaturan tersimpan");}};
  swBrutal.setOnCheckedChangeListener(tog);
  swTanpaLike.setOnCheckedChangeListener(tog);
  swManasin.setOnCheckedChangeListener(tog);
  swAutoWd.setOnCheckedChangeListener(tog);
  CompoundButton.OnCheckedChangeListener tog2=(v,on)->{
   if(loadingSettings)return;saveSettings();
   toast((v==swPrOn?"Token pr.social ":"Cookie IG ")
    +(on?"DIAKTIFKAN":"DINONAKTIFKAN (tidak dihapus)"));};
  swPrOn.setOnCheckedChangeListener(tog2);
  swIgOn.setOnCheckedChangeListener(tog2);
  showPanel(b!=null?b.getInt("panel",0):0);
  loadDashCache();loadSettings();refreshDash(false);
  h.postDelayed(this::refreshProfiles,1200);
  h.postDelayed(this::tick,1000);
 }

 void buildDashboard(LinearLayout d){
  LinearLayout head=screenHead(d,"prbot","","J");
  headerSub=(TextView)((LinearLayout)head.getChildAt(1)).getChildAt(1);
  headerSub.setText("utama");
  Button refresh=btn("↻",0xFFEEF2FF,BLUE);refresh.setTextSize(18);
  head.addView(refresh,new LinearLayout.LayoutParams(dp(44),dp(44)));
  refresh.setOnClickListener(v->{toast("Memuat dashboard…");refreshDash(true);});
  // hero gradasi
  LinearLayout hero=col();
  GradientDrawable grad=new GradientDrawable(
   GradientDrawable.Orientation.TL_BR,new int[]{0xFF1E3A8A,0xFF6D28D9});
  grad.setCornerRadius(dp(22));hero.setBackground(grad);
  hero.setPadding(dp(18),dp(16),dp(18),dp(16));
  LinearLayout.LayoutParams hlp=new LinearLayout.LayoutParams(-1,-2);
  hlp.setMargins(0,dp(14),0,dp(8));d.addView(hero,hlp);
  heroSync=tv("Saldo pr.social",12,0xFFBFDBFE,false);hero.addView(heroSync);
  heroBalance=tv("$-",34,Color.WHITE,true);hero.addView(heroBalance);
  statusPill=tv("● BERHENTI",12,Color.WHITE,true);
  statusPill.setBackground(round(0xFF475569,20,0));
  statusPill.setPadding(dp(12),dp(5),dp(12),dp(5));
  LinearLayout pr=row();pr.addView(statusPill);hero.addView(pr);
  heartbeatView=tv("",12,0xFFDBEAFE,false);
  heartbeatView.setPadding(0,dp(8),0,0);hero.addView(heartbeatView);
  hero.addView(tv("Target WD $0.10 USDT BEP20",12,0xFFDBEAFE,false));
  wdBar=new ProgressBar(this,null,android.R.attr.progressBarStyleHorizontal);
  wdBar.setMax(100);wdBar.setProgressTintList(
   android.content.res.ColorStateList.valueOf(0xFF4ADE80));
  hero.addView(wdBar);
  LinearLayout sr=row();
  Button start=btn("▶ START",GREEN,Color.WHITE);
  Button stop=btn("■ STOP",CARD,RED);
  LinearLayout.LayoutParams sl=new LinearLayout.LayoutParams(0,-2,1);
  sl.setMargins(0,dp(6),dp(6),dp(6));sr.addView(start,sl);
  LinearLayout.LayoutParams stl=new LinearLayout.LayoutParams(0,-2,1);
  stl.setMargins(dp(6),dp(6),0,dp(6));sr.addView(stop,stl);d.addView(sr);
  start.setOnClickListener(v->startBot());
  stop.setOnClickListener(v->stopBot());
  // stat 2x2
  String[] labels={"PAID (TOTAL)","REVIEW","TOTAL TUGAS","HARI INI"};
  for(int rI=0;rI<2;rI++){LinearLayout r=row();
   for(int cI=0;cI<2;cI++){int i=rI*2+cI;
    LinearLayout c=col();c.setBackground(round(CARD,18,LINE));
    c.setPadding(dp(16),dp(12),dp(16),dp(12));
    c.addView(tv(labels[i],11,MUT,true));
    statVals[i]=tv("-",26,INK,true);c.addView(statVals[i]);
    statSubs[i]=tv("",11,MUT,false);c.addView(statSubs[i]);
    LinearLayout.LayoutParams lp=new LinearLayout.LayoutParams(0,-2,1);
    lp.setMargins(cI==0?0:dp(6),dp(6),cI==0?dp(6):0,dp(6));
    r.addView(c,lp);}
   d.addView(r);}
  detailView=tv("Memuat detail…",12,MUT,false);
  detailView.setPadding(dp(2),dp(4),dp(2),0);d.addView(detailView);
  section(d,"Background");
  LinearLayout bgc=card(d);
  bgNotif=bgRow(bgc,"Notifikasi + tombol STOP",v->openNotifSettings());
  bgBattery=bgRow(bgc,"Battery tidak dibatasi",v->openBatterySettings());
  bgService=bgRow(bgc,"Service + WakeLock",v->syncRunning());
  bgOem=bgRow(bgc,"Auto-start OEM",v->openAppSettings());
 }
 TextView bgRow(LinearLayout parent,String title,View.OnClickListener act){
  LinearLayout r=row();r.setPadding(0,dp(9),0,dp(9));
  TextView t=tv(title,14,INK,false);
  t.setLayoutParams(new LinearLayout.LayoutParams(0,-2,1));r.addView(t);
  TextView st=tv("-",12,MUT,true);r.addView(st);
  r.setOnClickListener(act);parent.addView(r);return st;}

 void buildMode(LinearLayout d){
  screenHead(d,"Mode & Kecepatan","tersimpan langsung","⚙");
  section(d,"Kecepatan");
  segRow(d,speedBtns,new String[]{"Kilat\n5–15s","Brutal\n15–30s",
   "Cepat\n45–90s","Aman\n120–240s"},new View.OnClickListener[]{
   v->{speedIdx=0;paintSeg(speedBtns,0);saveSettings();toast("Kilat 5-15 detik tersimpan");},
   v->{speedIdx=1;paintSeg(speedBtns,1);saveSettings();toast("Brutal 15-30 detik tersimpan");},
   v->{speedIdx=2;paintSeg(speedBtns,2);saveSettings();toast("Cepat 45-90 detik tersimpan");},
   v->{speedIdx=3;paintSeg(speedBtns,3);saveSettings();toast("Aman 120-240 detik tersimpan");}});
  paintSeg(speedBtns,speedIdx);
  section(d,"Mode aksi");
  segRow(d,modeBtns,new String[]{"Mix","Follow only","Like only"},
   new View.OnClickListener[]{
   v->{modeIdx=0;paintSeg(modeBtns,0);saveSettings();toast("Mode Mix tersimpan");},
   v->{modeIdx=1;paintSeg(modeBtns,1);saveSettings();toast("Mode Follow only tersimpan");},
   v->{modeIdx=2;paintSeg(modeBtns,2);saveSettings();toast("Mode Like only tersimpan");}});
  paintSeg(modeBtns,modeIdx);
  section(d,"Pengaturan bot");
  LinearLayout c=card(d);
  swBrutal=sw();toggleRow(c,"Brutal + Awet",
   "budget follow 48/jam • like 60/jam",swBrutal);
  swTanpaLike=sw();swTanpaLike.setChecked(false);
  toggleRow(c,"Tanpa like","follow saja di mode Mix",swTanpaLike);
  swManasin=sw();toggleRow(c,"Manasin akun",
   "refresh feed tiap 25 tugas",swManasin);
  swAutoWd=sw();toggleRow(c,"Auto-WD","cair otomatis di $0.10",swAutoWd);
  section(d,"Budget jam ini");
  LinearLayout r=row();
  budgetFollow=budgetCard(r,"FOLLOW",true);
  budgetLike=budgetCard(r,"LIKE",false);d.addView(r);
  section(d,"Space akun");
  LinearLayout c2=card(d);
  swPrOn=sw();toggleRow(c2,"Token pr.social",
   "OFF = nonaktif, tidak dihapus",swPrOn);
  swIgOn=sw();toggleRow(c2,"Cookie Instagram",
   "OFF = nonaktif, tidak dihapus",swIgOn);
 }
 TextView budgetCard(LinearLayout r,String label,boolean first){
  LinearLayout c=col();c.setBackground(round(CARD,18,LINE));
  c.setPadding(dp(16),dp(12),dp(16),dp(12));
  c.addView(tv(label,11,MUT,true));
  TextView v=tv("-/-",26,INK,true);c.addView(v);
  LinearLayout.LayoutParams lp=new LinearLayout.LayoutParams(0,-2,1);
  lp.setMargins(first?0:dp(6),dp(6),first?dp(6):0,dp(6));
  r.addView(c,lp);return v;}

 void buildAktivitas(LinearLayout d){
  LinearLayout head=screenHead(d,"Aktivitas","log bersih, terbaru di atas","☰");
  Button copyTop=btn("⧉",0xFFEEF2FF,BLUE);copyTop.setTextSize(16);
  head.addView(copyTop,new LinearLayout.LayoutParams(dp(44),dp(44)));
  copyTop.setOnClickListener(v->copyLog());
  LinearLayout r=row();
  freezeBeku=budgetCard(r,"BEKU 24–48 JAM",true);
  freezeSiap=budgetCard(r,"SIAP WD",false);d.addView(r);
  freezeNext=tv("estimasi ledger",11,MUT,false);d.addView(freezeNext);
  Button wd=btn("Withdraw Sekarang",NAVY,Color.WHITE);
  LinearLayout.LayoutParams wlp=new LinearLayout.LayoutParams(-1,-2);
  wlp.setMargins(0,dp(10),0,dp(10));d.addView(wd,wlp);
  wd.setOnClickListener(v->confirmWithdraw());
  LinearLayout sr=row();
  logSearch=field("⌕ Cari tugas / akun…",false);
  sr.addView(logSearch,new LinearLayout.LayoutParams(0,-2,1));
  Button cari=btn("Cari",BLUE,Color.WHITE);sr.addView(cari);
  d.addView(sr);
  cari.setOnClickListener(v->{logQuery=logSearch.getText().toString()
   .toLowerCase();renderLogCards();});
  segRow(d,logFilterBtns,new String[]{"Semua","Sukses","Gagal","Info"},
   new View.OnClickListener[]{
   v->{logFilter=0;paintSeg(logFilterBtns,0);renderLogCards();},
   v->{logFilter=1;paintSeg(logFilterBtns,1);renderLogCards();},
   v->{logFilter=2;paintSeg(logFilterBtns,2);renderLogCards();},
   v->{logFilter=3;paintSeg(logFilterBtns,3);renderLogCards();}});
  paintSeg(logFilterBtns,0);
  logSummary=tv("Belum ada aktivitas",12,MUT,true);d.addView(logSummary);
  logCards=col();d.addView(logCards);
  LinearLayout tools=row();
  Button lc=btn("Salin log",CARD,INK);Button lx=btn("Bersihkan log",CARD,RED);
  tools.addView(lc,new LinearLayout.LayoutParams(0,-2,1));
  tools.addView(lx,new LinearLayout.LayoutParams(0,-2,1));d.addView(tools);
  lc.setOnClickListener(v->copyLog());
  lx.setOnClickListener(v->new AlertDialog.Builder(this)
   .setTitle("Bersihkan log?")
   .setMessage("Log aktivitas di HP ini dihapus. Saldo/tugas di server tidak berubah.")
   .setPositiveButton("Hapus",(dlg,w)->{try{
     new FileWriter(new File(getFilesDir(),"bot.log")).close();
     logEntries.clear();lastLogLen=0;renderLogCards();
     toast("Log dibersihkan");}catch(Exception e){
     toast("Gagal: "+e.getMessage());}})
   .setNegativeButton("Batal",null).show());
 }
 void copyLog(){StringBuilder sb=new StringBuilder();
  for(String[] e:logEntries)sb.append("[").append(e[0]).append("] ")
   .append(e[1]).append("\n");
  ClipboardManager cm=(ClipboardManager)getSystemService(CLIPBOARD_SERVICE);
  cm.setPrimaryClip(ClipData.newPlainText("log prbot",sb.toString()));
  toast("Log disalin ("+logEntries.size()+" baris)");}

 void buildAkun(LinearLayout d){
  screenHead(d,"Akun","profil & setup terpisah","◎");
  section(d,"Profil tumbal");
  d.addView(tv("Jalan bergantian, jangan barengan (cookie sama = sesi mati).",
   12,MUT,false));
  profileCards=col();d.addView(profileCards);
  Button addP=btn("+ Tambah profil",CARD,INK);d.addView(addP);
  addP.setOnClickListener(v->{EditText in=field("Nama profil baru (mis. tumbak2)",false);
   new AlertDialog.Builder(this).setTitle("Tambah Profil").setView(in)
    .setMessage("Tidak langsung jadi aktif.")
    .setPositiveButton("Tambah",(dlg,w)->{String nm=in.getText().toString();
     bg(()->{String rr=py("add_profile",getFilesDir().getAbsolutePath(),nm);
      h.post(()->{toast(rr);refreshProfiles();});});})
    .setNegativeButton("Batal",null).show();});
  section(d,"Setup 2 langkah terpisah");
  d.addView(tv("Tersimpan privat di HP ini. Kosong = pakai lama.",
   12,MUT,false));
  LinearLayout c1=card(d);
  LinearLayout h1=row();
  TextView n1=tv("1",13,Color.WHITE,true);n1.setGravity(17);
  n1.setBackground(round(BLUE,16,0));
  h1.addView(n1,new LinearLayout.LayoutParams(dp(28),dp(28)));
  TextView t1=tv("  Token pr.social",15,INK,true);h1.addView(t1);
  step1Status=tv("",11,GREEN,true);h1.addView(step1Status);c1.addView(h1);
  prToken=field("Token (kosong = pakai lama)",true);c1.addView(prToken);
  Button eye1=btn("👁 Intip / sembunyikan token",CARD,INK);c1.addView(eye1);
  eye1.setOnClickListener(v->toggleEye(prToken));
  Button savePr=btn("Simpan Token",NAVY,Color.WHITE);c1.addView(savePr);
  savePr.setOnClickListener(v->{step1Status.setText("MENYIMPAN…");
   String tok=prToken.getText().toString();prToken.setText("");
   bg(()->{String rr=py("setup_pr",getFilesDir().getAbsolutePath(),tok);
    h.post(()->{toast(rr);loadSettings();refreshDash(true);});});});
  LinearLayout c2=card(d);
  LinearLayout h2=row();
  TextView n2=tv("2",13,Color.WHITE,true);n2.setGravity(17);
  n2.setBackground(round(BLUE,16,0));
  h2.addView(n2,new LinearLayout.LayoutParams(dp(28),dp(28)));
  h2.addView(tv("  Cookie Instagram",15,INK,true));
  step2Status=tv("",11,GREEN,true);h2.addView(step2Status);c2.addView(h2);
  igUser=field("Username IG (tanpa @)",false);c2.addView(igUser);
  igCookie=field("Cookie (kosong = pakai lama)",true);c2.addView(igCookie);
  Button eye2=btn("👁 Intip / sembunyikan cookie",CARD,INK);c2.addView(eye2);
  eye2.setOnClickListener(v->toggleEye(igCookie));
  Button saveIg=btn("Simpan Cookie",NAVY,Color.WHITE);c2.addView(saveIg);
  saveIg.setOnClickListener(v->{step2Status.setText("MENYIMPAN…");
   String ck=igCookie.getText().toString(),us=igUser.getText().toString();
   igCookie.setText("");
   bg(()->{String rr=py("setup_ig",getFilesDir().getAbsolutePath(),ck,us);
    h.post(()->{toast(rr);loadSettings();refreshDash(true);});});});
  Button cek=btn("Cek Sesi Keduanya",BLUE,Color.WHITE);
  LinearLayout.LayoutParams clp=new LinearLayout.LayoutParams(-1,-2);
  clp.setMargins(0,dp(10),0,dp(6));d.addView(cek,clp);
  cek.setOnClickListener(v->{toast("Cek sesi pr.social + IG…");
   bg(()->{String cc=py("check_session",getFilesDir().getAbsolutePath());
    h.post(()->{toast(cc);refreshDash(true);refreshProfiles();});});});
  d.addView(tv("Rename / hapus / reset suspend per profil di kartu profil di atas. "
   +"Versi 1.8 redesign + background fix. Update install menimpa, config aman.",
   11,MUT,false));
 }

 void showPanel(int k){curPanel=k;
  for(int i=0;i<4;i++){panels[i].setVisibility(i==k?View.VISIBLE:View.GONE);
   navBtns[i].setBackground(round(i==k?0xFF1F2937:NAVY,16,0));
   navBtns[i].setTextColor(i==k?Color.WHITE:0xFF94A3B8);}
  panels[k].post(()->panels[k].scrollTo(0,0));
  syncRunning();
  if(k==3)refreshProfiles();if(k==0)refreshDash(false);
  if(k==2)refreshLogNow();}
 void toggleEye(EditText e){
  boolean hidden=(e.getInputType()&InputType.TYPE_TEXT_VARIATION_PASSWORD)!=0;
  e.setInputType(InputType.TYPE_CLASS_TEXT|(hidden
   ?InputType.TYPE_TEXT_VARIATION_VISIBLE_PASSWORD
   :InputType.TYPE_TEXT_VARIATION_PASSWORD));
  e.setSelection(e.getText().length());}
 protected void onResume(){super.onResume();syncRunning();}
 protected void onSaveInstanceState(Bundle out){
  super.onSaveInstanceState(out);out.putInt("panel",curPanel);}

 String jam(long ms){return ms<=0?"-":new SimpleDateFormat("HH:mm:ss",
  Locale.US).format(new Date(ms));}
 void syncRunning(){
  boolean running=BotService.isRunning();
  SharedPreferences p=getSharedPreferences("botrun",0);
  boolean desired=p.getBoolean("desired",false);
  File log=new File(getFilesDir(),"bot.log");
  long lastAct=log.exists()?log.lastModified():0;
  long started=p.getLong("startedAt",0);
  if(running){
   statusPill.setText("● JALAN DI BACKGROUND");
   statusPill.setBackground(round(GREEN,20,0));
   heartbeatView.setText("Mulai "+jam(started)
    +" • aktivitas terakhir "+jam(lastAct));
   bgService.setText("JALAN");bgService.setTextColor(GREEN);
  }else if(desired){
   statusPill.setText("● TIDAK JALAN — CEK BACKGROUND");
   statusPill.setBackground(round(AMBER,20,0));
   heartbeatView.setText("Service mati/dibunuh sistem. Aktivitas terakhir "
    +jam(lastAct)+". Tekan START buat nyalakan lagi.");
   bgService.setText("MATI");bgService.setTextColor(AMBER);
  }else{
   statusPill.setText("● BERHENTI");
   statusPill.setBackground(round(0xFF475569,20,0));
   heartbeatView.setText(lastAct>0
    ?"Aktivitas terakhir "+jam(lastAct):"Belum pernah jalan di versi ini");
   bgService.setText("BERHENTI");bgService.setTextColor(MUT);}
  updateBackgroundPanel();}
 void updateBackgroundPanel(){
  boolean notif=Build.VERSION.SDK_INT<33
   ||checkSelfPermission("android.permission.POST_NOTIFICATIONS")
     ==android.content.pm.PackageManager.PERMISSION_GRANTED;
  bgNotif.setText(notif?"AKTIF":"MATI — ketuk");
  bgNotif.setTextColor(notif?GREEN:AMBER);
  PowerManager pm=(PowerManager)getSystemService(POWER_SERVICE);
  boolean batt=pm.isIgnoringBatteryOptimizations(getPackageName());
  bgBattery.setText(batt?"AKTIF":"DIBATASI — ketuk");
  bgBattery.setTextColor(batt?GREEN:AMBER);
  bgOem.setText("CEK MANUAL ›");bgOem.setTextColor(AMBER);}
 void openNotifSettings(){try{
   Intent i=new Intent(android.provider.Settings
    .ACTION_APP_NOTIFICATION_SETTINGS);
   i.putExtra(android.provider.Settings.EXTRA_APP_PACKAGE,getPackageName());
   startActivity(i);}catch(Exception e){openAppSettings();}}
 void openBatterySettings(){try{
   startActivity(new Intent(android.provider.Settings
    .ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS,
    android.net.Uri.parse("package:"+getPackageName())));
  }catch(Exception e){toast("Pengaturan > Baterai > pr.social Bot > Tidak dibatasi");}}
 void openAppSettings(){try{
   Intent i=new Intent(android.provider.Settings
    .ACTION_APPLICATION_DETAILS_SETTINGS,
    android.net.Uri.parse("package:"+getPackageName()));
   startActivity(i);
   toast("Cek Auto-start / Mulai otomatis di pengaturan HP, izinkan pr.social Bot");
  }catch(Exception e){toast("Buka Pengaturan > Aplikasi > pr.social Bot");}}

 void confirmWithdraw(){toast("Cek metode withdraw…");
  bg(()->{try{JSONObject o=new JSONObject(
    py("withdraw_info",getFilesDir().getAbsolutePath()));
   String msg="Metode: "+o.optString("method")+"\nAlamat: "
    +o.optString("address")+"\nAmbang: $"+o.optDouble("threshold")
    +"\nAuto-WD: "+(o.optBoolean("auto_wd")?"ON"
      :"OFF (manual ini tidak menyalakannya permanen)")
    +"\n\nKirim withdraw sekarang kalau saldo cukup?";
   h.post(()->new AlertDialog.Builder(this).setTitle("Konfirmasi Withdraw")
    .setMessage(msg)
    .setPositiveButton("Kirim",(dlg,w)->bg(()->{
     String rr=py("withdraw_now",getFilesDir().getAbsolutePath());
     h.post(()->{toast(rr);refreshDash(true);});}))
    .setNegativeButton("Batal",null).show());
  }catch(Exception e){h.post(()->toast("Gagal cek withdraw: "
    +e.getMessage()));}});}
 void loadSettings(){bg(()->{try{JSONObject o=new JSONObject(
   py("settings_json",getFilesDir().getAbsolutePath()));
  h.post(()->{loadingSettings=true;
   swBrutal.setChecked(o.optBoolean("brutal",true));
   swTanpaLike.setChecked(o.optBoolean("tanpa_like",false));
   swManasin.setChecked(o.optBoolean("manasin",true));
   swAutoWd.setChecked(o.optBoolean("auto_wd",true));
   String m=o.optString("mode","mix");
   modeIdx=m.equals("follow")?1:m.equals("like")?2:0;
   paintSeg(modeBtns,modeIdx);
   speedIdx=Math.max(0,Math.min(3,o.optInt("speed",1)));
   paintSeg(speedBtns,speedIdx);
   swPrOn.setChecked(o.optBoolean("pr_enabled",true));
   swIgOn.setChecked(o.optBoolean("ig_enabled",true));
   if(igUser.getText().toString().isEmpty())
    igUser.setText(o.optString("username",""));
   step1Status.setText(o.optBoolean("has_token")?" TERSIMPAN ✓":" BELUM DIISI");
   step1Status.setTextColor(o.optBoolean("has_token")?GREEN:AMBER);
   step2Status.setText(o.optBoolean("has_cookie")?" TERSIMPAN ✓":" BELUM DIISI");
   step2Status.setTextColor(o.optBoolean("has_cookie")?GREEN:AMBER);
   loadingSettings=false;});}catch(Exception ignored){}});}
 void saveSettings(){String[] modes={"mix","follow","like"};
  boolean b=swBrutal.isChecked(),t=swTanpaLike.isChecked(),
   m=swManasin.isChecked(),a=swAutoWd.isChecked(),
   pr=swPrOn.isChecked(),ig=swIgOn.isChecked();
  String mode=modes[modeIdx];int sp=speedIdx;
  bg(()->py("save_settings",getFilesDir().getAbsolutePath(),
   b,t,m,a,mode,sp,pr,ig));}

 void startBot(){if(BotService.isRunning()){
   toast("Bot sudah jalan, jangan dobel");return;}
  toast("Menyiapkan bot…");
  bg(()->{String msg=py("validate_config",getFilesDir().getAbsolutePath());
   String miss="";try{JSONArray a=new JSONObject(msg).optJSONArray("missing");
    if(a!=null&&a.length()>0)miss=a.join("; ").replace("\"","");
   }catch(Exception e){miss=msg;}
   final String missF=miss;
   h.post(()->{if(!missF.isEmpty()){
     toast("Belum bisa START: "+missF);
     showPanel(missF.contains("NONAKTIF")?1:3);return;}
    // urutan benar: izin notifikasi -> battery -> service
    if(Build.VERSION.SDK_INT>=33&&checkSelfPermission(
      "android.permission.POST_NOTIFICATIONS")
      !=android.content.pm.PackageManager.PERMISSION_GRANTED){
     pendingStart=true;
     requestPermissions(new String[]{
      "android.permission.POST_NOTIFICATIONS"},1);return;}
    batteryThenStart();});});}
 public void onRequestPermissionsResult(int req,String[] perms,int[] res){
  super.onRequestPermissionsResult(req,perms,res);
  if(req==1&&pendingStart){pendingStart=false;
   boolean granted=res.length>0&&res[0]
    ==android.content.pm.PackageManager.PERMISSION_GRANTED;
   if(granted)batteryThenStart();
   else new AlertDialog.Builder(this).setTitle("Notifikasi mati")
    .setMessage("Tanpa notifikasi, bot background gampang dibunuh sistem "
     +"dan tombol STOP tidak tampil. Tetap START?")
    .setPositiveButton("Tetap START",(d,w)->batteryThenStart())
    .setNegativeButton("Batal",null).show();}}
 void batteryThenStart(){
  PowerManager pm=(PowerManager)getSystemService(POWER_SERVICE);
  if(pm.isIgnoringBatteryOptimizations(getPackageName())){doStart();return;}
  new AlertDialog.Builder(this).setTitle("Battery masih dibatasi")
   .setMessage("HP bisa membunuh bot di background. Atur ke "
    +"\"Tidak dibatasi\" dulu, atau tetap START dengan risiko mati.")
   .setPositiveButton("Atur battery",(d,w)->openBatterySettings())
   .setNeutralButton("Tetap START",(d,w)->doStart())
   .setNegativeButton("Batal",null).show();}
 void doStart(){saveSettings();
  int[][] jeda={{5,15},{15,30},{45,90},{120,240}};
  String[] modes={"mix","follow","like"};
  Intent i=new Intent(this,BotService.class);
  i.putExtra("jedaMin",jeda[speedIdx][0]);
  i.putExtra("jedaMax",jeda[speedIdx][1]);
  i.putExtra("mode",modes[modeIdx]);
  i.putExtra("brutal",swBrutal.isChecked());
  i.putExtra("tanpaLike",swTanpaLike.isChecked());
  i.putExtra("manasin",swManasin.isChecked());
  i.putExtra("autoWd",swAutoWd.isChecked());
  startForegroundService(i);
  toast("Bot jalan di background");
  h.postDelayed(this::syncRunning,600);showPanel(2);}
 void stopBot(){
  if(!BotService.isRunning()
    &&!getSharedPreferences("botrun",0).getBoolean("desired",false)){
   syncRunning();toast("Bot memang sedang berhenti");return;}
  statusPill.setText("● BERHENTI…");
  statusPill.setBackground(round(AMBER,20,0));
  heartbeatView.setText("Menunggu tugas aktif dibatalkan bersih…");
  toast("STOP diminta, tunggu konfirmasi…");
  Intent i=new Intent(this,BotService.class);i.setAction("STOP");
  try{startService(i);}catch(Exception ignored){}
  bg(()->{py("request_stop",getFilesDir().getAbsolutePath());
   for(int k=0;k<60&&BotService.isRunning();k++){
    try{Thread.sleep(1000);}catch(Exception ignored){}}
   h.post(()->{syncRunning();
    toast(BotService.isRunning()
     ?"Bot masih menyelesaikan tugas aktif, jangan START dobel"
     :"Bot BERHENTI bersih ✓");});});}

 void refreshProfiles(){bg(()->{try{JSONObject o=new JSONObject(
   py("profiles_json",getFilesDir().getAbsolutePath()));
  JSONArray arr=o.optJSONArray("profiles");
  h.post(()->{profileCards.removeAllViews();
   try{for(int i=0;i<arr.length();i++){JSONObject p=arr.getJSONObject(i);
    final String nm=p.optString("name");
    boolean aktif=p.optBoolean("active");
    LinearLayout c=card(profileCards);
    LinearLayout r=row();
    LinearLayout tx=col();
    tx.setLayoutParams(new LinearLayout.LayoutParams(0,-2,1));
    tx.addView(tv(nm,15,INK,true));
    tx.addView(tv((p.optString("username").isEmpty()?"belum setup"
      :"@"+p.optString("username")),12,MUT,false));
    r.addView(tx);
    String st=p.optString("status");
    TextView badge=tv((aktif?"AKTIF • ":"")+st.toUpperCase(),11,
     st.equals("SUSPEND")?AMBER:st.equals("Sehat")?GREEN:MUT,true);
    r.addView(badge);c.addView(r);
    LinearLayout acts=row();
    if(!aktif){Button b=btn("Pindah",BLUE,Color.WHITE);
     b.setOnClickListener(v->{if(BotService.isRunning()){
       toast("STOP bot dulu sebelum pindah profil");return;}
      bg(()->{String rr=py("switch_profile_bridge",
        getFilesDir().getAbsolutePath(),nm);
       h.post(()->{toast(rr);refreshProfiles();refreshDash(true);
        loadSettings();});});});
     acts.addView(b,new LinearLayout.LayoutParams(0,-2,1));}
    Button rn=btn("Ganti nama",CARD,INK);
    Button del=btn("Hapus",CARD,RED);
    Button rs=btn("Reset SUSPEND",CARD,AMBER);
    acts.addView(rn,new LinearLayout.LayoutParams(0,-2,1));
    acts.addView(del,new LinearLayout.LayoutParams(0,-2,1));
    acts.addView(rs,new LinearLayout.LayoutParams(0,-2,1));
    c.addView(acts);
    rn.setOnClickListener(v->{EditText inp=field("Nama baru buat "+nm,false);
     new AlertDialog.Builder(this).setTitle("Ganti nama profil").setView(inp)
      .setPositiveButton("Simpan",(dlg,w)->bg(()->{
       String rr=py("rename_profile",getFilesDir().getAbsolutePath(),
        nm,inp.getText().toString());
       h.post(()->{toast(rr);refreshProfiles();});}))
      .setNegativeButton("Batal",null).show();});
    del.setOnClickListener(v->new AlertDialog.Builder(this)
     .setTitle("Hapus profil "+nm+"?")
     .setMessage("Config profil ini dihapus dari HP. Tidak bisa dibatalkan.")
     .setPositiveButton("Hapus",(dlg,w)->bg(()->{
      String rr=py("delete_profile",getFilesDir().getAbsolutePath(),nm);
      h.post(()->{toast(rr);refreshProfiles();});}))
     .setNegativeButton("Batal",null).show());
    rs.setOnClickListener(v->bg(()->{
     String rr=py("reset_suspend",getFilesDir().getAbsolutePath(),nm);
     h.post(()->{toast(rr);refreshProfiles();});}));
   }}catch(Exception ignored){}});}catch(Exception e){
  h.post(()->toast("Profil gagal dimuat: "+e.getMessage()));}});}

 void loadDashCache(){try{SharedPreferences sp=getSharedPreferences("dash18",0);
  heroBalance.setText(sp.getString("bal","$-"));
  heroSync.setText(sp.getString("sync","Saldo pr.social"));
  headerSub.setText(sp.getString("sub","utama"));
  detailView.setText(sp.getString("detail",""));
  wdBar.setProgress(sp.getInt("pct",0));}catch(Exception ignored){}}
 void refreshDash(boolean force){long now=System.currentTimeMillis();
  if(dashBusy||(!force&&now-lastDash<45000))return;
  dashBusy=true;lastDash=now;
  bg(()->{try{JSONObject o=new JSONObject(
    py("dashboard_json",getFilesDir().getAbsolutePath()));
   String bal=o.isNull("balance")?"$-"
    :String.format(Locale.US,"$%.3f",o.getDouble("balance"));
   double pct=o.isNull("balance")?0:Math.min(100,
    o.getDouble("balance")/o.optDouble("wd_target",0.10)*100);
   String sync="Saldo pr.social • "
    +(o.optString("sumber","").equals("ledger")
      ?"ledger lokal — server gagal":"sinkron web")
    +(o.optString("sinkron","").isEmpty()?""
      :" "+o.optString("sinkron")+" WIB");
   String sub=o.optString("profile","utama")
    +(o.optString("username").isEmpty()?""
      :" • @"+o.optString("username"));
   String detail="Total earned "+money(o,"total_earned")
    +" • gagal "+num(o,"gagal")+" • proses "+num(o,"progress")
    +" • tak dikenal "+num(o,"unknown")
    +"\nSesi IG: "+o.optString("session","-")
    +"\nAuto-WD: "+(o.optBoolean("auto_wd")?"ON":"OFF")
    +" — "+o.optString("wd_status","")
    +"\nToken "+(o.optBoolean("pr_enabled",true)?"AKTIF":"NONAKTIF")
    +" • Cookie "+(o.optBoolean("ig_enabled",true)?"AKTIF":"NONAKTIF")
    +(o.optBoolean("suspended")
      ?"\n⚠ AKUN IG SUSPEND — pindah profil sehat":"")
    +(o.optBoolean("truncated")
      ?"\n⚠ history mungkin kepotong, angka bisa kurang dari web":"")
    +(o.optString("error","").isEmpty()?""
      :"\n⚠ "+o.optString("error"));
   h.post(()->{dashBusy=false;
    heroBalance.setText(bal);heroSync.setText(sync);
    headerSub.setText(sub);detailView.setText(detail);
    wdBar.setProgress((int)pct);
    statVals[0].setText(num(o,"paid"));
    statSubs[0].setText("sinkron web");
    statVals[1].setText(num(o,"review"));
    statSubs[1].setText("menunggu cek");
    statVals[2].setText(num(o,"total"));
    statSubs[2].setText("proses "+num(o,"progress")
     +" • unknown "+num(o,"unknown"));
    statVals[3].setText(num(o,"hari_ini"));
    statSubs[3].setText("sukses "+num(o,"sukses_pct")+"%");
    budgetFollow.setText(str(o,"budget_follow")
     +"\nreset "+resetTxt(o,"budget_follow_reset"));
    budgetFollow.setTextSize(20);
    budgetLike.setText(str(o,"budget_like")
     +"\nreset "+resetTxt(o,"budget_like_reset"));
    budgetLike.setTextSize(20);
    freezeBeku.setText(money(o,"freeze_beku"));
    freezeSiap.setText(money(o,"freeze_siap"));
    freezeNext.setText("estimasi ledger • berikutnya cair: "
     +o.optString("freeze_next","-"));
    loadingSettings=true;
    swPrOn.setChecked(o.optBoolean("pr_enabled",true));
    swIgOn.setChecked(o.optBoolean("ig_enabled",true));
    loadingSettings=false;syncRunning();
    getSharedPreferences("dash18",0).edit().putString("bal",bal)
     .putString("sync",sync).putString("sub",sub)
     .putString("detail",detail).putInt("pct",(int)pct).apply();});
  }catch(Exception e){h.post(()->{dashBusy=false;
   detailView.setText("Dashboard gagal dimuat: "+e.getMessage());});}});}
 String resetTxt(JSONObject o,String k){
  if(o.isNull(k))return "-";
  long s=o.optLong(k,0);
  return s<=0?"sekarang":(s/60)+" mnt lagi";}
 String num(JSONObject o,String k){
  return o.isNull(k)?"-":String.valueOf(o.opt(k));}
 String str(JSONObject o,String k){
  return o.isNull(k)?"-/-":o.optString(k,"-/-");}
 String money(JSONObject o,String k){
  return o.isNull(k)?"$-":String.format(Locale.US,"$%.3f",o.optDouble(k));}

 String cleanLog(String x){return x.replaceAll("\u001B\\[[0-9;]*m","")
  .replaceAll("[\u2500-\u257F]+"," ")
  .replaceAll("^\\+[-+]+\\+?$","")
  .replace("Ctrl+C berhenti","STOP berhenti")
  .replaceAll("\\(already=(True|False)\\)","")
  .replaceAll("\\s+"," ").trim();}
 int logKind(String m){String l=m.toLowerCase().trim();
  // v1.9 pola awal baris, bukan substring kata "gagal"
  if(l.startsWith("auto tugas ke-")||l.startsWith("mode aksi")
   ||l.startsWith("jeda")||l.startsWith("auto-wd tahan")
   ||l.startsWith("auto-wd: on")||l.contains("cooldown anti dobel")
   ||l.startsWith("auto-wd: server masih")
   ||l.startsWith("auto-wd: wd lokal")
   ||l.startsWith("auto-wd: proses lain"))return 0;
  if(l.startsWith("error")||l.startsWith("traceback")
   ||l.startsWith("stop auto")||l.startsWith("auto-wd diblokir")
   ||l.startsWith("auto-wd: submit gagal")
   ||l.contains("tugas gagal")||l.contains("suspend")
   ||l.contains("cookie ig mati")||l.contains("ditolak"))return 2;
  if(l.contains("terkirim")||l.contains("terverifikasi")
   ||l.contains("queued")||l.contains("berhasil")
   ||l.contains("paid")||l.startsWith("follow @")
   ||l.startsWith("like terverifikasi"))return 1;
  return 0;}
 void renderLogCards(){if(logCards==null)return;logCards.removeAllViews();
  int ok=0,bad=0,info=0;
  for(String[] e:logEntries){int k=Integer.parseInt(e[2]);
   if(k==1)ok++;else if(k==2)bad++;else info++;}
  logSummary.setText("✓ "+ok+" sukses   ✕ "+bad+" gagal   • "
   +info+" info   •   "+logEntries.size()+" aktivitas");
  int shown=0;
  for(int i=logEntries.size()-1;i>=0&&shown<120;i--){
   String[] e=logEntries.get(i);int k=Integer.parseInt(e[2]);
   if(logFilter==1&&k!=1)continue;
   if(logFilter==2&&k!=2)continue;
   if(logFilter==3&&k!=0)continue;
   if(!logQuery.isEmpty()&&!e[1].toLowerCase().contains(logQuery))continue;
   shown++;
   LinearLayout c=col();c.setBackground(round(CARD,16,LINE));
   c.setPadding(dp(14),dp(10),dp(14),dp(10));
   LinearLayout.LayoutParams lp=new LinearLayout.LayoutParams(-1,-2);
   lp.setMargins(0,dp(4),0,dp(4));c.setLayoutParams(lp);
   LinearLayout r=row();
   TextView ic=tv(k==2?"✕":k==1?"✓":"i",14,
    k==2?RED:k==1?GREEN:BLUE,true);ic.setGravity(17);
   ic.setBackground(round(k==2?0xFFFEE2E2:k==1?0xFFDCFCE7:0xFFDBEAFE,10,0));
   r.addView(ic,new LinearLayout.LayoutParams(dp(36),dp(36)));
   LinearLayout tx=col();tx.setPadding(dp(10),0,0,0);
   tx.setLayoutParams(new LinearLayout.LayoutParams(0,-2,1));
   String msg=e[1];
   tx.addView(tv(msg,13,INK,true));
   tx.addView(tv(e[0]+" • "+(k==2?"Gagal":k==1?"Sukses":"Info"),
    11,MUT,false));
   r.addView(tx);c.addView(r);
   final String full=e[0]+" "+msg;
   c.setOnClickListener(v->new AlertDialog.Builder(this)
    .setTitle("Detail aktivitas").setMessage(full)
    .setPositiveButton("Salin",(d,w)->{ClipboardManager cm=
     (ClipboardManager)getSystemService(CLIPBOARD_SERVICE);
     cm.setPrimaryClip(ClipData.newPlainText("log",full));
     Toast.makeText(this,"Log disalin",0).show();})
    .setNegativeButton("Tutup",null).show());
   logCards.addView(c);}
  if(shown==0){TextView e=tv(logEntries.isEmpty()
    ?"Belum ada aktivitas. Tekan START, hasilnya muncul di sini."
    :"Tidak ada aktivitas di filter ini.",13,MUT,false);
   e.setBackground(round(CARD,16,LINE));
   e.setPadding(dp(14),dp(14),dp(14),dp(14));logCards.addView(e);}}
 void refreshLogNow(){try{File f=new File(getFilesDir(),"bot.log");
   if(f.exists()&&f.length()!=lastLogLen){lastLogLen=f.length();
    RandomAccessFile raf=new RandomAccessFile(f,"r");
    long from=Math.max(0,raf.length()-64000);raf.seek(from);
    byte[] buf=new byte[(int)(raf.length()-from)];
    raf.readFully(buf);raf.close();
    String raw=new String(buf,StandardCharsets.UTF_8);
    logEntries.clear();
    for(String line:raw.split("\n")){String cc=cleanLog(line);
     if(cc.length()<3)continue;
     java.util.regex.Matcher m=java.util.regex.Pattern
      .compile("^\\[(\\d{2}:\\d{2}(?::\\d{2})?)\\]\\s*(.*)$").matcher(cc);
     if(m.matches()){String msg=m.group(2).trim();
      if(msg.length()>2)logEntries.add(new String[]{m.group(1),msg,
       String.valueOf(logKind(msg))});}
     else if(cc.startsWith("Traceback")||cc.startsWith("File \"")
      ||cc.matches("^[A-Za-z_.]+(Error|Exception):.*")){
      logEntries.add(new String[]{"--:--",cc,"2"});}
     else if(!logEntries.isEmpty()&&cc.length()>3){
      String[] last=logEntries.get(logEntries.size()-1);
      last[1]=last[1]+" "+cc;}}
    renderLogCards();}
  }catch(Exception ignored){}}
 void tick(){syncRunning();if(curPanel==2)refreshLogNow();
  h.postDelayed(this::tick,3000);}
}
