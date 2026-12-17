using System;
using System.IO;
using System.Windows.Forms;
using System.Threading.Tasks;
using Microsoft.Web.WebView2.Core;
class Smoke : Client {
    int opens, saves, denied, blocked;
    string file=Path.GetFullPath("probe-"+Guid.NewGuid()+".txt");
    [STAThread] static int Main(){
        Environment.ExitCode=1;
        var form=new Smoke();
        var limit=new Timer{Interval=20000};limit.Tick+=(s,e)=>form.Close();limit.Start();
        Application.Run(form);return Environment.ExitCode;
    }
    protected override string Choose(string name){Console.WriteLine("picker: "+name); saves++;return file;}
    protected override void OpenAuthorization(){opens++;}
    protected override void Ready(CoreWebView2 c, CoreWebView2Environment env){
        Console.WriteLine("WebView2 "+env.BrowserVersionString);
        c.NavigationStarting+=(s,e)=>{if(e.Cancel) blocked++;};
        c.NewWindowRequested+=(s,e)=>{Console.WriteLine("popup handled="+e.Handled+" gesture="+e.IsUserInitiated);if(e.Handled && e.Uri!=Policy.Authorize)denied++;};
        c.WebResourceRequested+=(s,e)=>{
            if(e.Request.Uri==Policy.Entry) e.Response=env.CreateWebResourceResponse(new MemoryStream(System.Text.Encoding.UTF8.GetBytes("<!doctype html><body>fixture")),200,"OK","Content-Type: text/html");
        };
        c.NavigationCompleted+=async (s,e)=> {
            if(!e.IsSuccess || c.Source!=Policy.Entry) return;
            Console.WriteLine(c.Source+" fixture HTTP "+e.HttpStatusCode);
            foreach(string url in new[]{Policy.Authorize,"https://example.invalid/"}){
                await c.CallDevToolsProtocolMethodAsync("Runtime.evaluate","{\"userGesture\":true,\"expression\":\"var a=document.createElement('a');a.target='_blank';a.href='"+url+"';document.body.append(a);a.click()\"}");
                await Task.Delay(300);
            }
            await c.ExecuteScriptAsync("var b=document.createElement('a');b.download='probe.txt';b.href=URL.createObjectURL(new Blob(['desktop17']));document.body.append(b);b.click()");
            for(int i=0;i<50 && !File.Exists(file);i++) await Task.Delay(100);
            await c.ExecuteScriptAsync("location.href='https://example.invalid/'");await Task.Delay(500);
            bool bytes=File.Exists(file)&&File.ReadAllText(file)=="desktop17";
            Console.WriteLine("auth stub={0} denied popup={1} denied nav={2} picker stub={3} blob bytes={4}",opens,denied,blocked,saves,bytes);
            if(opens==1 && denied==1 && blocked==1 && bytes && saves==1 && c.Source==Policy.Entry)Environment.ExitCode=0;
            Close();
        };
    }
}
