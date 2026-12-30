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
 static final int BG=0xFFF6F7F9, INK=0xFF111827, MUT=0xFF64748B,
  CARD=0xFFFFFFFF, LINE=0xFFE5E7EB, GREEN=0xFF16A34A, RED=0xFFDC2626,
  BLUE=0xFF6558E8, PURPLE=0xFF6558E8, AMBER=0xFFD97706, NAVY=0xFF111827;
 EditText igCookie,prToken,igUser,logSearch,queueSearch,histSearch;
 TextView headerSub,heroBalance,heroSync,statusPill,heartbeatView,detailView;
 TextView bgNotif,bgBattery,bgService,bgOem,budgetFollow,budgetLike;
 TextView freezeBeku,freezeSiap,freezeNext,logSummary,step1Status,step2Status,wdStatusView,wdServerView;
 TextView[] statVals=new TextView[4],statSubs=new TextView[4];
 TextView[] walletVals=new TextView[4],walletSubs=new TextView[4];
 TextView[] workerVals=new TextView[4],workerSubs=new TextView[4];
 TextView homeWorkerState,homeWorkerDetail,alertBadge,queueCount,histCount;
 TextView modeChip,homeModeChip; Button queueExpandBtn; boolean queueExpanded=false; JSONArray queueCache;
 LinearLayout queuePreview,queueCards,workerCards,historyCards,recentCards;
 Button homePauseBtn,workerPauseBtn;
 Button[] queueFilterBtns=new Button[4],histFilterBtns=new Button[4];
 int queueFilter=0,histFilter=0; String queueQuery="",histQuery="";
 Switch swBrutal,swTanpaLike,swManasin,swAutoWd,swPrOn,swIgOn;
 ProgressBar wdBar; Handler h=new Handler(Looper.getMainLooper());
 ScrollView[] panels=new ScrollView[5]; Button[] navBtns=new Button[5];
 Button[] speedBtns=new Button[5],modeBtns=new Button[3],logFilterBtns=new Button[4];
 int customJedaMin=20,customJedaMax=45,logShownCap=120; long logReadBytes=512000; Button logMoreBtn;
 LinearLayout logCards,profileCards,accountTabs;
 TextView accountPanel;
 int speedIdx=1,modeIdx=0,curPanel=0,logFilter=0;
 String logQuery=""; List<String[]> logEntries=new ArrayList<>();
 boolean loadingSettings=false,dashBusy=false,pendingStart=false;
 // v4.0: thread bg ber-cap, save setting serial, hasil basi
 // ditolak sequence, run manual satu lock dengan Auto.
 java.util.concurrent.ExecutorService bgPool=
  java.util.concurrent.Executors.newFixedThreadPool(6);
 java.util.concurrent.ExecutorService settingsExec=
  java.util.concurrent.Executors.newSingleThreadExecutor();
 int dashSeq=0,queueSeq=0,histSeq=0,workerSeq=0,alertsSeq=0,
  profilesSeq=0,settingsSeq=0,saveSeq=0,manualSeq=0;
 boolean alertsBusy=false,workerBusy=false;
 boolean manualBusy=false; String manualLabel="";
 boolean settingsLoaded=false; String settingsProfile="";
 int histCap=200; Button histMoreBtn;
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
  }catch(Exception e){String m=e.getMessage();
   // v4.0 error bridge diteruskan apa adanya ke UI.
   return "Gagal: "+(m==null?e.toString()
    :m.length()>600?m.substring(0,600):m);}}
 JSONObject pyJson(String fn,Object... args)throws Exception{
  String r=py(fn,args);String t=r==null?"":r.trim();
  if(!t.startsWith("{"))throw new Exception(r);
  return new JSONObject(t);}
 void toast(String s){Toast.makeText(this,s,Toast.LENGTH_LONG).show();}
 void bg(Runnable r){bgPool.execute(r);}
 boolean anyRunning(){return BotService.isRunning()||manualBusy;}
 String runningLabel(){return BotService.isRunning()?"Auto"
  :manualBusy?manualLabel:"";}
 void updateModeChip(){String[] sp={"Kilat 5–15s","Brutal 15–30s","Cepat 45–90s","Aman 120–240s",
   "Custom "+customJedaMin+"–"+customJedaMax+"s"};
  String[] md={"Mix","Follow only","Like only"};
  String t="MODE AKTIF: "+sp[speedIdx]+" • "+md[modeIdx]+" • IG saja"
   +(swBrutal!=null&&swBrutal.isChecked()?" • Brutal+Awet":"")
   +"  › ketuk buat ubah";
  if(modeChip!=null)modeChip.setText(t);
  if(homeModeChip!=null)homeModeChip.setText(t);}

 protected void onCreate(Bundle b){super.onCreate(b);
  LinearLayout root=col();root.setBackgroundColor(BG);
  FrameLayout content=new FrameLayout(this);
  LinearLayout[] bodies=new LinearLayout[5];
  for(int i=0;i<5;i++){panels[i]=new ScrollView(this);
   panels[i].setFillViewport(true);
   bodies[i]=col();bodies[i].setPadding(dp(18),dp(18),dp(18),dp(24));
   panels[i].addView(bodies[i]);content.addView(panels[i]);}
  root.addView(content,new LinearLayout.LayoutParams(-1,0,1));
  LinearLayout nav=row();nav.setBackground(round(NAVY,22,0));
  nav.setPadding(dp(6),dp(6),dp(6),dp(6));
  LinearLayout.LayoutParams nlp=new LinearLayout.LayoutParams(-1,-2);
  nlp.setMargins(dp(14),dp(4),dp(14),dp(14));root.addView(nav,nlp);
  String[] navNames={"⌂ Home","☰ Tasks","⚙ Worker","↺ Riwayat","◎ Saldo"};
  for(int i=0;i<5;i++){navBtns[i]=btn(navNames[i],NAVY,0xFF94A3B8);
   navBtns[i].setTextSize(12);final int k=i;
   navBtns[i].setOnClickListener(v->showPanel(k));
   nav.addView(navBtns[i],new LinearLayout.LayoutParams(0,-2,1));}
  setContentView(root);
  buildDashboard(bodies[0]);buildMode(bodies[1]);buildWorker(bodies[2]);
  buildAktivitas(bodies[3]);buildAkun(bodies[4]);
  CompoundButton.OnCheckedChangeListener tog=(v,on)->{
   if(!loadingSettings)saveSettings(
    "Pengaturan tersimpan, berlaku tugas berikutnya");};
  swBrutal.setOnCheckedChangeListener(tog);
  swTanpaLike.setOnCheckedChangeListener(tog);
  swManasin.setOnCheckedChangeListener(tog);
  swAutoWd.setOnCheckedChangeListener(tog);
  CompoundButton.OnCheckedChangeListener tog2=(v,on)->{
   if(loadingSettings)return;
   saveSettings((v==swPrOn?"Token pr.social ":"Cookie IG ")
    +(on?"DIAKTIFKAN":"DINONAKTIFKAN (tidak dihapus, bot "
      +"berhenti di titik cek berikutnya)"));};
  swPrOn.setOnCheckedChangeListener(tog2);
  swIgOn.setOnCheckedChangeListener(tog2);
  lockSettingsControls(false);
  showPanel(b!=null?b.getInt("panel",0):0);
  bg(()->py("bot_status",getFilesDir().getAbsolutePath())); // panaskan Python
  loadDashCache();loadSettings();refreshDash(false);refreshAlerts();
  h.postDelayed(this::refreshProfiles,1200);
  h.postDelayed(this::tick,1000);
 }

 void buildDashboard(LinearLayout d){
  d.addView(tv("CONTROL CENTER  •  Workspace / Overview",11,PURPLE,true));
  String tgl=new SimpleDateFormat("EEE, d MMM yyyy",new Locale("id","ID"))
   .format(new Date());
  d.addView(tv(tgl,12,MUT,false));
  LinearLayout head=screenHead(d,"prbot","","J");
  headerSub=(TextView)((LinearLayout)head.getChildAt(1)).getChildAt(1);
  headerSub.setText("utama");
  Button refresh=btn("↻",0xFFEEF2FF,BLUE);refresh.setTextSize(18);
  head.addView(refresh,new LinearLayout.LayoutParams(dp(44),dp(44)));
  refresh.setOnClickListener(v->{toast("Memuat dashboard…");refreshDash(true);
   refreshQueue();refreshWorker();refreshHistory();refreshAlerts();});
  alertBadge=btn("🔔",0xFFEEF2FF,BLUE);alertBadge.setTextSize(15);
  head.addView(alertBadge,new LinearLayout.LayoutParams(dp(44),dp(44)));
  alertBadge.setOnClickListener(v->showAlerts());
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
  homeModeChip=tv("MODE AKTIF: …",12,PURPLE,true);
  homeModeChip.setBackground(round(0xFFEEF2FF,14,LINE));
  homeModeChip.setPadding(dp(12),dp(10),dp(12),dp(10));
  homeModeChip.setOnClickListener(v->showPanel(1));d.addView(homeModeChip);
  // stat 2x2
  String[] labels={"TOTAL SALDO","HARI INI","TASK SELESAI (PAID)","MENUNGGU REVIEW"};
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
  section(d,"Worker monitor");
  LinearLayout wc=card(d);
  homeWorkerState=tv("Berhenti",16,INK,true);wc.addView(homeWorkerState);
  homeWorkerDetail=tv("task sesi 0 • uptime 0m",12,MUT,false);
  wc.addView(homeWorkerDetail);
  LinearLayout wr=row();
  homePauseBtn=btn("⏸ Pause",CARD,AMBER);
  Button wDetail=btn("Detail worker",PURPLE,Color.WHITE);
  wr.addView(homePauseBtn,new LinearLayout.LayoutParams(0,-2,1));
  wr.addView(wDetail,new LinearLayout.LayoutParams(0,-2,1));wc.addView(wr);
  homePauseBtn.setOnClickListener(v->togglePause());
  wDetail.setOnClickListener(v->showPanel(2));
  LinearLayout qh=row();
  TextView qt=tv("Antrean task",15,INK,true);
  qt.setLayoutParams(new LinearLayout.LayoutParams(0,-2,1));qh.addView(qt);
  Button qAll=btn("Lihat semua →",CARD,PURPLE);qh.addView(qAll);
  qAll.setOnClickListener(v->showPanel(1));d.addView(qh);
  queuePreview=col();d.addView(queuePreview);
  LinearLayout rh=row();
  TextView rt=tv("Aktivitas terbaru",15,INK,true);
  rt.setLayoutParams(new LinearLayout.LayoutParams(0,-2,1));rh.addView(rt);
  Button rAll=btn("Semua →",CARD,PURPLE);rh.addView(rAll);
  rAll.setOnClickListener(v->showPanel(3));d.addView(rh);
  recentCards=col();d.addView(recentCards);
  Button kelola=btn("Kelola saldo / Lihat transaksi",CARD,PURPLE);
  d.addView(kelola);kelola.setOnClickListener(v->showPanel(4));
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
  d.addView(tv("CONTROL CENTER  •  Workspace / Mode & Task Center",11,PURPLE,true));
  screenHead(d,"Mode & Task Center","mode di atas, antrean IG di bawah","☰");
  modeChip=tv("MODE AKTIF: …",12,PURPLE,true);
  modeChip.setBackground(round(0xFFEEF2FF,14,LINE));
  modeChip.setPadding(dp(12),dp(10),dp(12),dp(10));d.addView(modeChip);
  section(d,"Mode & Kecepatan (tersimpan langsung)");
  section(d,"Kecepatan");
  segRow(d,speedBtns,new String[]{"Kilat\n5–15s","Brutal\n15–30s",
   "Cepat\n45–90s","Aman\n120–240s","Custom"},new View.OnClickListener[]{
   v->{if(!settingsLoaded){toast(settingsLockMsg());return;}speedIdx=0;paintSeg(speedBtns,0);saveSettings("Kilat 5-15 detik, berlaku tugas berikutnya");},
   v->{if(!settingsLoaded){toast(settingsLockMsg());return;}speedIdx=1;paintSeg(speedBtns,1);saveSettings("Brutal 15-30 detik, berlaku tugas berikutnya");},
   v->{if(!settingsLoaded){toast(settingsLockMsg());return;}speedIdx=2;paintSeg(speedBtns,2);saveSettings("Cepat 45-90 detik, berlaku tugas berikutnya");},
   v->{if(!settingsLoaded){toast(settingsLockMsg());return;}speedIdx=3;paintSeg(speedBtns,3);saveSettings("Aman 120-240 detik, berlaku tugas berikutnya");},
   v->customJedaDialog()});
  paintSeg(speedBtns,speedIdx);
  section(d,"Mode aksi");
  segRow(d,modeBtns,new String[]{"Mix","Follow only","Like only"},
   new View.OnClickListener[]{
   v->{if(!settingsLoaded){toast(settingsLockMsg());return;}modeIdx=0;paintSeg(modeBtns,0);saveSettings("Mode Mix, berlaku tugas berikutnya");},
   v->{if(!settingsLoaded){toast(settingsLockMsg());return;}modeIdx=1;paintSeg(modeBtns,1);saveSettings("Mode Follow only, berlaku tugas berikutnya");},
   v->{if(!settingsLoaded){toast(settingsLockMsg());return;}modeIdx=2;paintSeg(modeBtns,2);saveSettings("Mode Like only, berlaku tugas berikutnya");}});
  paintSeg(modeBtns,modeIdx);
  section(d,"Pengaturan bot");
  LinearLayout c=card(d);
  swBrutal=sw();toggleRow(c,"Brutal + Awet",
   "budget maks follow 65/jam • like 60/jam (ramp akun baru lebih kecil, cap asli di kartu Budget)",swBrutal);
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
  section(d,"Fitur Termux (fungsi core sama)");
  LinearLayout fr1=row();
  Button fOne=btn("▶ 1 tugas",CARD,INK);
  Button fLoop=btn("Loop 5 tugas",CARD,INK);
  fr1.addView(fOne,new LinearLayout.LayoutParams(0,-2,1));
  fr1.addView(fLoop,new LinearLayout.LayoutParams(0,-2,1));d.addView(fr1);
  LinearLayout fr2=row();
  Button fDry=btn("Dry-run",CARD,INK);
  Button fInfo=btn("Info akun",CARD,INK);
  Button fOut=btn("Logout",CARD,RED);
  fr2.addView(fDry,new LinearLayout.LayoutParams(0,-2,1));
  fr2.addView(fInfo,new LinearLayout.LayoutParams(0,-2,1));
  fr2.addView(fOut,new LinearLayout.LayoutParams(0,-2,1));d.addView(fr2);
  fOne.setOnClickListener(v->termuxFeature("run_one_bridge","Jalankan 1 tugas",true));
  fLoop.setOnClickListener(v->termuxFeature("run_loop_bridge","Loop 5 tugas",true));
  fDry.setOnClickListener(v->termuxFeature("dry_run_bridge","Dry-run",false));
  fInfo.setOnClickListener(v->termuxFeature("info_akun_bridge","Info akun",false));
  fOut.setOnClickListener(v->new AlertDialog.Builder(this)
   .setTitle("Logout profil aktif?")
   .setMessage("Config lokal profil aktif dihapus dari HP (token+cookie). Profil lain aman. Setup ulang buat jalan lagi.")
   .setPositiveButton("Logout",(dlg,w)->termuxFeature(
     "logout_bridge","Logout",true))
   .setNegativeButton("Batal",null).show());
  section(d,"Antrean task IG");
  queueCount=tv("Memuat antrean…",12,MUT,true);d.addView(queueCount);
  LinearLayout qsr=row();
  queueSearch=field("⌕ Cari task / akun / ID…",false);
  qsr.addView(queueSearch,new LinearLayout.LayoutParams(0,-2,1));
  Button qcari=btn("Cari",PURPLE,Color.WHITE);qsr.addView(qcari);d.addView(qsr);
  qcari.setOnClickListener(v->{queueQuery=queueSearch.getText().toString()
   .toLowerCase();queueExpanded=false;refreshQueue();});
  segRow(d,queueFilterBtns,new String[]{"Semua","Follow","Like","Pending"},
   new View.OnClickListener[]{
   v->{queueFilter=0;paintSeg(queueFilterBtns,0);queueExpanded=false;refreshQueue();},
   v->{queueFilter=1;paintSeg(queueFilterBtns,1);queueExpanded=false;refreshQueue();},
   v->{queueFilter=2;paintSeg(queueFilterBtns,2);queueExpanded=false;refreshQueue();},
   v->{queueFilter=3;paintSeg(queueFilterBtns,3);queueExpanded=false;refreshQueue();}});
  paintSeg(queueFilterBtns,0);
  queueCards=col();d.addView(queueCards);
  queueExpandBtn=btn("Tampilkan semua",CARD,PURPLE);
  queueExpandBtn.setVisibility(View.GONE);d.addView(queueExpandBtn);
  queueExpandBtn.setOnClickListener(v->{queueExpanded=!queueExpanded;
   renderQueue();});
  d.addView(tv("Antrean read-only: slot direbut banyak bot, ambil manual "
   +"rawan hangus. Bot ambil sendiri sesuai mode di atas.",11,MUT,false));
  updateModeChip();
 }
 TextView budgetCard(LinearLayout r,String label,boolean first){
  LinearLayout c=col();c.setBackground(round(CARD,18,LINE));
  c.setPadding(dp(16),dp(12),dp(16),dp(12));
  c.addView(tv(label,11,MUT,true));
  TextView v=tv("-/-",26,INK,true);c.addView(v);
  LinearLayout.LayoutParams lp=new LinearLayout.LayoutParams(0,-2,1);
  lp.setMargins(first?0:dp(6),dp(6),first?dp(6):0,dp(6));
  r.addView(c,lp);return v;}

 void buildWorker(LinearLayout d){
  d.addView(tv("CONTROL CENTER  •  Workspace / Worker",11,PURPLE,true));
  screenHead(d,"Worker Monitor","status komponen asli, bukan Ready palsu","⚙");
  String[] labels={"PROFIL AKTIF","STATUS","BERHASIL SESI","GAGAL SESI"};
  for(int rI=0;rI<2;rI++){LinearLayout r=row();
   for(int cI=0;cI<2;cI++){int i=rI*2+cI;
    LinearLayout c=col();c.setBackground(round(CARD,18,LINE));
    c.setPadding(dp(16),dp(12),dp(16),dp(12));
    c.addView(tv(labels[i],11,MUT,true));
    workerVals[i]=tv("-",22,INK,true);c.addView(workerVals[i]);
    workerSubs[i]=tv("",11,MUT,false);c.addView(workerSubs[i]);
    LinearLayout.LayoutParams lp=new LinearLayout.LayoutParams(0,-2,1);
    lp.setMargins(cI==0?0:dp(6),dp(6),cI==0?dp(6):0,dp(6));
    r.addView(c,lp);}
   d.addView(r);}
  LinearLayout wr=row();
  workerPauseBtn=btn("⏸ Pause worker",CARD,AMBER);
  Button wref=btn("↻ Refresh status",PURPLE,Color.WHITE);
  wr.addView(workerPauseBtn,new LinearLayout.LayoutParams(0,-2,1));
  wr.addView(wref,new LinearLayout.LayoutParams(0,-2,1));d.addView(wr);
  workerPauseBtn.setOnClickListener(v->togglePause());
  wref.setOnClickListener(v->{toast("Cek ulang status worker + sesi…");
   refreshWorker();refreshDash(true);refreshAlerts();});
  LinearLayout sr=row();
  Button start=btn("▶ START",GREEN,Color.WHITE);
  Button stop=btn("■ STOP",CARD,RED);
  sr.addView(start,new LinearLayout.LayoutParams(0,-2,1));
  sr.addView(stop,new LinearLayout.LayoutParams(0,-2,1));d.addView(sr);
  start.setOnClickListener(v->startBot());
  stop.setOnClickListener(v->stopBot());
  section(d,"Komponen");
  workerCards=col();d.addView(workerCards);
 }
 void buildAktivitas(LinearLayout d){
  d.addView(tv("CONTROL CENTER  •  Workspace / Riwayat",11,PURPLE,true));
  LinearLayout head=screenHead(d,"Riwayat","tabel aktivitas + log bersih","↺");
  Button copyTop=btn("⧉",0xFFEEF2FF,BLUE);copyTop.setTextSize(16);
  head.addView(copyTop,new LinearLayout.LayoutParams(dp(44),dp(44)));
  copyTop.setOnClickListener(v->copyLog());
  histCount=tv("Memuat riwayat…",12,MUT,true);d.addView(histCount);
  Button syncNow=btn("↻ SINKRON SEKARANG (server)",PURPLE,Color.WHITE);
  d.addView(syncNow);
  syncNow.setOnClickListener(v->{toast("Sinkron server…");lastDash=0;
   refreshDash(true);bg(()->{String rr=py("sync_json",
     getFilesDir().getAbsolutePath(),true);
    h.post(()->{if(rr!=null&&rr.contains("\"error\""))
      toast("Sinkron: "+rr);
     refreshHistory();});});});
  LinearLayout hsr=row();
  histSearch=field("⌕ Cari aktivitas / akun / ID…",false);
  hsr.addView(histSearch,new LinearLayout.LayoutParams(0,-2,1));
  Button hcari=btn("Cari",PURPLE,Color.WHITE);hsr.addView(hcari);d.addView(hsr);
  hcari.setOnClickListener(v->{histQuery=histSearch.getText().toString()
   .toLowerCase();histCap=200;refreshHistory();});
  segRow(d,histFilterBtns,new String[]{"Semua","Berhasil","Pending","Gagal"},
   new View.OnClickListener[]{
   v->{histFilter=0;paintSeg(histFilterBtns,0);histCap=200;refreshHistory();},
   v->{histFilter=1;paintSeg(histFilterBtns,1);histCap=200;refreshHistory();},
   v->{histFilter=2;paintSeg(histFilterBtns,2);histCap=200;refreshHistory();},
   v->{histFilter=3;paintSeg(histFilterBtns,3);histCap=200;refreshHistory();}});
  paintSeg(histFilterBtns,0);
  historyCards=col();d.addView(historyCards);
  histMoreBtn=btn("Muat riwayat lebih banyak",CARD,PURPLE);
  histMoreBtn.setVisibility(View.GONE);d.addView(histMoreBtn);
  histMoreBtn.setOnClickListener(v->{
   histCap=Math.min(2000,histCap+200);refreshHistory();});
  Button exp=btn("⬇ Export CSV ke Download",NAVY,Color.WHITE);
  LinearLayout.LayoutParams elp=new LinearLayout.LayoutParams(-1,-2);
  elp.setMargins(0,dp(10),0,dp(10));d.addView(exp,elp);
  exp.setOnClickListener(v->exportCsv());
  section(d,"Log aktivitas (log bot di HP ini)");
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
  logMoreBtn=btn("Muat log lebih lama",CARD,PURPLE);d.addView(logMoreBtn);
  logMoreBtn.setOnClickListener(v->{
   logShownCap=Math.min(600,logShownCap+240);
   logReadBytes=Math.min(2000000L,logReadBytes*4);
   lastLogLen=-1;refreshLogNow();});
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
 void copyLog(){
  // v4.0 copy log ber-cap 200KB ekor, label jujur kalau kepotong.
  String txt="";boolean truncated=false;
  try{File f=new File(getFilesDir(),"bot.log");
   long len=f.length();long cap=200000L;
   RandomAccessFile raf=new RandomAccessFile(f,"r");
   long from=Math.max(0,len-cap);raf.seek(from);
   byte[] buf=new byte[(int)(len-from)];raf.readFully(buf);
   raf.close();truncated=from>0;
   txt=new String(buf,StandardCharsets.UTF_8);}
  catch(Exception ignored){}
  if(txt.isEmpty()){StringBuilder sb=new StringBuilder();
   for(String[] e:logEntries)sb.append("[").append(e[0]).append("] ")
    .append(e[1]).append("\n");txt=sb.toString();}
  ClipboardManager cm=(ClipboardManager)getSystemService(CLIPBOARD_SERVICE);
  cm.setPrimaryClip(ClipData.newPlainText("log prbot",txt));
  toast("Log disalin ("+txt.length()+" karakter"
   +(truncated?", 200KB terakhir saja":"")+")");}

 void buildAkun(LinearLayout d){
  d.addView(tv("CONTROL CENTER  •  Workspace / Saldo & Akun",11,PURPLE,true));
  screenHead(d,"Saldo & Akun","wallet, profil & setup terpisah","◎");
  // v4.2 tab Akun terpisah: satu tab = satu akun/profil,
  // config/log/saldo/status/setting tidak nyampur antar tab.
  section(d,"Tab Akun");
  HorizontalScrollView hsv=new HorizontalScrollView(this);
  hsv.setHorizontalScrollBarEnabled(false);
  accountTabs=row();hsv.addView(accountTabs);d.addView(hsv);
  LinearLayout ap=card(d);
  accountPanel=tv("Memuat akun…",13,INK,false);ap.addView(accountPanel);
  LinearLayout aacts=row();
  Button aRun=btn("▶ JALANKAN",GREEN,Color.WHITE);
  Button aSetup=btn("SETUP akun ini",CARD,INK);
  aacts.addView(aRun,new LinearLayout.LayoutParams(0,-2,1));
  aacts.addView(aSetup,new LinearLayout.LayoutParams(0,-2,1));
  ap.addView(aacts);
  aRun.setOnClickListener(v->startBot());
  aSetup.setOnClickListener(v->toast(
   "Setup di bawah hanya buat tab akun aktif ini"));
  d.addView(tv("Satu akun jalan dalam satu waktu. Ganti tab saat "
   +"jalan wajib STOP dulu.",11,MUT,false));
  String[] wlabels={"TOTAL SALDO","PENDING REVIEW $","TOTAL DITARIK","HARI INI"};
  for(int rI=0;rI<2;rI++){LinearLayout r=row();
   for(int cI=0;cI<2;cI++){int i=rI*2+cI;
    LinearLayout c=col();c.setBackground(round(CARD,18,LINE));
    c.setPadding(dp(16),dp(12),dp(16),dp(12));
    c.addView(tv(wlabels[i],11,MUT,true));
    walletVals[i]=tv("$-",22,INK,true);c.addView(walletVals[i]);
    walletSubs[i]=tv("",11,MUT,false);c.addView(walletSubs[i]);
    LinearLayout.LayoutParams lp=new LinearLayout.LayoutParams(0,-2,1);
    lp.setMargins(cI==0?0:dp(6),dp(6),cI==0?dp(6):0,dp(6));
    r.addView(c,lp);}
   d.addView(r);}
  LinearLayout fr=row();
  freezeBeku=budgetCard(fr,"BEKU 24–48 JAM",true);
  freezeSiap=budgetCard(fr,"SIAP WD",false);d.addView(fr);
  freezeNext=tv("estimasi ledger",11,MUT,false);d.addView(freezeNext);
  Button wd=btn("Withdraw Sekarang",NAVY,Color.WHITE);
  LinearLayout.LayoutParams wlp=new LinearLayout.LayoutParams(-1,-2);
  wlp.setMargins(0,dp(10),0,dp(10));d.addView(wd,wlp);
  wd.setOnClickListener(v->confirmWithdraw());
  // v2.6 kartu STATUS WD SERVER: pill status + jumlah/metode +
  // jam submit/cek terakhir/cek berikutnya, dari vonis server.
  LinearLayout wsc=card(d);
  wsc.addView(tv("STATUS WD SERVER",11,MUT,true));
  wdServerView=tv("● BELUM TERDETEKSI — tekan CEK STATUS WD SEKARANG",14,AMBER,true);
  wsc.addView(wdServerView);
  Button wdCheck=btn("CEK STATUS WD SEKARANG",BLUE,Color.WHITE);
  LinearLayout.LayoutParams wclp=new LinearLayout.LayoutParams(-1,-2);
  wclp.setMargins(0,dp(10),0,dp(2));wsc.addView(wdCheck,wclp);
  wdCheck.setOnClickListener(v->checkWdNow());
  wsc.addView(tv("Auto-WD belum terbukti live (endpoint submit belum terpetakan). WD manual Wallet jalur pasti.",11,AMBER,false));
  wdStatusView=tv("Status WD terakhir: -",12,MUT,false);d.addView(wdStatusView);
  Button wdCopy=btn("Salin detail WD",CARD,INK);d.addView(wdCopy);
  wdCopy.setOnClickListener(v->{ClipboardManager cm=
   (ClipboardManager)getSystemService(CLIPBOARD_SERVICE);
   cm.setPrimaryClip(ClipData.newPlainText("wd prbot",
    wdStatusView.getText().toString()));toast("Detail WD disalin");});
  Button wdReset=btn("Reset blokir/cooldown WD",CARD,INK);d.addView(wdReset);
  wdReset.setOnClickListener(v->new AlertDialog.Builder(this)
   .setTitle("Reset blokir/cooldown WD?")
   .setMessage("Pakai sesudah masalah (2FA/email/alamat) beres manual di web pr.social. WD pending tetap ditahan anti dobel.")
   .setPositiveButton("Reset",(dlg,w)->bg(()->{
    String rr=py("reset_wd",getFilesDir().getAbsolutePath());
    h.post(()->{toast(rr);refreshDash(true);});}))
   .setNegativeButton("Batal",null).show());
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
  savePr.setOnClickListener(v->{
   if(anyRunning()){toast("STOP "+runningLabel()
    +" dulu sebelum Setup (anti ganti token tengah tugas)");return;}
   step1Status.setText("MENYIMPAN…");
   String tok=prToken.getText().toString();
   bg(()->{String rr=py("setup_pr",getFilesDir().getAbsolutePath(),tok);
    h.post(()->{toast(rr);
     // kolom dikosongkan hanya sesudah simpan sukses
     if(rr.contains("tersimpan")||rr.contains("tetap dipakai"))
      prToken.setText("");
     loadSettings();refreshDash(true);});});});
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
  saveIg.setOnClickListener(v->{
   if(anyRunning()){toast("STOP "+runningLabel()
    +" dulu sebelum Setup (anti ganti cookie tengah tugas)");return;}
   step2Status.setText("MENYIMPAN…");
   String ck=igCookie.getText().toString(),us=igUser.getText().toString();
   bg(()->{String rr=py("setup_ig",getFilesDir().getAbsolutePath(),ck,us);
    h.post(()->{toast(rr);
     if(rr.contains("tersimpan")||rr.contains("tetap dipakai"))
      igCookie.setText("");
     loadSettings();refreshDash(true);});});});
  Button cek=btn("Cek Sesi Semuanya",BLUE,Color.WHITE);
  LinearLayout.LayoutParams clp=new LinearLayout.LayoutParams(-1,-2);
  clp.setMargins(0,dp(10),0,dp(6));d.addView(cek,clp);
  cek.setOnClickListener(v->{toast("Cek sesi pr.social + IG…");
   bg(()->{String cc=py("check_session",getFilesDir().getAbsolutePath());
    h.post(()->{toast(cc);refreshDash(true);refreshProfiles();});});});
  String ver="4.2";
  try{ver=getPackageManager().getPackageInfo(
    getPackageName(),0).versionName;}catch(Exception ignored){}
  d.addView(tv("Rename / hapus / reset suspend per profil di kartu profil di atas. "
   +"Versi "+ver+": tab Akun terpisah per profil (config/log/saldo/status/setting sendiri-sendiri, satu akun jalan dalam satu waktu, ganti tab wajib STOP), Kilat v4.1, Auto-WD belum terverifikasi live. Update install menimpa, config aman.",
   11,MUT,false));
 }

 void showPanel(int k){curPanel=k;
  for(int i=0;i<5;i++){panels[i].setVisibility(i==k?View.VISIBLE:View.GONE);
   navBtns[i].setBackground(round(i==k?0xFF1F2937:NAVY,16,0));
   navBtns[i].setTextColor(i==k?Color.WHITE:0xFF94A3B8);}
  syncRunning();refreshDash(false);refreshAlerts();
  if(k==4)refreshProfiles();
  if(k==0){refreshDash(false);refreshQueue();refreshWorker();
   refreshHistory();refreshAlerts();}
  if(k==1)refreshQueue();
  if(k==2)refreshWorker();
  if(k==3){refreshHistory();refreshLogNow();}}
 void toggleEye(EditText e){
  boolean hidden=(e.getInputType()&InputType.TYPE_TEXT_VARIATION_PASSWORD)!=0;
  e.setInputType(InputType.TYPE_CLASS_TEXT|(hidden
   ?InputType.TYPE_TEXT_VARIATION_VISIBLE_PASSWORD
   :InputType.TYPE_TEXT_VARIATION_PASSWORD));
  e.setSelection(e.getText().length());}
 protected void onResume(){super.onResume();syncRunning();refreshDash(false);refreshAlerts();}
 protected void onDestroy(){h.removeCallbacksAndMessages(null);
  super.onDestroy();}
 protected void onSaveInstanceState(Bundle out){
  super.onSaveInstanceState(out);out.putInt("panel",curPanel);}

 String jam(long ms){return ms<=0?"-":new SimpleDateFormat("HH:mm:ss",
  Locale.US).format(new Date(ms));}
 boolean isPaused(){return new File(getFilesDir(),"pause.flag").exists();}
 void syncRunning(){
  boolean running=BotService.isRunning();
  boolean paused=isPaused();
  String pauseTxt=paused?"▶ Resume":"⏸ Pause";
  if(homePauseBtn!=null)homePauseBtn.setText(pauseTxt);
  if(workerPauseBtn!=null)
   workerPauseBtn.setText(paused?"▶ Resume worker":"⏸ Pause worker");
  if(homeWorkerState!=null)homeWorkerState.setText(
   running?(paused?"⏸ Paused":"● Running")
   :manualBusy?"● "+manualLabel:"Berhenti");
  SharedPreferences p=getSharedPreferences("botrun",0);
  boolean desired=p.getBoolean("desired",false);
  File log=new File(getFilesDir(),"bot.log");
  long lastAct=log.exists()?log.lastModified():0;
  long started=p.getLong("startedAt",0);
  if(running&&paused){
   statusPill.setText("⏸ PAUSE — SERVICE HIDUP");
   statusPill.setBackground(round(AMBER,20,0));
   heartbeatView.setText("Grind dijeda. Aktivitas terakhir "+jam(lastAct)
    +". Tekan Resume buat lanjut.");
   bgService.setText("PAUSE");bgService.setTextColor(AMBER);
  }else if(running){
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

 void paintWdServer(JSONObject wd){
  if(wd==null||wdServerView==null)return;
  String st=wd.optString("server_status","BELUM TERDETEKSI");
  int col=st.equals("PAID")?GREEN:st.equals("DITOLAK")?RED:AMBER;
  String txt="● "+st
   +(wd.isNull("server_amount")?""
     :String.format(Locale.US,"  $%.2f",wd.optDouble("server_amount")))
   +(wd.optString("server_method","").isEmpty()?""
     :"  "+wd.optString("server_method"))
   +(wd.optString("server_submit_wib","").isEmpty()?""
     :"\nSubmit: "+wd.optString("server_submit_wib")+" WIB")
   +(wd.optString("server_checked_wib","").isEmpty()?""
     :"\nCek terakhir: "+wd.optString("server_checked_wib")+" WIB")
   +(wd.optString("server_next_check_wib","").isEmpty()?""
     :"\nCek berikutnya: "+wd.optString("server_next_check_wib")+" WIB")
   +(wd.optString("server_detail","").isEmpty()?""
     :"\n"+wd.optString("server_detail"));
  wdServerView.setText(txt);wdServerView.setTextColor(col);}
 void checkWdNow(){toast("Cek status WD ke server…");
  if(wdServerView!=null)wdServerView.setText("● MENGECEK SERVER…");
  bg(()->{try{JSONObject o=pyJson(
    "wd_check_now",getFilesDir().getAbsolutePath());
   String err=o.optString("error","");
   if(!err.isEmpty())throw new Exception(err);
   JSONObject det=o.optJSONObject("wd_detail");
   h.post(()->{paintWdServer(det);
    toast(det==null?"Status WD belum terdeteksi"
      :"Status WD server: "+det.optString("server_status"));
    refreshDash(true);});
  }catch(Exception e){h.post(()->toast("Cek status WD gagal: "
    +e.getMessage()));}});}
 void confirmWithdraw(){toast("Cek metode withdraw…");
  bg(()->{try{JSONObject o=pyJson(
    "withdraw_info",getFilesDir().getAbsolutePath());
   String err=o.optString("error","");
   if(!err.isEmpty())throw new Exception(err);
   final boolean can=o.optBoolean("can_withdraw");
   String msg="Metode (config lokal): "+o.optString("method")
    +"\nAlamat: "+o.optString("address")
    +"\nAmbang: $"+o.optDouble("threshold")
    +"\nSaldo total: $"+o.optDouble("balance")
    +"\nSiap WD: $"+o.optDouble("siap")+" • Beku: $"+o.optDouble("beku")
    +(o.optString("next_ready","").isEmpty()?""
      :"\nBerikutnya cair: "+o.optString("next_ready")+" WIB")
    +"\nStatus: "+o.optString("reason")
    +"\nAuto-WD: "+(o.optBoolean("auto_wd")?"ON"
      :"OFF (manual ini tidak menyalakannya permanen)")
    +"\n\n⚠ "+o.optString("auto_wd_label",
      "Auto-WD belum terverifikasi live")
    +(can?"\n\nKirim withdraw sekarang?"
      :"\n\nBelum bisa kirim sekarang.");
   h.post(()->{AlertDialog dlg=new AlertDialog.Builder(this)
    .setTitle("Konfirmasi Withdraw").setMessage(msg)
    .setPositiveButton("Kirim",(d2,w)->bg(()->{
     String rr=py("withdraw_now",getFilesDir().getAbsolutePath());
     h.post(()->{toast(rr);refreshDash(true);});}))
    .setNegativeButton("Batal",null).create();
    dlg.setOnShowListener(d2->{if(!can){
      Button pos=dlg.getButton(AlertDialog.BUTTON_POSITIVE);
      pos.setEnabled(false);pos.setText("Belum bisa kirim");}});
    dlg.show();});
  }catch(Exception e){h.post(()->toast("Gagal cek withdraw: "
    +e.getMessage()));}});}
 String settingsLockMsg(){
  return "Pengaturan belum termuat dari profil aktif, "
   +"perubahan tidak disimpan (anti timpa snapshot default). "
   +"Tunggu muat ulang otomatis.";}
 void lockSettingsControls(boolean on){
  Switch[] sws={swBrutal,swTanpaLike,swManasin,swAutoWd,
   swPrOn,swIgOn};
  for(Switch w:sws)if(w!=null)w.setEnabled(on);
  for(Button b:speedBtns)if(b!=null)b.setEnabled(on);
  for(Button b:modeBtns)if(b!=null)b.setEnabled(on);}
 void loadSettings(){final int seq=++settingsSeq;
  bg(()->{try{JSONObject o=pyJson(
    "settings_json",getFilesDir().getAbsolutePath());
   String err=o.optString("error","");
   if(!err.isEmpty())throw new Exception(err);
   h.post(()->{if(seq!=settingsSeq)return;
    loadingSettings=true;
    swBrutal.setChecked(o.optBoolean("brutal",true));
    swTanpaLike.setChecked(o.optBoolean("tanpa_like",false));
    swManasin.setChecked(o.optBoolean("manasin",true));
    swAutoWd.setChecked(o.optBoolean("auto_wd",true));
    String m=o.optString("mode","mix");
    modeIdx=m.equals("follow")?1:m.equals("like")?2:0;
    paintSeg(modeBtns,modeIdx);
    speedIdx=Math.max(0,Math.min(4,o.optInt("speed",1)));
    try{JSONArray jd=o.optJSONArray("jeda");
     if(jd!=null&&jd.length()>=2){customJedaMin=jd.optInt(0,20);
      customJedaMax=jd.optInt(1,45);}}catch(Exception ignored){}
    paintSeg(speedBtns,speedIdx);
    swPrOn.setChecked(o.optBoolean("pr_enabled",true));
    swIgOn.setChecked(o.optBoolean("ig_enabled",true));
    if(igUser.getText().toString().isEmpty())
     igUser.setText(o.optString("username",""));
    step1Status.setText(o.optBoolean("has_token")?" TERSIMPAN ✓":" BELUM DIISI");
    step1Status.setTextColor(o.optBoolean("has_token")?GREEN:AMBER);
    step2Status.setText(o.optBoolean("has_cookie")?" TERSIMPAN ✓":" BELUM DIISI");
    step2Status.setTextColor(o.optBoolean("has_cookie")?GREEN:AMBER);
    settingsProfile=o.optString("profile","");
    loadingSettings=false;settingsLoaded=true;
    lockSettingsControls(true);updateModeChip();});
  }catch(Exception e){h.post(()->{if(seq!=settingsSeq)return;
    // v4.0 load gagal = kontrol tetap terkunci, snapshot
    // default tidak boleh menimpa setting profil.
    settingsLoaded=false;lockSettingsControls(false);
    toast("Pengaturan gagal dimuat: "+e.getMessage()
     +" — kontrol dikunci, muat ulang otomatis 5 detik");
    h.postDelayed(this::loadSettings,5000);});}});}
 void saveSettings(){saveSettings(null);}
 void saveSettings(String ackToast){
  if(!settingsLoaded){toast(settingsLockMsg());return;}
  updateModeChip();String[] modes={"mix","follow","like"};
  boolean b=swBrutal.isChecked(),t=swTanpaLike.isChecked(),
   m=swManasin.isChecked(),a=swAutoWd.isChecked(),
   pr=swPrOn.isChecked(),ig=swIgOn.isChecked();
  String mode=modes[modeIdx];int sp=speedIdx;
  int[][] presets={{5,15},{15,30},{45,90},{120,240}};
  int jmin=sp<4?presets[sp][0]:customJedaMin;
  int jmax=sp<4?presets[sp][1]:customJedaMax;
  final int seq=++saveSeq;final String prof=settingsProfile;
  // v4.0 save serial satu executor: urutan toggle cepat tidak
  // saling menimpa; toast hanya sesudah ack sukses/gagal jujur.
  settingsExec.execute(()->{
   String rr=py("save_settings",getFilesDir().getAbsolutePath(),
    b,t,m,a,mode,sp,pr,ig,jmin,jmax,prof);
   boolean ok=rr!=null&&rr.startsWith("Pengaturan tersimpan");
   h.post(()->{if(seq!=saveSeq)return;
    if(ok){if(ackToast!=null)toast(ackToast);}
    else{toast("Gagal simpan pengaturan: "+rr);
     loadSettings();}});});}

 void startBot(){
  if(BotService.isRunning()){
   toast("Bot sudah jalan, jangan dobel");return;}
  if(manualBusy){toast(manualLabel
   +" lagi jalan, STOP/tunggu selesai dulu sebelum START Auto");
   return;}
  if(!settingsLoaded){toast(settingsLockMsg());return;}
  toast("Menyiapkan bot…");
  bg(()->{String miss="",warn="";
   try{JSONObject o=pyJson("validate_config",
     getFilesDir().getAbsolutePath());
    JSONArray a=o.optJSONArray("missing");
    if(a!=null&&a.length()>0)miss=a.join("; ").replace("\"","");
    JSONArray w=o.optJSONArray("warnings");
    if(w!=null&&w.length()>0)warn=w.join("; ").replace("\"","");
    String err=o.optString("error","");
    if(!err.isEmpty()&&miss.isEmpty())miss=err;
   }catch(Exception e){miss=e.getMessage();}
   final String missF=miss,warnF=warn;
   h.post(()->{if(!missF.isEmpty()){
      toast("Belum bisa START: "+missF);
      showPanel(missF.contains("NONAKTIF")?1:4);return;}
     if(!warnF.isEmpty()){
      // v4.0 tanda suspend bukan blokir: peringatan+konfirmasi,
      // core verifikasi ulang saat START.
      new AlertDialog.Builder(this)
       .setTitle("Tanda SUSPEND aktif")
       .setMessage(warnF+"\n\nTetap START buat verifikasi?")
       .setPositiveButton("Tetap START",(d,w)->startAfterValidate())
       .setNegativeButton("Batal",null).show();
      return;}
     startAfterValidate();});});}
 void startAfterValidate(){
  if(Build.VERSION.SDK_INT>=33&&checkSelfPermission(
    "android.permission.POST_NOTIFICATIONS")
    !=android.content.pm.PackageManager.PERMISSION_GRANTED){
   pendingStart=true;
   requestPermissions(new String[]{
    "android.permission.POST_NOTIFICATIONS"},1);return;}
  batteryThenStart();}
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
  int[][] jeda={{5,15},{15,30},{45,90},{120,240},
   {customJedaMin,customJedaMax}};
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
  h.postDelayed(this::syncRunning,600);showPanel(3);}
 void stopBot(){
  boolean auto=BotService.isRunning();
  boolean desired=getSharedPreferences("botrun",0)
   .getBoolean("desired",false);
  if(!auto&&!manualBusy&&!desired){
   syncRunning();toast("Bot memang sedang berhenti");return;}
  statusPill.setText("● BERHENTI…");
  statusPill.setBackground(round(AMBER,20,0));
  heartbeatView.setText("Menunggu "
   +(manualBusy?manualLabel:"tugas aktif")
   +" berhenti bersih…");
  toast("STOP diminta, tunggu konfirmasi…");
  Intent i=new Intent(this,BotService.class);i.setAction("STOP");
  try{startService(i);}catch(Exception ignored){}
  bg(()->{py("request_stop",getFilesDir().getAbsolutePath());
   for(int k=0;k<60&&(BotService.isRunning()||manualBusy);k++){
    try{Thread.sleep(1000);}catch(Exception ignored){}}
   h.post(()->{syncRunning();
    toast((BotService.isRunning()||manualBusy)
     ?"Masih menyelesaikan tugas aktif, jangan START dobel"
     :"Bot BERHENTI bersih ✓");});});}

 void refreshProfiles(){final int seq=++profilesSeq;
  bg(()->{try{JSONObject o=pyJson(
   "profiles_json",getFilesDir().getAbsolutePath());
  String perr=o.optString("error","");
  if(!perr.isEmpty())throw new Exception(perr);
  JSONArray arr=o.optJSONArray("profiles");
  h.post(()->{if(seq!=profilesSeq)return;profileCards.removeAllViews();
   // v4.2 bangun tab strip + panel akun aktif dari data sama
   try{if(accountTabs!=null){accountTabs.removeAllViews();
    for(int i=0;i<arr.length();i++){JSONObject p=arr.getJSONObject(i);
     final String nm=p.optString("name");
     boolean aktif=p.optBoolean("active");
     Button tb=btn((aktif?"● ":"")+nm,aktif?BLUE:CARD,
      aktif?Color.WHITE:INK);tb.setTextSize(13);
     LinearLayout.LayoutParams tlp=new LinearLayout.LayoutParams(-2,-2);
     tlp.setMargins(0,dp(4),dp(8),dp(4));accountTabs.addView(tb,tlp);
     tb.setOnClickListener(v->{if(aktif)return;
      if(anyRunning()){toast("STOP "+runningLabel()
       +" dulu sebelum ganti tab akun");return;}
      bg(()->{String rr=py("switch_profile_bridge",
        getFilesDir().getAbsolutePath(),nm);
       h.post(()->{toast(rr);
        if(rr.startsWith("Profil aktif")){
         settingsLoaded=false;lockSettingsControls(false);}
        refreshProfiles();refreshDash(true);loadSettings();});});});
     if(aktif&&accountPanel!=null){
      JSONArray jd=p.optJSONArray("jeda");
      String jeda=jd!=null&&jd.length()>=2
       ?jd.optInt(0)+"–"+jd.optInt(1)+"s":"-";
      int cool=p.optInt("cooldown_sisa",0);
      accountPanel.setText("Akun aktif: "+nm
       +"\nIG: "+(p.optString("username").isEmpty()
         ?"belum setup":"@"+p.optString("username"))
       +"\nStatus: "+p.optString("status")
       +(cool>0?" ("+(cool/60)+" mnt lagi)":"")
       +"\nMode: "+p.optString("mode","mix")
       +" • Jeda: "+jeda
       +(p.optBoolean("brutal")?" • Brutal+Awet":"")
       +(p.optBoolean("tanpa_like")?" • Tanpa like":"")
       +"\nSaldo/log/setting di layar ini punya tab "+nm+" saja.");}}
    Button addT=btn("+ Akun",CARD,PURPLE);addT.setTextSize(13);
    LinearLayout.LayoutParams alp=new LinearLayout.LayoutParams(-2,-2);
    alp.setMargins(0,dp(4),0,dp(4));accountTabs.addView(addT,alp);
    addT.setOnClickListener(v->{EditText in=
      field("Nama akun baru (mis. tumbak2)",false);
     new AlertDialog.Builder(this).setTitle("Tambah Akun")
      .setView(in).setMessage(
       "Tab baru kosong, tidak mewarisi config akun lain.")
      .setPositiveButton("Tambah",(dlg,w)->{
       String nm=in.getText().toString();
       bg(()->{String rr=py("add_profile",
         getFilesDir().getAbsolutePath(),nm);
        h.post(()->{toast(rr);refreshProfiles();});});})
      .setNegativeButton("Batal",null).show();});}}
   catch(Exception ignored){}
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
     st.equals("SUSPEND")?AMBER:st.equals("Config lengkap")?GREEN:MUT,true);
    r.addView(badge);c.addView(r);
    LinearLayout acts=row();
    if(!aktif){Button b=btn("Pindah",BLUE,Color.WHITE);
     b.setOnClickListener(v->{if(anyRunning()){
       toast("STOP "+runningLabel()
        +" dulu sebelum pindah profil");return;}
      bg(()->{String rr=py("switch_profile_bridge",
        getFilesDir().getAbsolutePath(),nm);
       h.post(()->{toast(rr);
        if(rr.startsWith("Profil aktif")){
         // kunci kontrol sampai setting profil baru termuat,
         // snapshot profil lama tidak menimpa profil baru
         settingsLoaded=false;lockSettingsControls(false);}
        refreshProfiles();refreshDash(true);
        loadSettings();});});});
     acts.addView(b,new LinearLayout.LayoutParams(0,-2,1));}
    Button rn=btn("Ganti nama",CARD,INK);
    Button del=btn("Hapus",CARD,RED);
    Button rs=btn("Reset SUSPEND",CARD,AMBER);
    acts.addView(rn,new LinearLayout.LayoutParams(0,-2,1));
    acts.addView(del,new LinearLayout.LayoutParams(0,-2,1));
    acts.addView(rs,new LinearLayout.LayoutParams(0,-2,1));
    c.addView(acts);
    rn.setOnClickListener(v->{if(anyRunning()){
      toast("STOP "+runningLabel()
       +" dulu sebelum ganti nama profil");return;}
     EditText inp=field("Nama baru buat "+nm,false);
     new AlertDialog.Builder(this).setTitle("Ganti nama profil").setView(inp)
      .setPositiveButton("Simpan",(dlg,w)->bg(()->{
       String rr=py("rename_profile",getFilesDir().getAbsolutePath(),
        nm,inp.getText().toString());
       h.post(()->{toast(rr);refreshProfiles();});}))
      .setNegativeButton("Batal",null).show();});
    del.setOnClickListener(v->{if(anyRunning()){
      toast("STOP "+runningLabel()
       +" dulu sebelum hapus profil");return;}
     new AlertDialog.Builder(this)
     .setTitle("Hapus profil "+nm+"?")
     .setMessage("Config profil ini dihapus dari HP. Tidak bisa dibatalkan.")
     .setPositiveButton("Hapus",(dlg,w)->bg(()->{
      String rr=py("delete_profile",getFilesDir().getAbsolutePath(),nm);
      h.post(()->{toast(rr);refreshProfiles();});}))
     .setNegativeButton("Batal",null).show();});
    rs.setOnClickListener(v->new AlertDialog.Builder(this)
     .setTitle("Reset tanda SUSPEND "+nm+"?")
     .setMessage("Hanya sesudah appeal/pemulihan IG berhasil. "
      +"Kalau akun masih suspend, bot akan menandai lagi saat verifikasi.")
     .setPositiveButton("Reset",(dlg,w)->bg(()->{
      String rr=py("reset_suspend",getFilesDir().getAbsolutePath(),nm);
      h.post(()->{toast(rr);refreshProfiles();});}))
     .setNegativeButton("Batal",null).show());
   }}catch(Exception ignored){}});}catch(Exception e){
  h.post(()->toast("Profil gagal dimuat: "+e.getMessage()));}});}

 void loadDashCache(){try{SharedPreferences sp=getSharedPreferences("dash18",0);
  heroBalance.setText(sp.getString("bal","$-"));
  String cs=sp.getString("sync","Saldo pr.social");
  heroSync.setText(cs.startsWith("(cache")?cs:"(cache HP) "+cs);
  headerSub.setText(sp.getString("sub","utama"));
  detailView.setText(sp.getString("detail",""));
  wdBar.setProgress(sp.getInt("pct",0));}catch(Exception ignored){}}
 void refreshDash(boolean force){long now=System.currentTimeMillis();
  if(dashBusy||(!force&&now-lastDash<10000))return;
  dashBusy=true;lastDash=now;final int seq=++dashSeq;
  bg(()->{try{JSONObject o=pyJson(
    "dashboard_json",getFilesDir().getAbsolutePath(),force);
   String derr=o.optString("error","");
   if(o.isNull("balance")&&!derr.isEmpty()
     &&o.optString("sumber","").isEmpty())
    throw new Exception(derr);
   String bal=o.isNull("balance")?"$-"
    :String.format(Locale.US,"$%.3f",o.getDouble("balance"));
   double pct=o.isNull("balance")?0:Math.min(100,
    o.getDouble("balance")/o.optDouble("wd_target",0.10)*100);
   String syncLabel=o.optString("sinkron_label","");
   if(syncLabel.isEmpty()){
    String src=o.optString("sumber","");
    syncLabel=src.equals("server")?"sinkron web"
     :src.startsWith("cache")?"cache sinkron terakhir (server gagal)"
     :src.isEmpty()?"belum sinkron"
     :"ledger lokal (estimasi, belum sinkron)";}
   final String syncLabelF=syncLabel;
   String sync="Saldo pr.social • "+syncLabelF
    +(o.optString("sinkron","").isEmpty()?""
      :" "+o.optString("sinkron")+" WIB");
   String sub=o.optString("profile","utama")
    +(o.optString("username").isEmpty()?""
      :" • @"+o.optString("username"));
   String detail="Total earned "+money(o,"total_earned")
    +" • gagal "+num(o,"gagal")+" • proses "+num(o,"progress")
    +" • tak dikenal "+num(o,"unknown")
    +"\nPAID "+num(o,"paid")+"+REVIEW "+num(o,"review")+"+GAGAL "
    +num(o,"gagal")+"+PROSES "+num(o,"progress")+"+UNKNOWN "
    +num(o,"unknown")+" = TOTAL "+num(o,"total")
    +"\nSesi IG: "+o.optString("session","-")
    +"\nAuto-WD: "+(o.optBoolean("auto_wd")?"ON":"OFF")
    +" — "+o.optString("wd_status","")
    +"\nToken "+(o.optBoolean("pr_enabled",true)?"AKTIF":"NONAKTIF")
    +" • Cookie "+(o.optBoolean("ig_enabled",true)?"AKTIF":"NONAKTIF")
    +(o.optBoolean("suspended")
      ?"\n⚠ TANDA SUSPEND aktif — START verifikasi ulang, "
       +"kalau belum pulih pindah profil sehat":"")
    +(o.optBoolean("truncated")
      ?"\n⚠ history mungkin kepotong, angka bisa kurang dari web":"")
    +(o.optString("error","").isEmpty()?""
      :"\n⚠ "+o.optString("error"));
   h.post(()->{dashBusy=false;if(seq!=dashSeq)return;
    heroBalance.setText(bal);heroSync.setText(sync);
    headerSub.setText(sub);detailView.setText(detail);
    wdBar.setProgress((int)pct);
    statVals[0].setText(bal);
    statSubs[0].setText(syncLabelF);
    statVals[1].setText(money(o,"hari_ini_reward"));
    statSubs[1].setText(o.isNull("pct_vs_kemarin")
     ?"ledger lokal":"vs kemarin "+num(o,"pct_vs_kemarin")+"% (ledger)");
    statVals[2].setText(num(o,"paid"));
    statSubs[2].setText("total tugas "+num(o,"total"));
    statVals[3].setText(num(o,"review"));
    statSubs[3].setText("hari ini "+num(o,"hari_ini")
     +" • sukses "+num(o,"sukses_pct")+"%");
    walletVals[0].setText(bal);walletSubs[0].setText("available balance");
    walletVals[1].setText(money(o,"pending_review_usd"));
    walletSubs[1].setText("estimasi ledger, bukan server");
    walletVals[2].setText(money(o,"total_ditarik"));
    walletSubs[2].setText(num(o,"jumlah_wd")+"x WD (catatan bot)");
    walletVals[3].setText(money(o,"hari_ini_reward"));
    walletSubs[3].setText(o.isNull("pct_vs_kemarin")
     ?"ledger lokal":"vs kemarin "+num(o,"pct_vs_kemarin")+"%");
    budgetFollow.setText(str(o,"budget_follow")
     +"\nreset "+resetTxt(o,"budget_follow_reset")
     +(o.optInt("budget_follow_cap",65)<65
       ?"\ncap ramp akun baru":"\ncap penuh"));
    budgetFollow.setTextSize(20);
    budgetLike.setText(str(o,"budget_like")
     +"\nreset "+resetTxt(o,"budget_like_reset")
     +(o.optInt("budget_like_cap",60)<60
       ?"\ncap ramp akun baru":"\ncap penuh"));
    budgetLike.setTextSize(20);
    freezeBeku.setText(money(o,"freeze_beku"));
    freezeSiap.setText(money(o,"freeze_siap"));
    freezeNext.setText("estimasi ledger • berikutnya cair: "
     +o.optString("freeze_next","-"));
    try{JSONObject wd=o.optJSONObject("wd_detail");
     if(wd!=null&&wdStatusView!=null){
      String ws="Status WD terakhir: "
       +(wd.optString("last_result","").isEmpty()?"belum ada percobaan"
         :wd.optString("last_result"))
       +(wd.optString("last_wib","").isEmpty()?""
         :" • "+wd.optString("last_wib")+" WIB")
       +(wd.optString("last_detail","").isEmpty()?""
         :"\n"+wd.optString("last_detail"))
       +(wd.optString("blocked","").isEmpty()?""
         :"\n⛔ Diblokir: "+wd.optString("blocked")
           +" — bereskan manual di web, lalu Reset blokir/cooldown WD")
       +(wd.optString("cooldown_wib","").isEmpty()?""
         :"\n⏳ Cooldown jeda pendek, coba lagi "
           +wd.optString("cooldown_wib")+" WIB (status server sudah dicek)")
       +(wd.optBoolean("pending")
         ?"\n⏳ WD pending, cek status server tiap 5 menit (anti dobel)":"");
      String wm=o.optString("wd_method","");
      if(!wm.isEmpty())ws+="\nMetode config lokal: "+wm
       +(o.isNull("wd_threshold")?""
         :" • ambang $"+String.format(Locale.US,"%.2f",
           o.optDouble("wd_threshold")))
       +(o.optString("wd_address","").isEmpty()?""
         :" • "+o.optString("wd_address"))
       +" (config lokal, bukan bukti metode tersimpan server)"
       +"\n⚠ Auto-WD belum terverifikasi live";
      wdStatusView.setText(ws);paintWdServer(wd);}}catch(Exception ignored){}
    if(settingsLoaded){loadingSettings=true;
     swPrOn.setChecked(o.optBoolean("pr_enabled",true));
     swIgOn.setChecked(o.optBoolean("ig_enabled",true));
     loadingSettings=false;}
    syncRunning();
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
  logSummary.setText("log bot di HP ini • ✓ "+ok+" sukses   ✕ "+bad
   +" gagal   • "+info+" info   •   "+logEntries.size()+" baris");
  int shown=0;
  for(int i=logEntries.size()-1;i>=0&&shown<logShownCap;i--){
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
    long from=Math.max(0,raf.length()-logReadBytes);raf.seek(from);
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
    if(logEntries.size()>2000)logEntries=new ArrayList<>(
     logEntries.subList(logEntries.size()-2000,logEntries.size()));
    renderLogCards();}
  }catch(Exception ignored){}}
 // ---------- v2.0 fitur zip ----------
 TextView pill(String txt,int color){
  TextView t=tv(txt,11,color,true);t.setBackground(round(
   color==GREEN?0xFFDCFCE7:color==AMBER?0xFFFEF3C7:
   color==RED?0xFFFEE2E2:0xFFEEF2FF,20,0));
  t.setPadding(dp(10),dp(4),dp(10),dp(4));return t;}
 void togglePause(){
  boolean paused=isPaused();
  if(!paused&&!BotService.isRunning()){
   toast("Bot belum jalan, START dulu baru Pause");return;}
  bg(()->{String rr=py(paused?"resume_worker":"pause_worker",
    getFilesDir().getAbsolutePath());
   h.post(()->{toast(rr);syncRunning();refreshWorker();});});}
 void showAlerts(){bg(()->{try{JSONObject o=pyJson(
   "alerts_json",getFilesDir().getAbsolutePath());
  String aerr=o.optString("error","");
  if(!aerr.isEmpty())throw new Exception(aerr);
  JSONArray a=o.optJSONArray("alerts");
  StringBuilder sb=new StringBuilder();
  if(a==null||a.length()==0)sb.append("Tidak ada alert. Semua aman.");
  else for(int i=0;i<a.length();i++){JSONObject x=a.getJSONObject(i);
   sb.append("• ").append(x.optString("title")).append("\n")
    .append(x.optString("detail")).append("\n\n");}
  h.post(()->new AlertDialog.Builder(this).setTitle("Pusat Alert")
   .setMessage(sb.toString().trim())
   .setPositiveButton("Tutup",null).show());
 }catch(Exception e){h.post(()->toast("Alert gagal: "+e.getMessage()));}});}
 void refreshAlerts(){if(alertsBusy)return;alertsBusy=true;
  final int seq=++alertsSeq;
  bg(()->{try{JSONObject o=pyJson(
    "alerts_json",getFilesDir().getAbsolutePath());
   int n=o.optInt("count",0);
   h.post(()->{alertsBusy=false;if(seq!=alertsSeq)return;
    if(alertBadge!=null)
     alertBadge.setText(n>0?"🔔 "+n:"🔔");});
  }catch(Exception ignored){alertsBusy=false;}});}
 void queueCard(LinearLayout parent,JSONObject t){
  LinearLayout c=card(parent);LinearLayout r=row();
  LinearLayout tx=col();
  tx.setLayoutParams(new LinearLayout.LayoutParams(0,-2,1));
  String act=t.optString("action","tugas");
  String actLabel=act.equals("follow")?"Follow"
   :act.equals("like")?"Like"
   :act.isEmpty()?"Tugas"
   :act.substring(0,1).toUpperCase()+act.substring(1);
  tx.addView(tv(actLabel+" @"
   +t.optString("username","-"),14,INK,true));
  tx.addView(tv("ID "+t.optString("id")+" • $"
   +String.format(Locale.US,"%.4f",t.optDouble("reward")),12,MUT,false));
  r.addView(tx);
  String qst=t.optString("status","Tersedia");
  r.addView(pill(qst,qst.equals("Tersedia")?GREEN
   :qst.startsWith("Pending")||qst.equals("Proses")?AMBER:MUT));
  c.addView(r);}
 void renderQueue(){if(queueCards==null)return;queueCards.removeAllViews();
  JSONArray a=queueCache;if(a==null||a.length()==0){
   if(queueExpandBtn!=null)queueExpandBtn.setVisibility(View.GONE);return;}
  int cap=queueExpanded?a.length():Math.min(10,a.length());
  try{for(int i=0;i<cap;i++)queueCard(queueCards,a.getJSONObject(i));}
  catch(Exception ignored){}
  if(queueExpandBtn!=null){
   queueExpandBtn.setVisibility(a.length()>10?View.VISIBLE:View.GONE);
   queueExpandBtn.setText(queueExpanded?"Tampilkan 10 saja"
    :"Tampilkan semua ("+a.length()+")");}}
 void refreshQueue(){
  String[] filters={"semua","follow","like","pending"};
  String f=filters[queueFilter];String q=queueQuery;
  final int seq=++queueSeq;
  bg(()->{try{JSONObject o=pyJson("queue_json",
    getFilesDir().getAbsolutePath(),f,q);
   JSONArray a=o.optJSONArray("tasks");
   h.post(()->{if(seq!=queueSeq)return;
    queueCards.removeAllViews();queuePreview.removeAllViews();
    String err=o.optString("error","");
    String meta=o.optString("meta_text","");
    String counts=o.optString("counts_text","");
    String reason=o.optString("reason","");
    StringBuilder head=new StringBuilder();
    if(!err.isEmpty())head.append("Antrean: ").append(err);
    else head.append(o.optInt("total",0))
     .append(f.equals("pending")
       ?" task pending review/proses":" task tersedia (IG)");
    if(!counts.isEmpty())
     head.append("\nCounts server: ").append(counts);
    if(!meta.isEmpty())head.append("\n").append(meta);
    if((a==null||a.length()==0)&&!reason.isEmpty())
     head.append("\n").append(reason);
    queueCount.setText(head.toString());
    if(a==null||a.length()==0){
     queueCards.addView(tv(reason.isEmpty()
       ?"Tidak ada task di filter ini.":reason,13,MUT,false));
     queuePreview.addView(tv(reason.isEmpty()
       ?"Antrean kosong / belum bisa diambil.":reason,
      13,MUT,false));
     if(queueExpandBtn!=null)
      queueExpandBtn.setVisibility(View.GONE);
     return;}
    queueCache=a;renderQueue();
    try{for(int i=0;i<Math.min(3,a.length());i++)
      queueCard(queuePreview,a.getJSONObject(i));}
    catch(Exception ignored){}});
  }catch(Exception e){h.post(()->{if(seq==queueSeq)
   queueCount.setText("Antrean gagal: "+e.getMessage());});}});}
 void refreshWorker(){if(workerBusy)return;workerBusy=true;
  final int seq=++workerSeq;
  boolean running=BotService.isRunning();
  boolean notif=Build.VERSION.SDK_INT<33
   ||checkSelfPermission("android.permission.POST_NOTIFICATIONS")
     ==android.content.pm.PackageManager.PERMISSION_GRANTED;
  PowerManager pm=(PowerManager)getSystemService(POWER_SERVICE);
  boolean batt=pm.isIgnoringBatteryOptimizations(getPackageName());
  bg(()->{try{JSONObject o=pyJson("worker_json",
    getFilesDir().getAbsolutePath(),running,notif,batt);
   String werr=o.optString("error","");
   if(!werr.isEmpty())throw new Exception(werr);
   JSONArray comps=o.optJSONArray("components");
   h.post(()->{workerBusy=false;if(seq!=workerSeq)return;
    workerVals[0].setText(o.optString("profile","utama"));
    workerSubs[0].setText("terdaftar di HP ini");
    workerVals[1].setText(o.optString("state","Berhenti"));
    long up=o.optLong("uptime_s",0);
    workerSubs[1].setText("uptime "+(up/3600)+"j"+((up%3600)/60)+"m");
    workerVals[2].setText(String.valueOf(o.optInt("sukses_sesi",0)));
    workerSubs[2].setText("total "+o.optInt("sukses_total",0));
    workerVals[3].setText(String.valueOf(o.optInt("gagal_sesi",0)));
    workerSubs[3].setText("total "+o.optInt("gagal_total",0));
    homeWorkerDetail.setText("task sesi "
     +(o.optInt("sukses_sesi",0)+o.optInt("gagal_sesi",0))
     +" • reward sesi $"+String.format(Locale.US,"%.4f",
       o.optDouble("reward_sesi"))+" • uptime "
     +(up/3600)+"j"+((up%3600)/60)+"m");
    workerCards.removeAllViews();
    try{for(int i=0;i<comps.length();i++){
      JSONObject x=comps.getJSONObject(i);
      LinearLayout c=card(workerCards);LinearLayout r=row();
      LinearLayout tx=col();
      tx.setLayoutParams(new LinearLayout.LayoutParams(0,-2,1));
      tx.addView(tv(x.optString("name"),14,INK,true));
      tx.addView(tv(x.optString("detail"),12,MUT,false));
      r.addView(tx);
      String st=x.optString("status");
      int col=st.equals("Running")||st.equals("Ready")||st.equals("ON")
       ?GREEN:st.equals("Paused")||st.equals("Perlu izin")?AMBER:MUT;
      r.addView(pill(st,col));c.addView(r);}
    }catch(Exception ignored){}
    syncRunning();});
  }catch(Exception e){workerBusy=false;h.post(()->toast(
   "Worker gagal: "+e.getMessage()));}});}
 void historyCard(LinearLayout parent,JSONObject t){
  LinearLayout c=card(parent);LinearLayout r=row();
  LinearLayout tx=col();
  tx.setLayoutParams(new LinearLayout.LayoutParams(0,-2,1));
  tx.addView(tv(t.optString("aktivitas"),13,INK,true));
  String w=t.optString("waktu");
  tx.addView(tv(t.optString("jenis")+" • "
   +(w.length()>19?w.substring(0,19).replace("T"," "):w)
   +" • $"+String.format(Locale.US,"%.4f",t.optDouble("reward")),
   12,MUT,false));
  r.addView(tx);
  String st=t.optString("status");
  r.addView(pill(st,st.equals("Berhasil")?GREEN:
   st.startsWith("Pending")?AMBER:st.equals("Gagal")?RED:MUT));
  c.addView(r);}
 void refreshHistory(){
  String[] filters={"semua","berhasil","pending","gagal"};
  String f=filters[histFilter];String q=histQuery;
  final int seq=++histSeq;final int cap=histCap;
  bg(()->{try{JSONObject o=pyJson("history_json",
    getFilesDir().getAbsolutePath(),f,q,0,cap);
   String herr=o.optString("error","");
   if(!herr.isEmpty())throw new Exception(herr);
   JSONArray a=o.optJSONArray("rows");
   h.post(()->{if(seq!=histSeq)return;
    historyCards.removeAllViews();recentCards.removeAllViews();
    String src=o.optString("sumber","server");
    String srcLabel=src.equals("server")?"sinkron web"
     :src.startsWith("cache")?"cache sinkron terakhir (server gagal)"
     :"ledger lokal (estimasi, belum sinkron)";
    histCount.setText(o.optInt("server_total",o.optInt("total",0))
     +" tugas server • "+srcLabel
     +" • sinkron "+o.optString("sinkron","")+" WIB"
     +"\nDitampilkan "+o.optInt("shown",a==null?0:a.length())
     +" dari "+o.optInt("total",0)+" hasil filter"
     +"\nPAID "+o.optInt("paid",0)+" + REVIEW "+o.optInt("review",0)
     +" + GAGAL "+o.optInt("gagal",0)+" + PROSES "+o.optInt("progress",0)
     +" + UNKNOWN "+o.optInt("unknown",0)+" = TOTAL"
     +"\nvia bot "+o.optInt("via_bot",0)+" • selisih server-ledger "
     +o.optInt("selisih",0)+" (manual/lama)"
     +(o.optBoolean("truncated")?" • ⚠ history kepotong 2000":""));
    if(histMoreBtn!=null){
     boolean more=o.optBoolean("has_more");
     histMoreBtn.setVisibility(more?View.VISIBLE:View.GONE);
     if(more)histMoreBtn.setText(
      "Muat riwayat lebih banyak (sudah "
      +o.optInt("shown",0)+"/"+o.optInt("total",0)+")");}
    if(a==null||a.length()==0){
     historyCards.addView(tv("Tidak ada riwayat di filter ini.",
      13,MUT,false));
     recentCards.addView(tv("Belum ada aktivitas.",13,MUT,false));
     return;}
    try{for(int i=0;i<a.length();i++){
      historyCard(historyCards,a.getJSONObject(i));
      if(i<3)historyCard(recentCards,a.getJSONObject(i));}
    }catch(Exception ignored){}});
  }catch(Exception e){h.post(()->{if(seq==histSeq)
   histCount.setText("Riwayat gagal: "+e.getMessage());});}});}
 void exportCsv(){toast("Menyiapkan CSV riwayat…");
  bg(()->{try{JSONObject o=pyJson(
    "export_csv",getFilesDir().getAbsolutePath());
   String cerr=o.optString("error","");
   if(!cerr.isEmpty())throw new Exception(cerr);
   String name=o.optString("filename","prbot-riwayat.csv");
   String csv=o.optString("csv","");
   String where=saveCsvDownload(name,csv);
   h.post(()->{toast("CSV "+o.optInt("rows",0)+" baris tersimpan: "
     +where);
    Intent send=new Intent(Intent.ACTION_SEND);
    send.setType("text/csv");send.putExtra(Intent.EXTRA_SUBJECT,name);
    send.putExtra(Intent.EXTRA_TEXT,csv);
    try{startActivity(Intent.createChooser(send,"Bagikan CSV riwayat"));}
    catch(Exception ignored){}});
  }catch(Exception e){h.post(()->toast(
   "Export CSV gagal: "+e.getMessage()));}});}
 String saveCsvDownload(String name,String csv){
  try{
   if(Build.VERSION.SDK_INT>=29){
    ContentValues v=new ContentValues();
    v.put(android.provider.MediaStore.Downloads.DISPLAY_NAME,name);
    v.put(android.provider.MediaStore.Downloads.MIME_TYPE,"text/csv");
    v.put(android.provider.MediaStore.Downloads.RELATIVE_PATH,
     android.os.Environment.DIRECTORY_DOWNLOADS);
    android.net.Uri uri=getContentResolver().insert(
     android.provider.MediaStore.Downloads.EXTERNAL_CONTENT_URI,v);
    if(uri!=null){OutputStream os=getContentResolver()
      .openOutputStream(uri);
     os.write(csv.getBytes(StandardCharsets.UTF_8));os.close();
     return "Download/"+name;}}
  }catch(Exception ignored){}
  try{File f=new File(getExternalFilesDir(
    android.os.Environment.DIRECTORY_DOWNLOADS),name);
   FileWriter w=new FileWriter(f);w.write(csv);w.close();
   return f.getAbsolutePath();
  }catch(Exception e){return "gagal simpan file, CSV dibagikan sebagai teks";}}
 void tick(){if(isFinishing()||isDestroyed())return;
  syncRunning();if(curPanel==3)refreshLogNow();
  if(curPanel==2)refreshWorker();
  refreshAlerts();
  h.postDelayed(this::tick,3000);}
 void customJedaDialog(){
  EditText in=field("MIN-MAX detik, mis. 20-45",false);
  in.setText(customJedaMin+"-"+customJedaMax);
  new AlertDialog.Builder(this).setTitle("Jeda Custom")
   .setMessage("Jeda acak antar tugas (detik), minimum 5. Berlaku tugas berikutnya.")
   .setView(in)
   .setPositiveButton("Simpan",(dlg,w)->{
    try{String[] ab=in.getText().toString().trim().split("-");
     int lo=Integer.parseInt(ab[0].trim());
     int hi=ab.length>1?Integer.parseInt(ab[1].trim()):lo;
     if(lo<5||hi<lo||hi>3600)throw new Exception("range");
     if(!settingsLoaded){toast(settingsLockMsg());return;}
     customJedaMin=lo;customJedaMax=hi;speedIdx=4;
     paintSeg(speedBtns,4);
     saveSettings("Custom "+lo+"-"+hi
      +" detik, berlaku tugas berikutnya");
    }catch(Exception e){toast("Jeda tidak valid, contoh 20-45");}})
   .setNegativeButton("Batal",null).show();}
 void termuxFeature(String fn,String title,boolean blockRunning){
  // v4.0 satu lock eksekusi di UI juga: Auto/manual/dry/info/
  // logout tidak dobel; bridge lock jadi backstop.
  if(anyRunning()){
   toast(runningLabel()+" lagi jalan, STOP/tunggu selesai dulu "
    +"sebelum "+title);return;}
  manualBusy=true;manualLabel=title;
  final int seq=++manualSeq;
  // niat run baru membersihkan stop.flag sisa; STOP sesudah ini
  // menulis flag lagi dan menang (generasi STOP bridge).
  if(fn.equals("run_one_bridge")||fn.equals("run_loop_bridge")){
   try{new File(getFilesDir(),"stop.flag").delete();}
   catch(Exception ignored){}}
  toast(title+" jalan… (STOP bisa menghentikan)");
  syncRunning();
  bg(()->{String rr=fn.equals("run_loop_bridge")
    ?py(fn,getFilesDir().getAbsolutePath(),5)
    :py(fn,getFilesDir().getAbsolutePath());
   h.post(()->{manualBusy=false;manualLabel="";
    if(seq!=manualSeq)return;
    new AlertDialog.Builder(this).setTitle(title)
     .setMessage(rr.length()>3500?rr.substring(rr.length()-3500):rr)
     .setPositiveButton("Tutup",null).show();
    syncRunning();refreshDash(true);refreshProfiles();
    loadSettings();});});}

}
