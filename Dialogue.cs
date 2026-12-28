using System;
using System.IO;
using System.Text;
using System.Linq;
using System.Threading;
using System.Runtime.InteropServices;
using System.Runtime.InteropServices.WindowsRuntime;
using Windows.Graphics.Capture;
using Windows.Graphics.DirectX;
using Windows.Graphics.DirectX.Direct3D11;
using Windows.Graphics.Imaging;
using Windows.Globalization;
using Windows.Media.Ocr;
using Windows.Data.Text;

class Dialogue {
    [ComImport, Guid("3628e81b-3cac-4c60-b7f4-23ce0e0c3356"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface ICapture {
        IntPtr CreateForWindow(IntPtr hwnd, ref Guid iid);
        IntPtr CreateForMonitor(IntPtr monitor, ref Guid iid);
    }
    [DllImport("d3d11.dll")]
    static extern int D3D11CreateDevice(IntPtr adapter, int driver, IntPtr sw, uint flags,
        IntPtr features, int count, uint sdk, out IntPtr device, out int level, out IntPtr context);
    [DllImport("d3d11.dll")]
    static extern int CreateDirect3D11DeviceFromDXGIDevice(IntPtr dxgi, out IntPtr result);

    static IDirect3DDevice Device() {
        IntPtr dev, ctx, dxgi, result;
        int level;
        Marshal.ThrowExceptionForHR(D3D11CreateDevice(IntPtr.Zero,1,IntPtr.Zero,32,IntPtr.Zero,0,7,out dev,out level,out ctx));
        var id = new Guid("54ec77fa-1377-44e6-8c32-88fd5f44c84c");
        Marshal.ThrowExceptionForHR(Marshal.QueryInterface(dev,ref id,out dxgi));
        Marshal.ThrowExceptionForHR(CreateDirect3D11DeviceFromDXGIDevice(dxgi,out result));
        var device = (IDirect3DDevice)Marshal.GetObjectForIUnknown(result);
        Marshal.Release(result); Marshal.Release(dxgi); Marshal.Release(ctx); Marshal.Release(dev);
        return device;
    }
    static T Complete<T>(Windows.Foundation.IAsyncOperation<T> op) {
        while(op.Status==Windows.Foundation.AsyncStatus.Started) Thread.Sleep(5);
        return op.GetResults();
    }
    static SoftwareBitmap Grab(IntPtr hwnd) {
        var factory = (ICapture)WindowsRuntimeMarshal.GetActivationFactory(typeof(GraphicsCaptureItem));
        var iid = new Guid("79C3F95B-31F7-4EC2-A464-632EF5D30760");
        var ptr = factory.CreateForWindow(hwnd,ref iid);
        var item = (GraphicsCaptureItem)Marshal.GetObjectForIUnknown(ptr);
        Marshal.Release(ptr);
        using(var device=Device())
        using(var pool=Direct3D11CaptureFramePool.CreateFreeThreaded(device,DirectXPixelFormat.B8G8R8A8UIntNormalized,2,item.Size))
        using(var session=pool.CreateCaptureSession(item)) {
            session.IsCursorCaptureEnabled=false;
            session.StartCapture();
            for(int i=0;i<100;i++) {
                Thread.Sleep(20);
                using(var frame=pool.TryGetNextFrame()) {
                    if(frame!=null) return Complete(SoftwareBitmap.CreateCopyFromSurfaceAsync(frame.Surface));
                }
            }
        }
        throw new TimeoutException();
    }

    // Keep the scene and the bottom control strip out of the OCR input.
    static void Read(SoftwareBitmap source, int clientHeight) {
        int width=source.PixelWidth,height=source.PixelHeight;
        var bytes=new byte[width*height*4];
        var raw=new Windows.Storage.Streams.Buffer((uint)bytes.Length);
        source.CopyToBuffer(raw);
        using(var reader=Windows.Storage.Streams.DataReader.FromBuffer(raw)) reader.ReadBytes(bytes);
        int h=Math.Min(clientHeight,height);
        int left=(int)(width*.219), right=(int)(width*.927);
        int top=height-(int)(h*.241), bottom=height-(int)(h*.053);
        int max=0,min=255;
        for(int y=top;y<bottom;y++) for(int x=left;x<right;x++) {
            int i=4*(y*width+x);
            int b=Math.Min(bytes[i],Math.Min(bytes[i+1],bytes[i+2]));
            max=Math.Max(max,b);min=Math.Min(min,b);
        }
        if(max-min<25) {Console.WriteLine("BLANK");return;}
        var engine=OcrEngine.TryCreateFromLanguage(new Language("ja-JP"));
        if(engine==null) { Console.WriteLine("NO_ENGINE");return; }
        var words=new WordsSegmenter("ja-JP");
        int zoom=width<1200 ? 2 : 1;
        int w=(right-left)*zoom, size=(bottom-top)*zoom;
        foreach(int threshold in new int[] {199,161,0}) {
            var pixels=new byte[w*size];
            for(int y=0;y<size;y++) for(int x=0;x<w;x++) {
                int i=4*((top+y/zoom)*width+left+x/zoom);
                int b=Math.Min(bytes[i],Math.Min(bytes[i+1],bytes[i+2]));
                pixels[y*w+x]=(byte)(threshold==0 ? 255-b : b>threshold ? 0 : 255);
            }
            var writer=new Windows.Storage.Streams.DataWriter();
            writer.WriteBytes(pixels);
            using(var img=SoftwareBitmap.CreateCopyFromBuffer(writer.DetachBuffer(),BitmapPixelFormat.Gray8,w,size)){
                var result=Complete(engine.RecognizeAsync(img));
                var output=new StringBuilder();
                foreach(var line in result.Lines) {
                    var t=String.Concat(line.Words.Select(word=>word.Text)).Trim();
                    if(!t.Any(ch=>ch>=0x3040 && ch<=0x9fff)) continue;
                    output.Append(t).Append("\t").AppendLine(String.Join("\t",words.GetTokens(t).Select(x=>x.Text)));
                }
                if(output.Length>0) {
                    Console.Write(output.ToString());
                    return;
                }
            }
        }
        Console.WriteLine("NO_TEXT");
    }
    [MTAThread]
    static int Main(string[] args) {
        Console.OutputEncoding=new UTF8Encoding(false);
        try {
            using(var image=Grab(new IntPtr(long.Parse(args[0])))) Read(image,int.Parse(args[1]));
            return 0;
        } catch(Exception ex) {
            Console.Error.WriteLine(ex.ToString());
            return 1;
        }
    }
}
