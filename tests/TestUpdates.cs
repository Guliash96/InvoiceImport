using System;
using System.IO;
using System.Text;

class TestUpdates {
    static Stream Local(string name) { return File.OpenRead("dist/updates/"+name); }
    static void Check(bool success,string name) {
        if (!success) throw new Exception(name);
        Console.WriteLine("PASS " + name);
    }
    static void Main() {
        string dir=Directory.CreateDirectory("build/check-"+Guid.NewGuid()).FullName;
        string path=Path.Combine(dir,"setup.exe");
        var old=new Version("1.1.4");
        Action<int> ignore = p=>{};
        try {
            Check(!Updater.Download(new Version("1.1.5"),Local,path,ignore),"same version");
            Check(!Updater.Download(new Version("1.2.0"),Local,path,ignore),"no downgrade");
            string manifest=File.ReadAllText("dist/updates/latest.txt");
            Check(!Updater.Download(old,n=>new MemoryStream(Encoding.ASCII.GetBytes(
                manifest.Replace("1.1.5","1.1.6"))),path,ignore),"forged version");
            try {
                Updater.Download(old,n=>n=="latest.txt"?Local(n):Stream.Null,path,ignore);
                throw new Exception("accepted truncation");
            } catch (EndOfStreamException) { Check(true,"truncated"); }
            File.Delete(path);
            Check(!Updater.Download(old,n=>{
                if(!n.EndsWith("/0.bin")) return Local(n);
                var part=File.ReadAllBytes("dist/updates/"+n);
                part[0]^=1;
                return new MemoryStream(part);
            },path,ignore),"bad digest");
            File.Delete(path);
            int last=0;
            Check(Updater.Download(old,Local,path,p=>last=p) && last==100,"signed setup");
        } finally {
            File.Delete(path);
            Directory.Delete(dir);
        }
    }
}
