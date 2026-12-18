using System;
using System.Text.RegularExpressions;
public static class Policy {
    public const string Origin="http://127.0.0.1:18672/";
    public const string Entry=Origin+"?desktop=1";
    public const string Authorize="https://api.weytoken.com/client/authorize";
    public static bool Local(string url) { return url!=null && url.StartsWith(Origin,StringComparison.Ordinal); }
    public static bool Auth(string url,bool gesture) {
        if(!gesture || url==null || url.Length>1024 || !url.StartsWith(Authorize+"?",StringComparison.Ordinal)) return false;
        var args=new System.Collections.Generic.Dictionary<string,string>(StringComparer.Ordinal);
        foreach(string pair in url.Substring(Authorize.Length+1).Split('&')) {
            int i=pair.IndexOf('=');
            if(i<=0 || args.ContainsKey(pair.Substring(0,i))) return false;
            args.Add(pair.Substring(0,i),pair.Substring(i+1));
        }
        var expected=new System.Collections.Generic.Dictionary<string,string>{
            {"client_id","weyai-im-desktop"},{"scope_hint","organization"},
            {"redirect_uri",Uri.EscapeDataString(Origin+"sso/desktop")},
            {"code_challenge_method","S256"},{"device_name","DE-IM+desktop"}
        };
        if(args.Count!=expected.Count+2)return false;
        foreach(var field in expected)if(!args.ContainsKey(field.Key)||args[field.Key]!=field.Value)return false;
        foreach(string field in new[]{"state","code_challenge"})
            if(!args.ContainsKey(field)||!Regex.IsMatch(args[field],@"\A[A-Za-z0-9_-]{43}\z"))return false;
        return true;
    }
    public static bool Blob(string url) {
        Guid id;
        return url!=null && url.StartsWith("blob:"+Origin,StringComparison.Ordinal) && url.Length==Origin.Length+41 && Guid.TryParseExact(url.Substring(Origin.Length+5),"D",out id);
    }
    public static bool Safe(string name) {
        return name!=null && name.Length<=120 && Regex.IsMatch(name,@"\A[\p{L}\p{N}_-][\p{L}\p{N} _().-]*\.(txt|pdf|png|jpe?g|gif|webp|docx|xlsx|pptx|zip|bin|mp4|mp3|wav|md)\z",RegexOptions.IgnoreCase|RegexOptions.CultureInvariant)
            && !Regex.IsMatch(name,@"\A(con|prn|aux|nul|com[0-9¹²³]|lpt[0-9¹²³]) *\.",RegexOptions.IgnoreCase|RegexOptions.CultureInvariant);
    }
}
