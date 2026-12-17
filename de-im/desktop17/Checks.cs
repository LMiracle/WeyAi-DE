using System;
class Checks {
 static int Main(){
 string local="http://127.0.0.1:18672/", auth="https://api.weytoken.com/client/authorize";
 if(!Policy.Local(local+"?desktop=1") || !Policy.Auth(auth,true) || Policy.Auth(auth,false)) return 1;
 foreach(var bad in new[]{"https://127.0.0.1:18672/","http://127.0.0.1:18672.evil/","http://127.0.0.1:18672@evil.invalid/","file:///x","javascript:void(0)",auth,auth+"/evil",auth+"#x",auth.Replace(".com", ".com.invalid")})
 if(Policy.Local(bad) || (bad!=auth && Policy.Auth(bad,true))) return 2;
 if(!Policy.Blob("blob:"+local+Guid.NewGuid()) || Policy.Blob("blob:https://evil.invalid/"+Guid.NewGuid()) || Policy.Blob(local)) return 3;
 foreach(var bad in new[]{"test.exe","a.lnk","CON.txt","foo.pdf:ads","..\\test.txt","a\u202Etxt.pdf","foo.cmd "}) if(Policy.Safe(bad)) return 4;
 if(!Policy.Safe("报告.pdf")) return 5;
 Console.WriteLine("PASS local, external gesture, origin confusion, blob, filenames");return 0;
 }
}
