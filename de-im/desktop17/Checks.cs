using System;
class Checks {
 static int Main(){
 string local="http://127.0.0.1:18672/", auth="https://api.weytoken.com/client/authorize";
 string full=Policy.Authorize+"?client_id=weyai-im-desktop&redirect_uri=http%3A%2F%2F127.0.0.1%3A18672%2Fsso%2Fdesktop&state="+new string('a',43)+"&scope_hint=organization&code_challenge="+new string('b',43)+"&code_challenge_method=S256&device_name=DE-IM+desktop";
 if(!Policy.Local(local+"?desktop=1") || !Policy.Auth(full,true) || Policy.Auth(full,false)) return 1;
 foreach(var x in new[]{auth,full+"#bad",full+"&state=x",full.Replace("18672","9999"),full.Replace(".com/",".com.invalid/"),full.Replace("S256","plain"),full.Replace("organization","personal"),full.Replace("im-desktop","im-web")}) if(Policy.Auth(x,true))return 6;
 foreach(var bad in new[]{"https://127.0.0.1:18672/","http://127.0.0.1:18672.evil/","http://127.0.0.1:18672@evil.invalid/","file:///x","javascript:void(0)",auth,auth+"/evil",auth+"#x",auth.Replace(".com", ".com.invalid")})
 if(Policy.Local(bad) || (bad!=auth && Policy.Auth(bad,true))) return 2;
 if(!Policy.Blob("blob:"+local+Guid.NewGuid()) || Policy.Blob("blob:https://evil.invalid/"+Guid.NewGuid()) || Policy.Blob(local)) return 3;
 foreach(var bad in new[]{"test.exe","a.lnk","CON.txt","foo.pdf:ads","..\\test.txt","a\u202Etxt.pdf","foo.cmd "}) if(Policy.Safe(bad)) return 4;
 if(!Policy.Safe("报告.pdf")) return 5;
 Console.WriteLine("PASS local, external gesture, origin confusion, blob, filenames");return 0;
 }
}
