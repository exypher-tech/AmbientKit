package tech.exypher.ambientkit;

import android.content.Context;
import android.graphics.*;
import android.view.View;
import org.json.JSONObject;

final class LightView extends View {
    private final Paint paint=new Paint(Paint.FILTER_BITMAP_FLAG);
    private final Paint overlay=new Paint(Paint.FILTER_BITMAP_FLAG);
    private final RectF bounds=new RectF();
    private Bitmap image,mask;
    private byte[] packet;
    private final int[] colors=new int[64*36], temp=new int[64*36];
    private String shape="Rectangle";
    private int size=100, feather, blur;
    private float[] horizontal, vertical;

    LightView(Context context){super(context);setBackgroundColor(Color.BLACK);}
    private static int clamp(int x,int low,int high){return Math.max(low,Math.min(high,x));}

    void configure(JSONObject settings){
        shape=settings.optString("mask","Rectangle");
        size=clamp(settings.optInt("size",100),20,100);
        feather=clamp(settings.optInt("feather",0),0,100);
        blur=clamp(settings.optInt("blur",5),0,12);
        float brightness=clamp(settings.optInt("brightness",100),0,200)/100f;
        ColorMatrix matrix=new ColorMatrix();
        matrix.setSaturation(clamp(settings.optInt("saturation",100),0,200)/100f);
        ColorMatrix scale=new ColorMatrix();
        scale.setScale(brightness,brightness,brightness,1);
        matrix.postConcat(scale);
        paint.setColorFilter(new ColorMatrixColorFilter(matrix));
        rebuild();
    }

    @Override protected void onSizeChanged(int w,int h,int oldW,int oldH){rebuild();}
    private void rebuild(){
        int width=getWidth(),height=getHeight();
        if(width==0 || height==0)return;
        mask=null;
        if(size!=100 || feather!=0 || !shape.equals("Rectangle")){
            float scale=Math.min(1f,(feather>=5?512f:1024f)/Math.max(width,height));
            int w=Math.max(1,Math.round(width*scale)),h=Math.max(1,Math.round(height*scale));
            int[] alpha=new int[w*h];
            double a=w*size/200.0,b=h*size/200.0,r=Math.min(a,b);
            double corner=shape.equals("Rounded")?r*.42:0;
            for(int y=0;y<h;y++)for(int x=0;x<w;x++){
                double u=Math.abs(x+.5-w*.5),v=Math.abs(y+.5-h*.5),d;
                switch(shape){
                    case "Circle": d=r-Math.sqrt(u*u+v*v);break;
                    case "Oval": d=r*(1-Math.sqrt(u*u/(a*a)+v*v/(b*b)));break;
                    case "Diamond": d=r*(1-u/a-v/b);break;
                    default:
                        double dx=u-a+corner,dy=v-b+corner;
                        double px=Math.max(0,dx),py=Math.max(0,dy);
                        d=corner-Math.min(Math.max(dx,dy),0)-Math.sqrt(px*px+py*py);
                }
                double t=Math.min(1,Math.max(0,(d+(feather==0?.5:0))/Math.max(1,r*feather/100)));
                alpha[y*w+x]=(int)Math.round(255*(1-t*t*(3-2*t)))<<24;
            }
            mask=Bitmap.createBitmap(alpha,w,h,Bitmap.Config.ARGB_8888);
        }
        horizontal=vertical=null;
        frame(packet);
    }

    private float[] kernel(float sigma){
        int radius=(int)Math.ceil(3*sigma);
        float[] k=new float[2*radius+1];
        float sum=0;
        for(int i=-radius;i<=radius;i++){
            k[i+radius]=(float)Math.exp(-i*i/(2*sigma*sigma));
            sum+=k[i+radius];
        }
        for(int i=0;i<k.length;i++)k[i]/=sum;
        return k;
    }
    private void filter(int[] src,int[] dst,int lines,int length,int stride,int step,float[] k){
        for(int line=0;line<lines;line++)for(int x=0;x<length;x++){
            float red=0,green=0,blue=0;
            for(int i=0;i<k.length;i++){
                int color=src[line*stride+clamp(x+i-k.length/2,0,length-1)*step];
                red+=Color.red(color)*k[i]; green+=Color.green(color)*k[i]; blue+=Color.blue(color)*k[i];
            }
            dst[line*stride+x*step]=Color.rgb(Math.round(red),Math.round(green),Math.round(blue));
        }
    }

    void frame(byte[] data){
        packet=data;
        invalidate();
        if(data==null || getWidth()==0 || getHeight()==0)return;
        int w=data[0],h=data[1];
        if(image==null || image.getWidth()!=w || image.getHeight()!=h){
            image=Bitmap.createBitmap(w,h,Bitmap.Config.ARGB_8888);
            horizontal=vertical=null;
        }
        for(int i=0,j=2;i<w*h;i++,j+=3)
            colors[i]=Color.rgb(data[j]&255,data[j+1]&255,data[j+2]&255);
        if(blur>0){
            if(horizontal==null){
                float sigma=Math.min(getWidth(),getHeight())*blur/100f;
                horizontal=kernel(sigma*w/getWidth()); vertical=kernel(sigma*h/getHeight());
            }
            filter(colors,temp,h,w,w,1,horizontal);
            filter(temp,colors,w,h,1,w,vertical);
        }
        image.setPixels(colors,0,w,0,0,w,h);
    }
    @Override protected void onDraw(Canvas canvas){
        canvas.drawColor(Color.BLACK);
        if(packet==null || image==null)return;
        float x=getWidth()*3*blur/100f,y=getHeight()*3*blur/100f;
        bounds.set(-x,-y,getWidth()+x,getHeight()+y);
        canvas.drawBitmap(image,null,bounds,paint);
        if(mask!=null){
            bounds.set(0,0,getWidth(),getHeight());
            canvas.drawBitmap(mask,null,bounds,overlay);
        }
    }
}
