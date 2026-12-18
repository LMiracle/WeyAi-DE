using System;
using System.IO;
using System.Diagnostics;
using System.Drawing;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

public class Client : Form {
    readonly WebView2 view = new WebView2 { Dock=DockStyle.Fill, AllowExternalDrop=false };
    readonly Button retry = new Button { Dock=DockStyle.Top, Height=46, Visible=false };
    bool saving;
    [STAThread] static void Main() {
        Application.EnableVisualStyles();
        Application.Run(new Client());
    }
    public Client() {
        Text="DE-IM-CLIENT";
        Size=new Size(1120,780); MinimumSize=new Size(600,440);
        StartPosition=FormStartPosition.CenterScreen;
        Controls.Add(view); Controls.Add(retry);
        retry.Click+=(s,e)=>view.CoreWebView2.Navigate(Policy.Entry);
        Shown+=async (sender,args)=> {
            try {
                var env=await CoreWebView2Environment.CreateAsync(null,Path.Combine(AppDomain.CurrentDomain.BaseDirectory,"..","WebData"));
                await view.EnsureCoreWebView2Async(env);
                var core=view.CoreWebView2;
                var settings=core.Settings;
                settings.AreDevToolsEnabled=settings.AreDefaultContextMenusEnabled=settings.AreBrowserAcceleratorKeysEnabled=false;
                settings.AreHostObjectsAllowed=settings.IsWebMessageEnabled=settings.IsPasswordAutosaveEnabled=settings.IsGeneralAutofillEnabled=false;
                core.NavigationStarting+=(s,e)=>e.Cancel=!Policy.Local(e.Uri);
                core.FrameNavigationStarting+=(s,e)=>e.Cancel=!Policy.Local(e.Uri);
                core.LaunchingExternalUriScheme+=(s,e)=>e.Cancel=true;
                core.PermissionRequested+=(s,e)=>e.State=CoreWebView2PermissionState.Deny;
                core.NewWindowRequested+=(s,e)=> {
                    e.Handled=true;
                    if(Policy.Local(core.Source) && Policy.Auth(e.Uri,e.IsUserInitiated)) {
                        string target=e.Uri;
                        BeginInvoke(new Action(()=> {
                            try { OpenAuthorization(target); }
                            catch(Exception) { MessageBox.Show(this,"无法打开默认浏览器。"); }
                        }));
                    }
                };
                core.AddWebResourceRequestedFilter("*",CoreWebView2WebResourceContext.All,CoreWebView2WebResourceRequestSourceKinds.All);
                core.WebResourceRequested+=(s,e)=> {
                    string url=e.Request.Uri;
                    if(!Policy.Local(url) && !Policy.Blob(url)) e.Response=env.CreateWebResourceResponse(null,403,"Forbidden","");
                };
                core.DownloadStarting+=Download;
                core.NavigationCompleted+=(s,e)=> {
                    if(e.WebErrorStatus==CoreWebView2WebErrorStatus.OperationCanceled) return;
                    retry.Visible=!e.IsSuccess || e.HttpStatusCode>=400;
                    retry.Text="本地服务不可用（HTTP "+e.HttpStatusCode+"），点击重试";
                    Text="DE-IM-CLIENT · "+(retry.Visible ? "HTTP "+e.HttpStatusCode : "已连接");
                };
                Ready(core,env);
                core.Navigate(Policy.Entry);
            } catch(Exception ex) {
                Text="DE-IM-CLIENT · "+ex.GetType().Name;
                retry.Text="启动失败，请检查 WebView2 运行时及目录写权限"; retry.Enabled=false; retry.Visible=true;
            }
        };
    }
    protected virtual void Ready(CoreWebView2 core,CoreWebView2Environment env) {}
    protected virtual void OpenAuthorization(string target) {
        Process.Start(new ProcessStartInfo(target){UseShellExecute=true});
    }
    protected virtual string Choose(string name) {
        using(var dlg=new SaveFileDialog {Title="另存附件（不自动打开）",FileName=name,OverwritePrompt=true,RestoreDirectory=true,AddExtension=false})
            return dlg.ShowDialog(this)==DialogResult.OK ? dlg.FileName : null;
    }
    void Download(object sender,CoreWebView2DownloadStartingEventArgs e) {
        e.Handled=true;
        if(saving || !Policy.Local(view.CoreWebView2.Source) || !Policy.Blob(e.DownloadOperation.Uri)) { e.Cancel=true; return; }
        var deferral=e.GetDeferral(); saving=true;
        BeginInvoke(new Action(()=> {
            try {
                e.Cancel=true;
                string name=Path.GetFileName(e.ResultFilePath);
                if(!Policy.Safe(name)) name="attachment.bin";
                string path=Choose(name);
                if(path==null) return;
                if(!Policy.Safe(Path.GetFileName(path)) || !String.Equals(Path.GetExtension(path),Path.GetExtension(name),StringComparison.OrdinalIgnoreCase)
                    || path.StartsWith(@"\\") || File.Exists(path) || Directory.Exists(path)) {
                    MessageBox.Show(this,"请使用新的本地文件名，保留原扩展名。"); return;
                }
                e.ResultFilePath=path; e.Cancel=false;
            } catch(Exception) { e.Cancel=true; }
            finally { saving=false; deferral.Complete(); }
        }));
    }
}
