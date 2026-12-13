package tech.exypher.ambientkit;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.Intent;
import android.content.pm.ResolveInfo;
import android.provider.Settings;
import java.util.ArrayList;
import android.os.Bundle;
import android.net.nsd.*;
import android.net.wifi.WifiManager;
import android.graphics.Color;
import android.view.*;
import android.widget.*;
import java.net.*;
import java.io.*;
import java.util.LinkedHashMap;
import java.util.concurrent.atomic.AtomicReference;
import org.json.JSONObject;

public final class MainActivity extends Activity {
    private NsdManager nsd;
    private NsdManager.DiscoveryListener search;
    private WifiManager.MulticastLock multicast;
    private final LinkedHashMap<String,NsdServiceInfo> devices = new LinkedHashMap<>();
    private LinearLayout rows;
    private TextView status;
    private LightView display;
    private int generation;
    private volatile Socket connection;
    private volatile Thread worker;
    private boolean visible;
    private AlertDialog drawer;

    private int dp(int n) { return Math.round(n * getResources().getDisplayMetrics().density); }
    private TextView label(String text, int size, int color) {
        TextView v = new TextView(this);
        v.setText(text); v.setTextSize(size); v.setTextColor(color);
        v.setPadding(0, dp(6), 0, dp(6));
        return v;
    }

    @Override protected void onCreate(Bundle state) {
        super.onCreate(state);
        nsd = (NsdManager)getSystemService(NSD_SERVICE);
        WifiManager wifi = (WifiManager)getApplicationContext().getSystemService(WIFI_SERVICE);
        if (wifi != null) multicast = wifi.createMulticastLock("AmbientKit");
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        immersive();
    }

    private void immersive() {
        getWindow().getDecorView().setSystemUiVisibility(5894); // Sticky immersive, full layout
    }
    @Override public void onWindowFocusChanged(boolean focused) {
        super.onWindowFocusChanged(focused);
        if (focused) immersive();
    }
    @Override protected void onStart() {
        super.onStart(); visible=true; browse("");
    }
    @Override protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        if(drawer!=null) drawer.dismiss();
        if(visible) browse("");
    }
    @Override protected void onStop() {
        visible=false; reset(); super.onStop();
    }
    @Override public void onBackPressed() {
        if (display != null || search == null) browse("");
        else if(!getIntent().hasCategory(Intent.CATEGORY_HOME)) finish();
    }

    private void launch(Intent intent) {
        try {
            startActivity(intent);
        } catch(RuntimeException unavailable) {
            if(Settings.ACTION_HOME_SETTINGS.equals(intent.getAction()))
                launch(new Intent(Settings.ACTION_SETTINGS));
            else Toast.makeText(this,"Unavailable on this device",Toast.LENGTH_SHORT).show();
        }
    }

    private void apps() {
        LinkedHashMap<String,ResolveInfo> entries=new LinkedHashMap<>();
        for(String category:new String[]{Intent.CATEGORY_LEANBACK_LAUNCHER,Intent.CATEGORY_LAUNCHER}){
            Intent query=new Intent(Intent.ACTION_MAIN).addCategory(category);
            for(ResolveInfo item:getPackageManager().queryIntentActivities(query,0)){
                String pkg=item.activityInfo.packageName;
                if(!pkg.equals(getPackageName()) && !entries.containsKey(pkg)) entries.put(pkg,item);
            }
        }
        ArrayList<ResolveInfo> items=new ArrayList<>(entries.values());
        java.util.Collections.sort(items,new ResolveInfo.DisplayNameComparator(getPackageManager()));
        CharSequence[] labels=new CharSequence[items.size()];
        for(int i=0;i<labels.length;i++) labels[i]=items.get(i).loadLabel(getPackageManager());
        drawer=new AlertDialog.Builder(this).setTitle("Apps")
            .setItems(labels,(dialog,index) -> {
                ResolveInfo selected=items.get(index);
                launch(new Intent(Intent.ACTION_MAIN)
                    .setClassName(selected.activityInfo.packageName,selected.activityInfo.name)
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_RESET_TASK_IF_NEEDED));
            }).setNegativeButton("Close",null).show();
    }

    private void shortcut(LinearLayout parent,String title,Runnable action) {
        Button button=new Button(this);
        button.setText(title);
        button.setAllCaps(false);
        button.setOnClickListener(v -> action.run());
        parent.addView(button,new LinearLayout.LayoutParams(0,ViewGroup.LayoutParams.WRAP_CONTENT,1));
    }

    private synchronized void reset() {
        generation++;
        if (search != null) {
            try { nsd.stopServiceDiscovery(search); } catch (RuntimeException ignored) {}
            search=null;
        }
        if (multicast != null && multicast.isHeld() && !visible) multicast.release();
        Thread old=worker; worker=null; latest.set(null);
        if (old != null) old.interrupt();
        Socket socket=connection;
        if (socket != null) try { socket.close(); } catch (IOException ignored) {}
        display=null;
        devices.clear();
    }

    private void browse(String message) {
        reset();
        final int ticket=generation;
        ScrollView scroll=new ScrollView(this);
        scroll.setBackgroundColor(0xff10131b);
        LinearLayout panel=new LinearLayout(this);
        panel.setOrientation(LinearLayout.VERTICAL);
        panel.setPadding(dp(36),dp(28),dp(36),dp(28));
        scroll.addView(panel);
        panel.addView(label("AmbientKit",32,0xff78e4cd));
        LinearLayout shortcuts=new LinearLayout(this);
        shortcut(shortcuts,"Apps",this::apps);
        shortcut(shortcuts,"Settings",() -> launch(new Intent(Settings.ACTION_SETTINGS)));
        shortcut(shortcuts,"Home app",() -> launch(new Intent(Settings.ACTION_HOME_SETTINGS)));
        panel.addView(shortcuts);
        panel.addView(label("Choose a nearby PC",22,Color.WHITE));
        status=label(message.isEmpty() ? "Looking for AmbientKit servers on this network…" : message,16,0xffabb6cd);
        panel.addView(status);
        rows=new LinearLayout(this);
        rows.setOrientation(LinearLayout.VERTICAL);
        panel.addView(rows);
        Button refresh=new Button(this);
        refresh.setText("Search again");
        refresh.setOnClickListener(v -> browse(""));
        panel.addView(refresh);
        panel.addView(label("Launch AmbientKit on your PC and connect both devices to the same network.",14,0xffabb6cd));
        setContentView(scroll);
        search=new NsdManager.DiscoveryListener() {
            private void update(NsdServiceInfo info, boolean add) {
                runOnUiThread(() -> {
                    if(ticket != generation || search != this) return;
                    String name=info.getServiceName();
                    if(add) devices.put(name,info); else devices.remove(name);
                    rows.removeAllViews();
                    status.setText(devices.isEmpty() ? "Searching…" : "Select a PC to enter fullscreen.");
                    for(String key:devices.keySet()) {
                        Button b=new Button(MainActivity.this);
                        b.setAllCaps(false); b.setText(key);
                        b.setOnClickListener(v -> resolve(devices.get(key)));
                        rows.addView(b);
                    }
                    if(rows.getChildCount()>0) rows.getChildAt(0).requestFocus();
                });
            }
            public void onServiceFound(NsdServiceInfo info){update(info,true);}
            public void onServiceLost(NsdServiceInfo info){update(info,false);}
            public void onDiscoveryStarted(String type){}
            public void onDiscoveryStopped(String type){}
            public void onStopDiscoveryFailed(String type,int error){}
            public void onStartDiscoveryFailed(String type,int error){
                runOnUiThread(() -> {if(ticket==generation) status.setText("Discovery failed. Try again.");});
            }
        };
        try {
            if(multicast!=null && !multicast.isHeld()) multicast.acquire();
            nsd.discoverServices("_ambientkit._tcp.",NsdManager.PROTOCOL_DNS_SD,search);
        } catch(RuntimeException e){status.setText("Network discovery unavailable. Check Wi-Fi.");}
    }

    private void resolve(NsdServiceInfo info) {
        if(info==null) return;
        reset();
        final int ticket=generation;
        rows.removeAllViews();
        status.setText("Connecting to "+info.getServiceName()+"…");
        status.postDelayed(() -> {
            if(ticket==generation && display==null) browse("Connection timed out. Try again.");
        },10000);
        try {
            nsd.resolveService(info,new NsdManager.ResolveListener() {
                public void onResolveFailed(NsdServiceInfo service,int code){
                    runOnUiThread(() -> {if(ticket==generation) browse("PC unavailable. Try again.");});
                }
                public void onServiceResolved(NsdServiceInfo service){
                    runOnUiThread(() -> {
                        if(ticket!=generation || !visible) return;
                        InetAddress host=service.getHost();
                        if(!(host instanceof Inet4Address) || !(host.isSiteLocalAddress() || host.isLinkLocalAddress())
                                || service.getPort()<1 || service.getPort()>65535) {
                            browse("This PC has no supported local address."); return;
                        }
                        display=new LightView(MainActivity.this);
                        setContentView(display); immersive();
                        worker=new Thread(() -> stream(ticket,host,service.getPort()),"AmbientKit stream");
                        worker.start();
                    });
                }
            });
        } catch(RuntimeException e){browse("Could not connect. Try again.");}
    }

    private void stream(int ticket,InetAddress host,int port) {
        int failures=0;
        while(worker==Thread.currentThread()) {
            try(Socket socket=new Socket()) {
                connection=socket;
                if(worker!=Thread.currentThread()) return;
                socket.connect(new InetSocketAddress(host,port),3000);
                socket.setSoTimeout(6500);
                socket.getOutputStream().write(new byte[]{65,75,48,49});
                DataInputStream in=new DataInputStream(new BufferedInputStream(socket.getInputStream()));
                while(worker==Thread.currentThread()) {
                    int kind=in.readUnsignedByte(), n=in.readUnsignedShort();
                    if(n>6914) throw new IOException();
                    byte[] data=new byte[n]; in.readFully(data);
                    if(kind=='F') {
                        if(n<2 || data[0]<1 || data[1]<1 || data[0]>64 || data[1]>36 ||
                                n!=2+3*data[0]*data[1]) throw new IOException();
                        publish(ticket,data);
                    } else if(kind=='E') {
                        JSONObject config=new JSONObject(new String(data,"UTF-8"));
                        runOnUiThread(() -> {if(generation==ticket) display.configure(config);});
                    } else if(kind=='S') publish(ticket,null);
                    else if(kind!='H') throw new IOException();
                    failures=0;
                }
            } catch(Exception e) {
                if(worker!=Thread.currentThread()) return;
                publish(ticket,null);
                if(++failures>=3){
                    runOnUiThread(() -> {if(generation==ticket) browse("Connection lost. Select a PC to reconnect.");});
                    return;
                }
                try {Thread.sleep(1200);} catch(InterruptedException interrupted){return;}
            }
        }
    }

    // Coalesce frames if the display cannot keep up.
    private final AtomicReference<byte[]> latest=new AtomicReference<>();
    private synchronized void publish(int ticket,byte[] frame) {
        if(worker!=Thread.currentThread()) return;
        if(latest.getAndSet(frame)==null || frame==null)
            runOnUiThread(() -> {if(generation==ticket) display.frame(latest.getAndSet(null));});
    }
}
