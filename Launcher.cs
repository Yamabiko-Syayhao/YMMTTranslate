// Compiled as a windowed .NET Framework application by build_release.py.
using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Windows.Forms;

internal static class Launcher
{
    [STAThread]
    private static int Main(string[] args)
    {
        try
        {
            string exe = Assembly.GetExecutingAssembly().Location;
            string root = Path.GetDirectoryName(exe);
            string python = Path.Combine(root, "engine", "pythonw.exe");
            string desktop = Path.Combine(root, "app", "desktop.py");
            bool cleanup = Path.GetFileNameWithoutExtension(exe) == "清理数据"
                || Array.IndexOf(args, "--cleanup") >= 0;
            if (!File.Exists(python) || !File.Exists(desktop) ||
                (!cleanup && !Directory.Exists(Path.Combine(root, "models"))) ||
                !File.Exists(Path.Combine(root, "app", ".portable")))
                throw new FileNotFoundException("请先解压完整的安装包，并保留 app、engine 和 models 文件夹。");

            string home = Environment.GetEnvironmentVariable("YMMT17_HOME");
            if (String.IsNullOrWhiteSpace(home))
                home = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                                    "YumeMitaTranslate-1.7.1");

            var start = new ProcessStartInfo
            {
                FileName = python,
                Arguments = "-E -s -B \"" + desktop + "\"",
                WorkingDirectory = root,
                UseShellExecute = false,
                CreateNoWindow = true
            };
            if (Array.IndexOf(args, "--self-test") >= 0)
                start.Arguments += " --self-test";
            if (cleanup)
                start.Arguments += " --cleanup";
            foreach (string name in new[] { "PYTHONPATH", "PYTHONHOME",
                                            "QT_PLUGIN_PATH", "QT_QPA_PLATFORM_PLUGIN_PATH", "QML2_IMPORT_PATH" })
                start.EnvironmentVariables.Remove(name);
            start.EnvironmentVariables["YMMT17_HOME"] = Path.GetFullPath(home);
            start.EnvironmentVariables["OPENBLAS_NUM_THREADS"] = "1";
            start.EnvironmentVariables["OMP_NUM_THREADS"] = "1";
            start.EnvironmentVariables["MKL_NUM_THREADS"] = "2";
            start.EnvironmentVariables["CT2_USE_MKL"] = "0";
            start.EnvironmentVariables["PYTHONNOUSERSITE"] = "1";
            start.EnvironmentVariables["PYTHONDONTWRITEBYTECODE"] = "1";
            using (Process child = Process.Start(start))
            {
                if (child == null)
                    throw new InvalidOperationException("无法启动应用程序。");
            }
            return 0;
        }
        catch (Exception ex)
        {
            MessageBox.Show(ex.Message, "YumeMitaTranslate", MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
    }
}
