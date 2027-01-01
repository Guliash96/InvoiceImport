using System;
using System.IO;
using System.Net;
using System.Diagnostics;
using System.Text;
using System.Security.Cryptography;
using System.Threading;
using System.Windows.Forms;

class Updater {
    const string Root = "https://mpuoqbsittklnsxnyfmb.supabase.co/storage/v1/object/public/invoice-updates/";
    const int Chunk = 16 * 1024 * 1024;

    static Stream Fetch(string name) {
        var request = (HttpWebRequest)WebRequest.Create(Root + name);
        request.AllowAutoRedirect = false;
        request.Timeout = name == "latest.txt" ? 3000 : 15000;
        request.ReadWriteTimeout = request.Timeout;
        var response = (HttpWebResponse)request.GetResponse();
        if (response.StatusCode != HttpStatusCode.OK) {
            response.Dispose();
            throw new IOException();
        }
        return response.GetResponseStream();
    }

    internal static bool Download(Version current, Func<string,Stream> fetch, string path, Action<int> progress) {
        string[] fields;
        using (var input = new StreamReader(fetch("latest.txt"), Encoding.ASCII)) {
            var buf = new char[2048];
            int count = input.ReadBlock(buf,0,buf.Length);
            if (count == buf.Length) return false;
            fields = new string(buf,0,count).Trim().Split(' ');
        }
        if (fields.Length != 4) return false;
        using (var rsa = new RSACryptoServiceProvider())
        using (var key = new StreamReader(typeof(Updater).Assembly.GetManifestResourceStream("release.xml"))) {
            rsa.PersistKeyInCsp = false;
            rsa.FromXmlString(key.ReadToEnd());
            byte[] data = Encoding.ASCII.GetBytes(String.Join(" ",fields,0,3));
            if (!rsa.VerifyData(data,"SHA256",Convert.FromBase64String(fields[3]))) return false;
        }
        var version = Version.Parse(fields[0]);
        int size = int.Parse(fields[1]);
        if (version <= current || size < 1 || size > 512*1024*1024) return false;
        progress(0);
        using (var file = new FileStream(path,FileMode.CreateNew,FileAccess.ReadWrite,FileShare.None))
        using (var sha = SHA256.Create()) {
            var buffer = new byte[131072];
            for (int offset=0; offset<size; offset+=Chunk) {
                using (var part = fetch(version + "/" + (offset/Chunk) + ".bin")) {
                    int remaining = Math.Min(Chunk,size-offset);
                    while (remaining>0) {
                        int n = part.Read(buffer,0,Math.Min(remaining,buffer.Length));
                        if (n==0) throw new EndOfStreamException();
                        file.Write(buffer,0,n);
                        remaining-=n;
                        progress((int)(100*file.Position/size));
                    }
                    if (part.ReadByte()!=-1) return false;
                }
            }
            file.Position=0;
            return BitConverter.ToString(sha.ComputeHash(file)).Replace("-","")==fields[2];
        }
    }

    internal static int Install(string setup,string directory) {
        var options = "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /NOCLOSEAPPLICATIONS /DIR=\"" + directory + "\"";
        using (var process = Process.Start(setup,options)) {
            while (!process.WaitForExit(100)) Application.DoEvents();
            return process.ExitCode;
        }
    }

    [STAThread]
    static void Main(string[] args) {
        string folder = AppDomain.CurrentDomain.BaseDirectory;
        string setup = Path.Combine(folder,"InvoiceImport-Setup.exe");
        bool restart = false;
        string app = args[0];
        using (var gate = new Mutex(false, @"Local\InvoiceImport-4202F56E-install"))
        using (var parent = Process.GetProcessById(int.Parse(args[1])))
        using (var window = new Form { Text="InvoiceImport", Width=390, Height=95,
            StartPosition=FormStartPosition.CenterScreen, ControlBox=false, FormBorderStyle=FormBorderStyle.FixedDialog })
        using (var bar = new ProgressBar { Dock=DockStyle.Bottom }) {
            try {
                if (!gate.WaitOne(0)) return;
                window.Controls.Add(bar);
                window.Controls.Add(new Label { Text="Aktualizacja / Оновлення InvoiceImport", Dock=DockStyle.Top });
                ServicePointManager.SecurityProtocol = SecurityProtocolType.Tls12;
                var current = Version.Parse(FileVersionInfo.GetVersionInfo(app).ProductVersion);
                if (!Download(current,Fetch,setup,percent => {
                    if (!window.Visible) window.Show();
                    bar.Value=percent;
                    Application.DoEvents();
                })) return;
                bar.Style=ProgressBarStyle.Marquee;
                window.Refresh();
                Console.WriteLine("READY");
                Console.Out.Flush();
                parent.WaitForExit();
                restart=true;
                if (Install(setup,Path.GetDirectoryName(app))!=0) throw new IOException();
            } catch (Exception) {
                if (window.Visible) MessageBox.Show("Aktualizacja nieudana / Оновлення не вдалося","InvoiceImport");
            } finally {
                if (restart) {
                    gate.ReleaseMutex();
                    Process.Start(app,"--after-update");
                }
                try { File.Delete(setup); } catch (IOException) {}
            }
        }
    }
}
