using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Security.Cryptography;
using System.Text;
using System.Web.Script.Serialization;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Markup;

partial class Desktop
{
    public class Profile
    {
        public string vendor, model, url, key;
        public Profile()
        {
        }
        public Profile(string id, string endpoint = "", string name = "")
        {
            vendor = id;
            url = endpoint;
            model = name;
            key = "";
        }
    }

    public class Preferences
    {
        public int selected;
        public Dictionary<string, Profile> profiles = new Dictionary<string, Profile>();
    }

    static readonly bool zh = CultureInfo.CurrentUICulture.TwoLetterISOLanguageName == "zh";
    static string T(string en, string cn)
    {
        return zh ? cn : en;
    }
    readonly string[] names = { "ChatGPT · Codex", T("OpenAI compatible", "自定义 · OpenAI 兼容"),
                                "OpenAI",          "Anthropic",
                                "Gemini",          "OpenRouter",
                                "Ollama",          T("Offline demo", "离线演示") };
    readonly Profile[] defaults = { new Profile("chatgpt"),
                                    new Profile("openai-compatible", "http://localhost:8000/v1"),
                                    new Profile("openai", "https://api.openai.com/v1"),
                                    new Profile("anthropic", "https://api.anthropic.com/v1"),
                                    new Profile("gemini", "https://generativelanguage.googleapis.com/v1beta"),
                                    new Profile("openrouter", "https://openrouter.ai/api/v1"),
                                    new Profile("openai-compatible", "http://localhost:11434/v1"),
                                    new Profile("fake", "", "demo") };
    readonly string full = T("Full primary display", "整个主屏幕");
    readonly string root = AppDomain.CurrentDomain.BaseDirectory;
    readonly string file = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                                        "FreefallDesk", "profiles.dat");
    readonly JavaScriptSerializer json = new JavaScriptSerializer();
    Preferences prefs = new Preferences();
    Window window;
    ComboBox vendor, model, scope;
    TextBox url, prompt, output;
    PasswordBox key;
    bool busy, cancelled;
    string[] models = new string[0];
    C Get<C>(string name)
    {
        return (C)window.FindName(name);
    }

    [STAThread]
    static void Main()
    {
        try
        {
            new Desktop().Open();
        }
        catch (Exception e)
        {
            MessageBox.Show(e.GetBaseException().Message, "Freefall");
        }
    }

    void Open()
    {
        var app = new Application();
        string xml = File.ReadAllText(Path.Combine(root, "Window.xaml"));
        if (zh)
        {
            string[] en = { "Dry run",  "Model settings", "Provider",    "Model ID", "Test",     "Save",
                            "New task", "Share",          "Run preview", "Stop",     "Activity", "Clear" };
            string[] cn = { "模拟运行", "模型设置", "服务商",   "模型 ID", "测试连接", "保存设置",
                            "新任务",   "共享范围", "开始预览", "停止",    "活动记录", "清空" };
            for (int i = 0; i < en.Length; i++)
                foreach (string attr in new[] { "Text", "Content" })
                    xml = xml.Replace(attr + "=\"" + en[i] + "\"", attr + "=\"" + cn[i] + "\"");
        }
        window = (Window)XamlReader.Parse(xml);
        vendor = Get<ComboBox>("Vendor");
        model = Get<ComboBox>("Model");
        scope = Get<ComboBox>("Scope");
        url = Get<TextBox>("Url");
        key = Get<PasswordBox>("Key");
        prompt = Get<TextBox>("Prompt");
        output = Get<TextBox>("Output");
        try
        {
            if (File.Exists(file))
                prefs = json.Deserialize<Preferences>(Encoding.UTF8.GetString(
                    ProtectedData.Unprotect(File.ReadAllBytes(file), null, DataProtectionScope.CurrentUser)));
        }
        catch (Exception e)
        {
            Log(e.Message);
        }
        vendor.ItemsSource = names;
        vendor.SelectionChanged += delegate
        {
            Select();
            if (window.IsLoaded && vendor.SelectedIndex == 0 && models.Length == 0)
                Start(true);
        };
        url.TextChanged += delegate
        {
            key.Clear();
        };
        scope.DropDownOpened += delegate
        {
            RefreshApps();
        };
        scope.Text = full;
        vendor.SelectedIndex = prefs.selected;
        Get<Button>("Save").Click += delegate
        {
            Save();
        };
        Get<Button>("Clear").Click += delegate
        {
            output.Clear();
        };
        Get<Button>("Test").Click += delegate
        {
            Start(true);
        };
        Get<Button>("Run").Click += delegate
        {
            Start(false);
        };
        Get<Button>("Stop").Click += delegate
        {
            Cancel();
        };
        window.Closing += delegate
        {
            Cancel();
        };
        window.PreviewKeyDown += (o, e) =>
        {
            if (e.Key == Key.Enter && Keyboard.Modifiers == ModifierKeys.Control)
            {
                e.Handled = true;
                Start(false);
            }
        };
        SetBusy(false, T("Ready", "就绪"));
        window.ContentRendered += delegate
        {
            if (vendor.SelectedIndex == 0)
                Start(true);
        };
        app.Run(window);
    }

    void RefreshApps()
    {
        string old = scope.Text;
        var apps = new SortedSet<string>(StringComparer.OrdinalIgnoreCase);
        foreach (var p in Process.GetProcesses())
            using (p)
            {
                try
                {
                    if (p.MainWindowHandle != IntPtr.Zero && p.ProcessName != "FreefallDesk")
                        apps.Add(p.ProcessName + ".exe");
                }
                catch (InvalidOperationException)
                {
                }
                catch (System.ComponentModel.Win32Exception)
                {
                }
            }
        scope.ItemsSource = new[] { full }.Concat(apps).ToList();
        scope.Text = old;
    }

    void Select()
    {
        int i = vendor.SelectedIndex;
        if (i < 0)
            return;
        Profile p;
        if (!prefs.profiles.TryGetValue(i.ToString(), out p))
            p = defaults[i];
        bool demo = i == 7, codex = i == 0;
        model.ItemsSource = codex ? models : null;
        model.Text = codex && p.model == "" ? models.FirstOrDefault() ?? "" : p.model;
        model.IsEnabled = !demo;
        url.Text = p.url;
        key.Password = p.key;
        Get<StackPanel>("Api").Visibility = codex || demo ? Visibility.Collapsed : Visibility.Visible;
        Get<DockPanel>("Target").Visibility = demo ? Visibility.Collapsed : Visibility.Visible;
        Get<TextBlock>("Hint").Text =
            codex  ? T("Uses your signed-in Codex CLI. Test refreshes models. No API key needed.",
                       "使用本机 Codex 登录授权，无需 API Key。测试连接可刷新模型列表。")
            : demo ? T("Uses synthetic frames. No network access.", "使用模拟画面和预设步骤，无需联网。")
                   : T("Use a vision model. Test sends a short text request. Windows encrypts saved keys. Editing " +
                       "the URL clears the key.",
                       "请选择视觉模型。测试会发送简短文本。保存时用 Windows 账户加密，更改地址会清空密钥。");
        Get<TextBlock>("Notice").Text =
            demo ? T("No screen capture or input.", "不截屏，不操作电脑。")
                 : T("Shares the selected screen and task with the model. No clicks or typing.",
                     "预览会向所选模型发送画面和任务，不会点击或输入。");
    }

    Profile Read()
    {
        return new Profile(defaults[vendor.SelectedIndex].vendor, url.Text.Trim(),
                           model.Text.Trim()) { key = key.Password.Trim() };
    }

    void Save()
    {
        try
        {
            prefs.selected = vendor.SelectedIndex;
            prefs.profiles[prefs.selected.ToString()] = Read();
            Directory.CreateDirectory(Path.GetDirectoryName(file));
            byte[] raw = Encoding.UTF8.GetBytes(json.Serialize(prefs));
            File.WriteAllBytes(file, ProtectedData.Protect(raw, null, DataProtectionScope.CurrentUser));
            Log(T("Saved for this Windows account.", "已为当前 Windows 账户加密保存。"));
        }
        catch (Exception e)
        {
            Log(e.Message);
        }
    }

    void Log(string line)
    {
        output.AppendText(DateTime.Now.ToString("HH:mm:ss") + "   " + line + Environment.NewLine);
        output.ScrollToEnd();
    }

    void SetBusy(bool value, string state)
    {
        busy = value;
        foreach (string id in new[] { "Settings", "Target", "Run", "Prompt" })
            Get<UIElement>(id).IsEnabled = !busy;
        Get<Button>("Stop").IsEnabled = busy;
        Get<TextBlock>("State").Text = state;
    }
}
