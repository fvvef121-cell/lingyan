using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Windows.Forms;

[assembly: AssemblyTitle("灵言")]
[assembly: AssemblyProduct("灵言")]
[assembly: AssemblyVersion("0.1.0.2")]

internal static class Launcher
{
    [STAThread]
    private static void Main()
    {
        string folder = AppDomain.CurrentDomain.BaseDirectory;
        string python = Path.Combine(folder, "runtime", "python", "pythonw.exe");
        string bootstrap = Path.Combine(folder, "bootstrap.py");
        var start = new ProcessStartInfo(python, "-E -s -B -X utf8 \"" + bootstrap + "\"");
        start.WorkingDirectory = folder;
        start.UseShellExecute = false;
        try
        {
            using (Process child = Process.Start(start)) { }
        }
        catch (Exception error)
        {
            MessageBox.Show("无法启动灵言。\n" + error.Message, "灵言",
                            MessageBoxButtons.OK, MessageBoxIcon.Error);
        }
    }
}
