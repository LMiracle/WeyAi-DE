using System;
using System.Text.RegularExpressions;
public static class Policy {
    public const string Origin="http://127.0.0.1:18672/";
    public const string Entry=Origin+"?desktop=1";
    public const string Authorize="https://api.weytoken.com/client/authorize";
    public static bool Local(string url) { return url!=null && url.StartsWith(Origin,StringComparison.Ordinal); }
    public static bool Auth(string url,bool gesture) { return gesture && url==Authorize; }
    public static bool Blob(string url) {
        Guid id;
        return url!=null && url.StartsWith("blob:"+Origin,StringComparison.Ordinal) && url.Length==Origin.Length+41 && Guid.TryParseExact(url.Substring(Origin.Length+5),"D",out id);
    }
    public static bool Safe(string name) {
        return name!=null && name.Length<=120 && Regex.IsMatch(name,@"\A[\p{L}\p{N}_-][\p{L}\p{N} _().-]*\.(txt|pdf|png|jpe?g|gif|webp|docx|xlsx|pptx|zip|bin|mp4|mp3|wav|md)\z",RegexOptions.IgnoreCase|RegexOptions.CultureInvariant)
            && !Regex.IsMatch(name,@"\A(con|prn|aux|nul|com[0-9¹²³]|lpt[0-9¹²³]) *\.",RegexOptions.IgnoreCase|RegexOptions.CultureInvariant);
    }
}
