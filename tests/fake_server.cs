// A stand-in for IcarusServer-Win64-Shipping.exe, used by the tests and the demo.
// It writes Icarus-style log lines, answers Steam queries, and saves the
// prospect only when it closes. Write "lobby", "open" or "crash" to control.txt.
using System;
using System.Diagnostics;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Text;
using System.Threading;

static class FakeServer
{
    static string root, saved, name = "90300000000000001";
    static volatile bool away;
    static volatile string map = "DedicatedServerEntry";
    static StreamWriter log;

    static void Log(string line)
    {
        log.WriteLine("[" + DateTime.Now.ToString("yyyy.MM.dd-HH.mm.ss:fff") + "][  0]" + line);
        log.Flush();
    }

    static void Open()
    {
        map = "Terrain_016";
        Log("LogLoad: LoadMap: /Game/Maps/Terrains/Terrain_016/Terrain_016?listen");
        Log("LogNet: Join succeeded: RANGER");
    }

    static string Setting(string key)
    {
        string path = Path.Combine(saved, @"Config\WindowsServer\ServerSettings.ini");
        if (File.Exists(path))
            foreach (string l in File.ReadAllLines(path))
                if (l.StartsWith(key + "=")) return l.Substring(key.Length + 1);
        return "";
    }

    static void Queries(object port)
    {
        var udp = new UdpClient(new IPEndPoint(IPAddress.Loopback, (int)port));
        var from = new IPEndPoint(IPAddress.Any, 0);
        while (true)
        {
            byte[] q = udp.Receive(ref from);
            var m = new MemoryStream();
            var w = new BinaryWriter(m);
            w.Write(-1);
            bool open = map != "DedicatedServerEntry";
            bool challenged = BitConverter.ToInt32(q, q.Length - 4) == 0x01020304;
            if (!challenged) { w.Write((byte)'A'); w.Write(0x01020304); }
            else if (q[4] == 'T')
            {
                w.Write((byte)'I'); w.Write((byte)17);
                foreach (string s in new[] { name, "", "Icarus", "Icarus" }) { w.Write(Encoding.UTF8.GetBytes(s)); w.Write((byte)0); }
                w.Write((short)0); w.Write((byte)(open && !away ? 1 : 0)); w.Write((byte)8); w.Write((byte)0);
                w.Write((byte)'d'); w.Write((byte)'w'); w.Write((byte)1); w.Write((byte)0);
                w.Write(Encoding.UTF8.GetBytes("1.0")); w.Write((byte)0);
                w.Write((byte)0xB1); w.Write((short)17777); w.Write(1L);
                w.Write(Encoding.UTF8.GetBytes("BUILDID:0,P_s:" + (open ? "_" + Setting("LastProspectName") : "Lobby") + ",G_s:3.1.2")); w.Write((byte)0);
                w.Write(1149460L);
            }
            else
            {
                w.Write((byte)'D'); w.Write((byte)(open && !away ? 1 : 0));
                if (open && !away) { w.Write((byte)0); w.Write(Encoding.UTF8.GetBytes("RANGER")); w.Write((byte)0); w.Write(3); w.Write(61.5f); }
            }
            byte[] r = m.ToArray();
            udp.Send(r, r.Length, from);
        }
    }

    static void Main()
    {
        root = Path.GetDirectoryName(Process.GetCurrentProcess().MainModule.FileName);
        while (!File.Exists(Path.Combine(root, "fake_root"))) root = Path.GetDirectoryName(root);
        saved = Path.Combine(root, @"Icarus\Saved");
        Directory.CreateDirectory(Path.Combine(saved, "Logs"));
        string cmd = Environment.CommandLine;
        File.WriteAllText(Path.Combine(root, "commandline.txt"), cmd);
        log = new StreamWriter(new FileStream(Path.Combine(saved, @"Logs\Icarus.log"), FileMode.Create, FileAccess.Write, FileShare.ReadWrite));
        Log("LogInit: Command Line: " + cmd);
        string mods = Path.Combine(root, @"Icarus\Content\Paks\mods");
        Log("LogPakFile: Display: Mounting pak file ../../../Icarus/Content/Paks/pakchunk0-WindowsServer.pak.");
        if (Directory.Exists(mods))
            foreach (string p in Directory.GetFiles(mods))
                if (p.EndsWith(".pak")) Log("LogPakFile: Display: Mounting pak file ../../../Icarus/Content/Paks/mods/" + Path.GetFileName(p) + ".");
        int n = cmd.IndexOf("-SteamServerName=\"");
        if (n >= 0) name = cmd.Substring(n + 18).Split('"')[0];
        int at = cmd.IndexOf("-QueryPort=");
        int port = at < 0 ? 27015 : int.Parse(cmd.Substring(at + 11).Split(' ')[0]);
        new Thread(Queries) { IsBackground = true }.Start(port);
        Log("LogLoad: LoadMap: /Game/Maps/DedicatedServerEntry?Name=Player");
        if (cmd.Contains("-LoadProspect=") || Setting("ResumeProspect") == "True") Open();
        string control = Path.Combine(root, "control.txt");
        while (true)
        {
            Thread.Sleep(100);
            if (!File.Exists(control)) continue;
            string what;
            try { what = File.ReadAllText(control).Trim(); File.Delete(control); } catch (IOException) { continue; }
            if (what == "crash") return;
            if (what == "leave") away = true;
            if (what == "open") Open();
            if (what == "lobby")
            {
                string world = Path.Combine(saved, @"PlayerData\DedicatedServer\Prospects\" + Setting("LastProspectName") + ".json");
                if (File.Exists(world)) File.SetLastWriteTime(world, DateTime.Now);
                map = "DedicatedServerEntry";
                Log("LogLoad: LoadMap: /Game/Maps/DedicatedServerEntry?closed");
            }
        }
    }
}
